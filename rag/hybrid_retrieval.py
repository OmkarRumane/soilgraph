"""
rag/hybrid_retrieval.py

The four-stage hybrid retrieval pipeline (design doc 4.3):

  1. Vector search (Qdrant) over chunked prose.
  2. Entity linking of the query AND the retrieved chunks to Neo4j nodes.
  3. 1-2 hop graph traversal from the linked nodes.
  4. Context fusion: numbered passages + a compact triple list, ready for
     the generation step, every fact carrying its source.

`use_graph=False` gives the vector-only baseline used by the evaluation
harness to compare vector-only vs vector+graph on the same queries (4.5).

This module deliberately does not import rag.vector_store/ingestion so that
retrieval stays light (no PDF parsing stack is loaded).
"""

import os
from dataclasses import dataclass, field

import requests
from dotenv import load_dotenv
from neo4j import Driver, GraphDatabase
from qdrant_client import QdrantClient

from observability import traced
from graph.traversal import GraphTriple, LinkedEntity, format_triples, link_entities, traverse

load_dotenv()

OLLAMA_BASE_URL = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
EMBEDDING_MODEL = os.environ.get("EMBEDDING_MODEL", "nomic-embed-text")
QDRANT_URL = os.environ.get("QDRANT_URL", "http://localhost:6333")
QDRANT_COLLECTION = os.environ.get("QDRANT_COLLECTION", "soilgraph_chunks")
METHODOLOGY_COLLECTION = os.environ.get("QDRANT_METHODOLOGY_COLLECTION", "soilgraph_methodologies")


@dataclass
class RetrievedChunk:
    chunk_id: str
    text: str
    score: float
    source_document: str
    section_title: str | None
    page_number: int | None
    kind: str = "narrative"


@dataclass
class HybridResult:
    query: str
    chunks: list[RetrievedChunk] = field(default_factory=list)
    entities: list[LinkedEntity] = field(default_factory=list)
    triples: list[GraphTriple] = field(default_factory=list)
    context: str = ""


@traced("embed_query")
def embed_query(text: str) -> list[float]:
    r = requests.post(
        f"{OLLAMA_BASE_URL}/api/embeddings",
        json={"model": EMBEDDING_MODEL, "prompt": text},
        timeout=60,
    )
    r.raise_for_status()
    return r.json()["embedding"]


@traced("vector_search")
def vector_search(client: QdrantClient, query: str, k: int = 5,
                  collection: str = QDRANT_COLLECTION) -> list[RetrievedChunk]:
    hits = client.search(
        collection_name=collection,
        query_vector=embed_query(query),
        limit=k,
        with_payload=True,
    )
    return [
        RetrievedChunk(
            chunk_id=h.payload["chunk_id"],
            text=h.payload["text"],
            score=h.score,
            source_document=h.payload["source_document"],
            section_title=h.payload.get("section_title"),
            page_number=h.payload.get("page_number"),
            kind=h.payload.get("kind", "narrative"),
        )
        for h in hits
    ]


def fuse_context(chunks: list[RetrievedChunk], triples: list[GraphTriple]) -> str:
    """Stage 4: one grounded context block (passages, then graph facts)."""
    parts = ["## Retrieved passages"]
    for i, c in enumerate(chunks, 1):
        loc = f"{c.source_document}, p.{c.page_number}"
        sec = f" | {c.section_title}" if c.section_title else ""
        parts.append(f"[{i}] ({loc}{sec})\n{c.text}")
    if triples:
        parts.append("## Knowledge graph facts\n" + format_triples(triples))
    return "\n\n".join(parts)


@traced("hybrid_retrieve")
def retrieve(
    query: str,
    *,
    client: QdrantClient | None = None,
    driver: Driver | None = None,
    k: int = 5,
    use_graph: bool = True,
    max_hops: int = 2,
    max_triples: int = 40,
) -> HybridResult:
    own_client, own_driver = client is None, driver is None
    client = client or QdrantClient(url=QDRANT_URL)
    try:
        chunks = vector_search(client, query, k)
        result = HybridResult(query=query, chunks=chunks)
        if use_graph:
            driver = driver or GraphDatabase.driver(
                os.environ["NEO4J_URI"],
                auth=(os.environ["NEO4J_USER"], os.environ["NEO4J_PASSWORD"]),
            )
            seen: dict[str, LinkedEntity] = {}
            for text in [query] + [c.text for c in chunks]:
                for e in link_entities(driver, text):
                    seen.setdefault(e.name, e)
            result.entities = list(seen.values())
            result.triples = traverse(driver, list(seen), max_hops=max_hops, limit=max_triples)
        result.context = fuse_context(chunks, result.triples)
        return result
    finally:
        if own_driver and driver is not None:
            driver.close()
        if own_client:
            client.close()


if __name__ == "__main__":
    import sys

    q = " ".join(sys.argv[1:]) or "How does cover cropping affect soil nitrogen?"
    res = retrieve(q)
    print(f"Query: {q}\nEntities: {[e.name for e in res.entities]}\n")
    print(res.context)
