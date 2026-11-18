"""
agents/graphrag_retriever.py

GraphRAG Retriever agent (design doc 3.3): given a subtask query, runs the
hybrid retrieval pipeline and returns evidence in a plain, serialisable form
that can be stored in LangGraph state with full provenance.
"""

from dataclasses import asdict

from rag.hybrid_retrieval import HybridResult, retrieve


def evidence_from_result(res: HybridResult) -> dict:
    return {
        "query": res.query,
        "passages": [
            {"chunk_id": c.chunk_id, "source": f"{c.source_document}, p.{c.page_number}",
             "section": c.section_title, "score": round(c.score, 4), "text": c.text}
            for c in res.chunks
        ],
        "triples": [asdict(t) for t in res.triples],
        "entities": [e.name for e in res.entities],
        "context": res.context,
    }


def gather_evidence(query: str, k: int = 4, use_graph: bool = True, max_hops: int = 2) -> dict:
    """Retrieve vector passages + graph facts for `query` (design doc 4.3)."""
    return evidence_from_result(retrieve(query, k=k, use_graph=use_graph, max_hops=max_hops))
