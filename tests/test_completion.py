import json

from agents.carbon_eligibility import load_methodology
from agents.planner import make_planner
from agents.recommender import rank_practices
from rag import semantic_scholar


def T(s, region=None):
    return {"subject": s, "relation": "improves", "object": "Soil structure", "confidence_score": 0.8,
            "source_citation": "d.pdf, p.1", "region_applicability": region}


def test_edges_limited_to_another_region_count_for_less():
    ranked = rank_practices([T("No-till", "tropical"), T("Cover cropping")], farm_profile={"climate": "temperate"})
    assert [(r.practice, r.score) for r in ranked] == [("Cover cropping", 0.8), ("No-till", 0.4)]


def test_llm_plan_is_used_and_its_params_are_dropped():
    def llm(goal, years):
        return {"subtasks": [{"kind": k, "description": "tailored", "params": {"exclude": "x"}}
                             for k in ("assess", "select_practice", "chemistry", "carbon")]}
    plan = make_planner(3, llm)({"goal": "g"})
    assert plan[0]["description"] == "tailored" and plan[1]["params"] == {}


def test_replan_without_exclusions_changes_the_query_scope():
    state = {"status": "replanning", "current": 0, "plan": [{"kind": "select_practice", "description": "x", "params": {}}]}
    assert make_planner()(state)[0]["params"]["scope"] == "goal_only"


def test_methodology_loads_from_json(tmp_path):
    path = tmp_path / "m.json"
    path.write_text(json.dumps({"name": "n", "registry": "r", "eligible_practices": ["No-till"],
                                "min_project_years": 1, "min_area_ha": 1, "min_net_tco2e_per_year": 0,
                                "buffer_pool_percent": 10, "leakage_percent": 0, "required_evidence": []}))
    assert load_methodology(str(path)).eligible_practices == frozenset({"no-till"})


def test_only_https_pdfs_are_saved(tmp_path, monkeypatch):
    class Reply:
        content = b"%PDF-1.7"

        def raise_for_status(self):
            pass

    monkeypatch.setattr(semantic_scholar.requests, "get", lambda *a, **k: Reply())
    saved = semantic_scholar.download([{"title": "A/B: c", "openAccessPdf": {"url": "https://x/y.pdf"}},
                                       {"title": "no", "openAccessPdf": {"url": "http://x/y.pdf"}},
                                       {"title": "none", "openAccessPdf": None}], str(tmp_path))
    assert [p.name for p in saved] == ["a-b-c.pdf"]


def test_extraction_drops_malformed_triples():
    from graph.extraction_pipeline import ExtractionResult

    good = {"subject": "Cover cropping", "subject_type": "Practice", "relation": "improves",
            "object": "Soil organic carbon", "object_type": "SoilProperty", "confidence": 0.9}
    bad = {**good, "relation": None, "object": None}
    result = ExtractionResult.model_validate({"triples": [good, bad]})
    assert [t.subject for t in result.triples] == ["Cover cropping"]


def test_ragas_samples_carry_contexts_and_reference():
    from types import SimpleNamespace

    from eval.ragas_suite import build_samples

    res = SimpleNamespace(context="ctx", chunks=[SimpleNamespace(text="chunk")],
                          triples=[SimpleNamespace(as_line=lambda: "a improves b")])
    gold = {"query": "q", "gold_triples": [["a", "improves", "b"]]}
    [sample] = build_samples([gold], lambda _: res, lambda q, c: "ans")
    assert sample == {"user_input": "q", "response": "ans",
                      "retrieved_contexts": ["chunk", "a improves b"], "reference": "a improves b"}


def test_practice_hints_match_word_starts_only():
    from graph.extraction_pipeline import _name_ok

    assert not _name_ok("Climate change", "Practice")
    for name in ("Liming", "Lime application", "No-till", "Cover cropping"):
        assert _name_ok(name, "Practice"), name


def test_nodes_and_relationships_carry_region_provenance():
    from unittest.mock import MagicMock

    from graph.extraction_pipeline import ExtractedTriple, write_triples

    driver = MagicMock()
    triple = ExtractedTriple(subject="Cover cropping", subject_type="Practice", relation="improves",
                             object="Soil pH", object_type="SoilProperty", confidence=0.9, region="Semi-arid")
    write_triples(driver, [triple], MagicMock(chunk_id="c1", source_document="d.pdf", page_number=1))
    call = driver.session.return_value.__enter__.return_value.run.call_args
    for alias in ("s", "o", "r"):
        assert f"{alias}.region_applicability = $region" in call.args[0]
    assert call.kwargs["region"] == "Semi-arid"
