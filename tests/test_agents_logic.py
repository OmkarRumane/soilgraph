from agents.recommender import explain, rank_practices
from agents.reflect import climate_conflict, make_reflector


def T(s, rel, o, conf=0.9, cite="d.pdf, p.1"):
    return {"subject": s, "relation": rel, "object": o, "confidence_score": conf, "source_citation": cite}


TRIPLES = [
    T("Cover cropping", "fixesNutrient", "Nitrogen", 0.9),
    T("Cover cropping", "improves", "Soil organic matter", 0.8, "d.pdf, p.2"),
    T("No-till", "improves", "Soil structure", 0.7),
    T("Nitrogen", "fixedBy", "Biochar", 0.5),
    T("Maize", "depletes", "Nitrogen", 0.9),               # not a practice edge: ignored
]


def test_ranking_is_confidence_weighted_and_cited():
    ranked = rank_practices(TRIPLES)
    assert [r.practice for r in ranked] == ["Cover cropping", "No-till", "Biochar"]
    assert ranked[0].score == 1.7
    assert ranked[0].citations == ["d.pdf, p.1", "d.pdf, p.2"]
    assert "(Cover cropping) -[fixesNutrient]-> (Nitrogen)" in ranked[0].paths


def test_excluded_practices_skipped_case_insensitively():
    assert "Cover cropping" not in [r.practice for r in rank_practices(TRIPLES, excluded=["cover CROPPING"])]


def test_requires_climate_edges_do_not_add_score():
    only_climate = [T("Agroforestry", "requiresClimate", "Tropical zone")]
    assert rank_practices(only_climate) == []


def test_climate_conflict_detected_and_unknown_is_not_conflict():
    t = [T("Agroforestry", "requiresClimate", "Tropical zone")]
    assert climate_conflict(t, "Agroforestry", {"climate": "temperate"})
    assert climate_conflict(t, "Agroforestry", {"climate": "tropical"}) is None
    assert climate_conflict([], "Agroforestry", {"climate": "temperate"}) is None
    assert climate_conflict(t, "Agroforestry", {}) is None


def test_reflector_replans_on_conflict_and_excludes_practice():
    refl = make_reflector()
    task = {"kind": "select_practice"}
    state = {"farm_profile": {"climate": "temperate"}}
    res = {"practice": "Agroforestry", "triples": [T("Agroforestry", "requiresClimate", "Tropical zone")]}
    r = refl(task, res, state)
    assert r.decision == "replan" and r.exclude_practices == ("Agroforestry",)
    assert refl(task, {"practice": None}, state).decision == "replan"
    assert refl(task, {"practice": "Cover cropping", "triples": []}, state).decision == "continue"


def test_reflector_human_signoff_for_carbon_is_optional():
    assert make_reflector()({"kind": "carbon"}, {}, {}).decision == "continue"
    assert make_reflector(True)({"kind": "carbon"}, {}, {}).decision == "escalate"


def test_explain_falls_back_to_template_when_llm_unreachable(monkeypatch):
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:9")   # nothing listens here
    rec = rank_practices(TRIPLES)[0]
    text = explain(rec, "improve nitrogen", timeout=2)
    assert "Cover cropping" in text and "d.pdf, p.1" in text


def test_one_shared_word_is_not_a_climate_match():
    t = [T("Agroforestry", "requiresClimate", "Temperate humid")]
    assert climate_conflict(t, "Agroforestry", {"climate": "tropical humid"})
    assert climate_conflict(t, "Agroforestry", {"climate": "temperate"}) is None
    assert climate_conflict(t, "Agroforestry", {"region": "Midwest", "climate": "humid temperate"}) is None


def test_ranking_skips_entities_that_are_not_practices():
    from agents.recommender import rank_practices

    triples = [{"subject": "Soil carbon", "relation": "affectedBy", "object": "Climate change",
                "confidence_score": 0.9, "source_citation": "d.pdf"}]
    assert rank_practices(triples) == []
