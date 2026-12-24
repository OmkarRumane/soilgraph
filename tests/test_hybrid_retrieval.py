"""Hybrid retrieval tests. Fusion is pure; the live test skips if services are down."""
import pytest

from graph.traversal import GraphTriple
from rag.hybrid_retrieval import RetrievedChunk, fuse_context, retrieve


def _chunk(i=1):
    return RetrievedChunk(f"d-{i:04d}", "Legumes fix nitrogen.", 0.9, "d.pdf", "Cover crops", 4)


def test_fuse_context_has_passages_and_graph_facts():
    t = GraphTriple("Cover cropping", "fixesNutrient", "Nitrogen", "d.pdf, p.4", 0.9)
    ctx = fuse_context([_chunk()], [t])
    assert "[1] (d.pdf, p.4 | Cover crops)" in ctx
    assert "Knowledge graph facts" in ctx and "fixesNutrient" in ctx


def test_fuse_context_without_triples_omits_graph_section():
    assert "Knowledge graph facts" not in fuse_context([_chunk()], [])


def test_vector_only_mode_skips_graph():
    try:
        res = retrieve("soil biodiversity", k=2, use_graph=False)
    except Exception:
        pytest.skip("Qdrant/Ollama not available")
    assert res.triples == [] and res.entities == []
    assert 0 < len(res.chunks) <= 2
