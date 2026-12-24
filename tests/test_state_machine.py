"""
Tests for the Plan-Execute-Reflect state machine. Agents are stubs, so no
LLM, Neo4j or Qdrant is needed. test_replan_changes_approach is the
"replanning, not retrying" case required by design doc 6.4.
"""
from langgraph.checkpoint.sqlite import SqliteSaver

from orchestration.graph_state_machine import MAX_REPLANS, Agents, Reflection, build_graph

# A tropical-only practice conflicts with a temperate farm (a requiresClimate conflict).
CLIMATE_CONFLICT = {"Tropical agroforestry": "tropical"}


def planner_factory(calls):
    def planner(state):
        calls.append(state.get("status"))
        if state.get("status") == "replanning":
            excluded = state.get("excluded_practices", [])
            choice = "Tropical agroforestry"
            for cand in ("Tropical agroforestry", "Cover cropping", "No-till"):
                if cand not in excluded:
                    choice = cand
                    break
            return [{"kind": "select_practice", "description": f"Select {choice}",
                     "params": {"practice": choice}}]
        return [
            {"kind": "assess", "description": "Assess soil", "params": {}},
            {"kind": "select_practice", "description": "Select practice",
             "params": {"practice": "Tropical agroforestry"}},
            {"kind": "carbon", "description": "Estimate carbon", "params": {}},
        ]
    return planner


def executor(task, state):
    return {"kind": task["kind"], "practice": task["params"].get("practice"),
            "evidence": [{"source": "doc.pdf, p.2", "task": task["kind"]}]}


def climate_reflector(task, result, state):
    p = result.get("practice")
    if p in CLIMATE_CONFLICT and state["farm_profile"]["climate"] != CLIMATE_CONFLICT[p]:
        return Reflection("replan", f"{p} requires {CLIMATE_CONFLICT[p]} climate", (p,))
    return Reflection("continue", "ok")


def run(agents, thread="t1", saver=None):
    graph = build_graph(agents, checkpointer=saver)
    cfg = {"configurable": {"thread_id": thread}}
    out = graph.invoke({"goal": "3-year transition", "farm_profile": {"climate": "temperate"}}, cfg)
    return graph, cfg, out


def test_happy_path_finalizes_without_replan():
    ok = Agents(planner_factory([]), executor, lambda t, r, s: Reflection("continue", "ok"))
    _, _, out = run(ok)
    assert out["status"] == "finalized"
    assert [t["status"] for t in out["final_plan"]["subtasks"]] == ["done"] * 3
    assert len(out["retrieved_evidence"]) == 3


def test_replan_changes_approach():
    calls = []
    _, _, out = run(Agents(planner_factory(calls), executor, climate_reflector))
    assert out["status"] == "finalized"
    assert calls == [None, "replanning"]                      # planner re-invoked once
    chosen = out["final_plan"]["subtasks"][1]["params"]["practice"]
    assert chosen == "Cover cropping"                         # materially different subtask
    assert out["excluded_practices"] == ["Tropical agroforestry"]
    assert out["replan_count"] == {1: 1}
    assert [r["decision"] for r in out["reflection_history"]] == ["continue", "replan", "continue", "continue"]


def test_identical_replan_is_escalated_not_retried():
    def stubborn_planner(state):
        return [{"kind": "select_practice", "description": "x", "params": {"practice": "Tropical agroforestry"}}]
    always_replan = lambda t, r, s: Reflection("replan", "bad", ())
    graph, cfg, out = run(Agents(stubborn_planner, executor, always_replan))
    assert out["status"] == "escalated"
    assert "did not change the approach" in out["escalation_reason"]


def test_replan_cap_escalates_after_max_replans():
    n = {"i": 0}

    def varying_planner(state):
        n["i"] += 1
        return [{"kind": "select_practice", "description": "x", "params": {"practice": f"P{n['i']}"}}]
    always_replan = lambda t, r, s: Reflection("replan", "still bad", ())
    _, _, out = run(Agents(varying_planner, executor, always_replan))
    assert out["status"] == "escalated"
    assert out["replan_count"][0] == MAX_REPLANS + 1
    assert "exceeded" in out["escalation_reason"]


def test_escalate_decision_pauses_before_human_review_and_resumes(tmp_path):
    esc = lambda t, r, s: Reflection("escalate", "carbon claim needs human sign-off")
    db = str(tmp_path / "ckpt.sqlite")
    with SqliteSaver.from_conn_string(db) as saver:
        graph, cfg, out = run(Agents(planner_factory([]), executor, esc), saver=saver)
        snap = graph.get_state(cfg)
        assert snap.next == ("human_review",)                  # paused at the interrupt
        assert snap.values["escalation_reason"] == "carbon claim needs human sign-off"
    # New saver instance on the same file: the paused run survives (durable checkpointing).
    with SqliteSaver.from_conn_string(db) as saver2:
        graph2 = build_graph(Agents(planner_factory([]), executor, esc), checkpointer=saver2)
        assert graph2.get_state(cfg).next == ("human_review",)
        graph2.invoke(None, cfg)                               # human resumes
        assert graph2.get_state(cfg).next == ()
