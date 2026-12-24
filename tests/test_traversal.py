"""Traversal tests. Pure tests always run; the Neo4j test is skipped if the DB is down."""
import os
import uuid

import pytest
from dotenv import load_dotenv

from graph.traversal import GraphTriple, format_triples, link_entities, traverse

load_dotenv()


def test_format_triples_includes_provenance():
    t = GraphTriple("Cover cropping", "fixesNutrient", "Nitrogen", "doc.pdf, p.3", 0.9)
    line = format_triples([t])
    assert "Cover cropping" in line and "fixesNutrient" in line and "doc.pdf, p.3" in line and "0.90" in line


def test_empty_inputs():
    assert link_entities(None, "  ") == []   # no DB touched for blank text
    assert traverse(None, []) == []


@pytest.fixture
def driver():
    from neo4j import GraphDatabase
    try:
        d = GraphDatabase.driver(os.environ["NEO4J_URI"], auth=(os.environ["NEO4J_USER"], os.environ["NEO4J_PASSWORD"]))
        d.verify_connectivity()
    except Exception:
        pytest.skip("Neo4j not available")
    yield d
    d.close()


def test_two_hop_reaches_practice_from_crop(driver):
    tag = uuid.uuid4().hex[:6]
    prac, nut, crop = f"Zzprac{tag}", f"Zznut{tag}", f"Zzcrop{tag}"
    with driver.session() as s:
        s.run(
            "MERGE (p:Practice {name:$p}) MERGE (n:Nutrient {name:$n}) MERGE (c:Crop {name:$c}) "
            "MERGE (p)-[:fixesNutrient {source_citation:'t', confidence_score:0.9}]->(n) "
            "MERGE (c)-[:depletes {source_citation:'t', confidence_score:0.8}]->(n)",
            p=prac, n=nut, c=crop,
        )
    try:
        linked = link_entities(driver, f"what does {crop} need?")
        assert [e.name for e in linked] == [crop]
        one = {(t.subject, t.object) for t in traverse(driver, [crop], max_hops=1)}
        two = {(t.subject, t.object) for t in traverse(driver, [crop], max_hops=2)}
        assert (prac, nut) not in one      # practice is 2 hops away
        assert (prac, nut) in two          # surfaced via the shared nutrient
    finally:
        with driver.session() as s:
            s.run("MATCH (n) WHERE n.name IN $names DETACH DELETE n", names=[prac, nut, crop])


def test_plural_node_names_link_to_singular_text(driver):
    tag = uuid.uuid4().hex[:6]
    plural, ies = f"Zz{tag} residues", f"Zz{tag} properties"
    with driver.session() as s:
        s.run("MERGE (:Practice {name:$a}) MERGE (:SoilProperty {name:$b})", a=plural, b=ies)
    try:
        linked = link_entities(driver, f"zz{tag} residue and zz{tag} property")
        assert {e.name for e in linked} == {plural, ies}
    finally:
        with driver.session() as s:
            s.run("MATCH (n) WHERE n.name IN $names DETACH DELETE n", names=[plural, ies])
