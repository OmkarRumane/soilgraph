"""
rag/vector_store.py

Stage 2b of the dual-representation pipeline (Section 4.1) — the VECTOR
side. Embeds Chunk objects (rag/chunking.py output) via a local Ollama
embedding model and writes them into Qdrant.

Concurrency design: Ollama's embedding endpoint is called concurrently
via a thread pool (embedding calls are I/O-bound — waiting on the local
Ollama server — so threads, not multiprocessing, are the right tool).
Qdrant writes are batched, since one upsert call with many points is far
more efficient than one call per point.
"""

import os
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
from dotenv import load_dotenv
from qdrant_client import QdrantClient
from qdrant_client.models import (Distance, FieldCondition, Filter, FilterSelector, MatchAny,
                                  PointStruct, VectorParams)

from rag.chunking import Chunk
from rag.hybrid_retrieval import METHODOLOGY_COLLECTION

load_dotenv()

_MOJIBAKE_MARKERS = ("Â·", "Â ", "â€", "Ã¢")  # extend if new patterns surface

def _assert_clean(chunk: Chunk) -> None:
    for marker in _MOJIBAKE_MARKERS:
        if marker in chunk.text:
            raise ValueError(
                f"Mojibake marker '{marker}' found in {chunk.chunk_id} — "
                f"ingestion cleaning failed upstream."
            )

OLLAMA_BASE_URL = os.environ["OLLAMA_BASE_URL"]
EMBEDDING_MODEL = os.environ["EMBEDDING_MODEL"]
EMBEDDING_DIM = int(os.environ["EMBEDDING_DIM"])
QDRANT_URL = os.environ["QDRANT_URL"]
QDRANT_COLLECTION = os.environ["QDRANT_COLLECTION"]

MAX_WORKERS = 4          # concurrent embedding requests to Ollama
QDRANT_BATCH_SIZE = 64   # points per upsert call


def _embed_one(text: str) -> list[float]:
    """Calls Ollama's embedding endpoint for a single piece of text."""
    response = requests.post(
        f"{OLLAMA_BASE_URL}/api/embeddings",
        json={"model": EMBEDDING_MODEL, "prompt": text},
        timeout=60,
    )
    response.raise_for_status()
    return response.json()["embedding"]


def embed_chunks(chunks: list[Chunk]) -> list[tuple[Chunk, list[float]]]:
    """
    Embeds all chunks concurrently via a thread pool.

    Returns (chunk, vector) pairs. Order is not guaranteed to match input
    order (concurrent completion order varies) — callers must not assume
    chunks[i] corresponds to the i-th result; that's exactly why we return
    pairs rather than a parallel list of vectors.
    """
    results: list[tuple[Chunk, list[float]]] = []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        future_to_chunk = {
            executor.submit(_embed_one, chunk.text): chunk for chunk in chunks
        }
        for future in as_completed(future_to_chunk):
            chunk = future_to_chunk[future]
            try:
                vector = future.result()
                results.append((chunk, vector))
            except Exception as e:
                # One bad chunk (e.g. a malformed table that produces
                # empty text) shouldn't take down the whole batch — log
                # and continue, don't silently drop without a trace.
                print(f"  WARNING: failed to embed {chunk.chunk_id}: {e}")
    return results


def ensure_collection(client: QdrantClient, collection: str = QDRANT_COLLECTION) -> None:
    """Creates the Qdrant collection if it doesn't already exist. Idempotent."""
    existing = [c.name for c in client.get_collections().collections]
    if collection not in existing:
        client.create_collection(
            collection_name=collection,
            vectors_config=VectorParams(size=EMBEDDING_DIM, distance=Distance.COSINE),
        )
        print(f"Created Qdrant collection '{collection}'")
    else:
        print(f"Qdrant collection '{collection}' already exists")


def upsert_chunks(client: QdrantClient, embedded: list[tuple[Chunk, list[float]]],
                  collection: str = QDRANT_COLLECTION) -> None:
    """Writes (chunk, vector) pairs into Qdrant in batches."""
    points = []
    for chunk, vector in embedded:
        _assert_clean(chunk)
        points.append(
            PointStruct(
                id=str(uuid.uuid5(uuid.NAMESPACE_URL, chunk.chunk_id)),
                vector=vector,
                payload={
                    "chunk_id": chunk.chunk_id,
                    "text": chunk.text,
                    "kind": chunk.kind.value,
                    "source_document": chunk.source_document,
                    "section_title": chunk.section_title,
                    "page_number": chunk.page_number,
                    "token_count": chunk.token_count,
                },
            )
        )

    documents = sorted({chunk.source_document for chunk, _ in embedded})
    if documents:
        client.delete(collection_name=collection, points_selector=FilterSelector(filter=Filter(
            must=[FieldCondition(key="source_document", match=MatchAny(any=documents))])))

    for i in range(0, len(points), QDRANT_BATCH_SIZE):
        batch = points[i : i + QDRANT_BATCH_SIZE]
        client.upsert(collection_name=collection, points=batch)
    print(f"Upserted {len(points)} points into '{collection}'")

if __name__ == "__main__":
    from pathlib import Path

    from rag.ingestion import parse_corpus
    from rag.chunking import chunk_elements

    client = QdrantClient(url=QDRANT_URL)
    for raw_dir, collection in (("data/raw", QDRANT_COLLECTION),
                                ("data/raw/methodologies", METHODOLOGY_COLLECTION)):
        if not Path(raw_dir).is_dir():
            continue
        ensure_collection(client, collection)
        for filename, elements in parse_corpus(raw_dir).items():
            chunks = chunk_elements(elements)
            print(f"Embedding {len(chunks)} chunks from {filename} ...")
            embedded = embed_chunks(chunks)
            if len(embedded) < len(chunks):
                print(f"  NOTE: {len(chunks) - len(embedded)} chunk(s) failed to embed")
            upsert_chunks(client, embedded, collection)
