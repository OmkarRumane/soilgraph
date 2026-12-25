"""
agents/methodology_search.py

The retrieval half of the Carbon Credit Eligibility agent (design doc 3.3):
finds passages in ingested registry methodology documents that relate to each
rule. The passages are references for a reviewer; they never change a rule's
pass or fail result, which stays with agents/carbon_eligibility.py.

Put methodology PDFs in data/raw/methodologies/ and run `python -m rag.vector_store`.
"""

from typing import Callable

from qdrant_client import QdrantClient

from observability import traced
from rag.hybrid_retrieval import METHODOLOGY_COLLECTION, QDRANT_URL, vector_search

RULE_QUERIES = {
    "eligible_practice_present": "eligible project activities and agricultural land management practices",
    "min_project_years": "minimum project duration and crediting period",
    "min_area_ha": "minimum project area",
    "min_net_sequestration": "net carbon removals, buffer pool deduction and leakage",
    "required_evidence": "monitoring, reporting and verification documents required",
}

SearchFn = Callable[[str], list[dict]]


@traced("methodology_search")
def search_methodology(query: str, k: int = 2) -> list[dict]:
    client = QdrantClient(url=QDRANT_URL)
    try:
        return [{"chunk_id": c.chunk_id, "source": f"{c.source_document}, p.{c.page_number}", "text": c.text}
                for c in vector_search(client, query, k, collection=METHODOLOGY_COLLECTION)]
    finally:
        client.close()


def add_references(checks: list[dict], search_fn: SearchFn | None) -> list[dict]:
    """Attaches related passages to each check; none if the search is unavailable."""
    out = []
    for check in checks:
        references: list[dict] = []
        if search_fn is not None and check["rule"] in RULE_QUERIES:
            try:
                references = search_fn(RULE_QUERIES[check["rule"]])
            except Exception:
                search_fn = None
        out.append({**check, "references": references})
    return out
