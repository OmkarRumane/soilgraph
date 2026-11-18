import json
from pathlib import Path

from eval.graph_retrieval_precision import evaluate, fixture_retrieve_fn, main, score_query

DATA = json.loads(Path("eval/fixture_data.json").read_text(encoding="utf-8"))


def test_score_query_metrics():
    gold = {"query": "q", "target": "Cover cropping",
            "gold_triples": [["Maize", "depletes", "Nitrogen"], ["Nitrogen", "fixedBy", "Cover cropping"]]}
    got = {"passages": ["unrelated text"],
           "triples": [["maize", "DEPLETES", "nitrogen"], ["Nitrogen", "fixedBy", "Cover cropping"], ["a", "b", "c"]]}
    s = score_query(gold, got)
    assert s["target_hit"] == 1.0 and s["triple_recall"] == 1.0 and abs(s["triple_precision"] - 2 / 3) < 1e-9


def test_vector_only_gets_no_triples_and_misses_unmentioned_target():
    gold = {"query": "q", "target": "Cover cropping", "gold_triples": [["a", "b", "c"]]}
    s = score_query(gold, {"passages": ["nothing relevant"], "triples": []})
    assert s == {"target_hit": 0.0, "triple_recall": 0.0, "triple_precision": 0.0}


def test_hybrid_beats_vector_only_on_fixture():
    rep = evaluate(DATA["golden"], fixture_retrieve_fn(DATA))
    assert rep["modes"]["vector_graph"]["target_hit"] > rep["modes"]["vector_only"]["target_hit"]
    assert rep["delta_target_hit"] > 0
    assert rep["modes"]["vector_graph"]["triple_recall"] > 0


def test_cli_gate_passes_and_fails(capsys):
    assert main(["--fixture", "--min-delta", "0.1"]) == 0
    assert main(["--fixture", "--min-delta", "5"]) == 1          # impossible bar -> gate fails


def test_empty_live_golden_set_is_not_an_error(capsys):
    assert main(["--golden", "eval/golden_set.json"]) == 0
