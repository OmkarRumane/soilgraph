"""
graph/traversal.py

Graph half of the hybrid retrieval pattern (Section 4.3, stages 2-3):

  2. Entity linking  - find Neo4j nodes whose names occur in a piece of text
                       (the user query or retrieved chunks).
  3. Graph traversal - from the linked nodes, walk 1-2 hops to surface
                       causally connected entities that vector similarity
                       alone would miss (e.g. nitrogen -> fixedBy -> cover
                       cropping), returning triples WITH provenance.

Everything here is read-only against Neo4j. Relationship types are never
interpolated from user input; traversal is type-agnostic and relies on the
schema-validated data already in the graph.
"""

from dataclasses import dataclass

from neo4j import Driver

MAX_HOPS_LIMIT = 2  # design doc: 1-2 hop traversal


@dataclass(frozen=True)
class LinkedEntity:
    label: str
    name: str


@dataclass(frozen=True)
class GraphTriple:
    subject: str
    relation: str
    object: str
    source_citation: str | None
    confidence_score: float | None
    region_applicability: str | None = None

    def as_line(self) -> str:
        conf = f"{self.confidence_score:.2f}" if self.confidence_score is not None else "n/a"
        return f"({self.subject}) -[{self.relation}]-> ({self.object})  [src: {self.source_citation}; conf: {conf}]"


def link_entities(driver: Driver, text: str, limit: int = 25) -> list[LinkedEntity]:
    """Returns graph nodes whose name, or its singular, appears in `text` (case-insensitive)."""
    if not text or not text.strip():
        return []
    with driver.session() as session:
        rows = session.run(
            """
            MATCH (n)
            WHERE n.name IS NOT NULL AND size(n.name) > 2
            WITH n, toLower(n.name) AS name, toLower($text) AS text
            WHERE text CONTAINS name
               OR (size(name) > 4 AND name ENDS WITH 'ies' AND text CONTAINS left(name, size(name) - 3) + 'y')
               OR (size(name) > 3 AND name ENDS WITH 's' AND NOT name ENDS WITH 'ss'
                   AND text CONTAINS left(name, size(name) - 1))
            RETURN labels(n)[0] AS label, n.name AS name
            ORDER BY size(n.name) DESC
            LIMIT $limit
            """,
            text=text, limit=limit,
        )
        return [LinkedEntity(r["label"], r["name"]) for r in rows]


def traverse(
    driver: Driver,
    entity_names: list[str],
    max_hops: int = 2,
    limit: int = 50,
) -> list[GraphTriple]:
    """
    Collects distinct relationships within `max_hops` of the given nodes.
    Edge direction is preserved in the returned triples, but traversal itself
    is undirected so a Nutrient also reaches the Practices that fix it.
    """
    if not entity_names:
        return []
    hops = max(1, min(int(max_hops), MAX_HOPS_LIMIT))  # int + clamped -> safe to interpolate
    query = f"""
        MATCH p = (start)-[*1..{hops}]-(other)
        WHERE start.name IN $names
        UNWIND relationships(p) AS r
        WITH DISTINCT r
        RETURN startNode(r).name AS s, type(r) AS rel, endNode(r).name AS o,
               r.source_citation AS cite, r.confidence_score AS conf,
               r.region_applicability AS region
        ORDER BY conf DESC
        LIMIT $limit
    """
    with driver.session() as session:
        rows = session.run(query, names=list(entity_names), limit=limit)
        return [GraphTriple(r["s"], r["rel"], r["o"], r["cite"], r["conf"], r["region"]) for r in rows]


def format_triples(triples: list[GraphTriple]) -> str:
    """Compact triple list for context fusion (Section 4.3, stage 4)."""
    return "\n".join(t.as_line() for t in triples)


if __name__ == "__main__":
    import os
    import sys

    from dotenv import load_dotenv
    from neo4j import GraphDatabase

    load_dotenv()
    query = " ".join(sys.argv[1:]) or "How does cover cropping affect nitrogen?"
    driver = GraphDatabase.driver(
        os.environ["NEO4J_URI"], auth=(os.environ["NEO4J_USER"], os.environ["NEO4J_PASSWORD"])
    )
    try:
        ents = link_entities(driver, query)
        print(f"Linked: {[e.name for e in ents]}")
        print(format_triples(traverse(driver, [e.name for e in ents])))
    finally:
        driver.close()
