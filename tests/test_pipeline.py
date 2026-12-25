"""End-to-end pipeline test with a fake retriever (no Neo4j/Qdrant/LLM needed)."""
from agents.planner import default_plan, make_planner
from orchestration.pipeline import run_plan


def T(s, rel, o, conf, cite):
    return {"subject": s, "relation": rel, "object": o, "confidence_score": conf, "source_citation": cite}


FAKE_TRIPLES = [
    T("Agroforestry", "improves", "Soil organic matter", 0.95, "fao.pdf, p.9"),
    T("Agroforestry", "fixesNutrient", "Nitrogen", 0.95, "fao.pdf, p.9"),
    T("Agroforestry", "requiresClimate", "Tropical zone", 0.9, "fao.pdf, p.10"),
    T("Cover cropping", "improves", "Soil organic matter", 0.8, "usda.pdf, p.2"),
    T("Cover cropping", "fixesNutrient", "Nitrogen", 0.8, "usda.pdf, p.2"),
]


def fake_retrieve(query):
    return {"query": query, "passages": [], "triples": FAKE_TRIPLES, "entities": [], "context": ""}


FARM = {"region": "Midwest", "climate": "temperate", "soc_percent": 2.0, "bulk_density": 1.3,
        "ph": 5.6, "area_ha": 200.0, "evidence": ["baseline soil samples", "land tenure proof",
                                                  "management records"]}


def test_default_plan_has_all_stages_in_order():
    assert [t["kind"] for t in default_plan("g", 3)] == ["assess", "select_practice", "chemistry", "carbon"]


def test_planner_rejects_invalid_llm_plan_and_falls_back():
    bad = lambda goal, yrs: {"subtasks": [{"kind": "carbon", "description": "only carbon"}]}
    plan = make_planner(3, llm_plan=bad)({"goal": "g"})
    assert [t["kind"] for t in plan] == ["assess", "select_practice", "chemistry", "carbon"]


def test_planner_uses_valid_llm_plan():
    custom = default_plan("g", 3)
    custom[0]["description"] = "LLM-written assessment step"
    plan = make_planner(3, llm_plan=lambda g, y: {"subtasks": custom})({"goal": "g"})
    assert plan[0]["description"] == "LLM-written assessment step"


def test_full_run_replans_away_from_climate_conflict_and_finishes():
    state, _, _ = run_plan("Raise soil organic carbon over 5 years", FARM, horizon_years=5,
                           retrieve_fn=fake_retrieve, use_llm_explanations=False)
    assert state["status"] == "finalized"
    # Highest-scoring practice (Agroforestry) conflicts with the temperate farm -> replan.
    decisions = [r["decision"] for r in state["reflection_history"]]
    assert "replan" in decisions
    assert state["excluded_practices"] == ["Agroforestry"]
    sel = state["subtask_results"][1]
    assert sel["practice"] == "Cover cropping" and sel["citations"] == ["usda.pdf, p.2"]
    chem = state["subtask_results"][2]
    assert chem["soc_trajectory_t_c_ha"][-1] > chem["soc_trajectory_t_c_ha"][0]
    assert any("placeholder" in a for a in chem["assumptions"])        # assumptions are surfaced
    carbon = state["subtask_results"][3]
    assert carbon["status"] in {"eligible", "needs_review", "not_eligible"}
    assert "ILLUSTRATIVE" in carbon["methodology"]


def test_no_evidence_escalates_instead_of_looping():
    empty = lambda q: {"query": q, "passages": [], "triples": [], "entities": [], "context": ""}
    state, _, _ = run_plan("goal", FARM, retrieve_fn=empty, use_llm_explanations=False)
    assert state["status"] == "escalated"


def test_plan_sequences_compatible_practices_and_scores_them_together():
    triples = FAKE_TRIPLES + [T("No-till", "improves", "Soil organic matter", 0.5, "usda.pdf, p.4")]
    retrieve = lambda q: {"query": q, "passages": [], "triples": triples, "entities": [], "context": ""}
    state, _, _ = run_plan("Raise soil organic carbon", FARM, horizon_years=5,
                           retrieve_fn=retrieve, use_llm_explanations=False)
    schedule = state["subtask_results"][1]["schedule"]
    assert [(s["practice"], s["start_year"]) for s in schedule] == [("Cover cropping", 1), ("No-till", 2)]
    chem = state["subtask_results"][2]
    rates = chem["practice_rates_t_co2e_ha_yr"]
    assert set(rates) == {"Cover cropping", "No-till"} and all(r > 0 for r in rates.values())
    assert abs(sum(rates.values()) - chem["annual_t_co2e_ha_yr"]) < 0.01


def test_schedule_never_exceeds_the_horizon():
    triples = FAKE_TRIPLES + [T("No-till", "improves", "Soil organic matter", 0.5, "usda.pdf, p.4")]
    retrieve = lambda q: {"query": q, "passages": [], "triples": triples, "entities": [], "context": ""}
    state, _, _ = run_plan("goal", FARM, horizon_years=1, retrieve_fn=retrieve, use_llm_explanations=False)
    assert [s["start_year"] for s in state["subtask_results"][1]["schedule"]] == [1]


def test_carbon_checks_cite_methodology_passages_without_changing_results():
    from agents.methodology_search import add_references

    check = {"rule": "min_area_ha", "passed": False, "detail": "d"}
    passage = {"chunk_id": "m-1", "source": "method.pdf, p.3", "text": "Minimum area."}
    [cited] = add_references([check], lambda query: [passage])
    assert cited == {**check, "references": [passage]}

    def broken(query):
        raise ConnectionError("qdrant down")

    assert [c["references"] for c in add_references([check, check], broken)] == [[], []]


def test_live_wiring_passes_methodology_search_to_the_carbon_step():
    from orchestration.pipeline import build_pipeline_graph

    asked = []
    graph = build_pipeline_graph(5, fake_retrieve, use_llm_explanations=False,
                                 methodology_search=lambda q: asked.append(q) or [])
    state = graph.invoke({"goal": "Raise soil carbon", "farm_profile": FARM},
                         {"configurable": {"thread_id": "m"}})
    assert asked and all("references" in c for c in state["subtask_results"][3]["checks"])
