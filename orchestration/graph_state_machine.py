"""
orchestration/graph_state_machine.py

LangGraph Plan-Execute-Reflect state machine (design doc section 3).

    make_plan -> run_subtask -> reflect --continue--> run_subtask (next) | finalize
                          |--replan-------> make_plan (changes the approach)
                          |--escalate-----> human_review (interrupt)

Key properties:
- REPLAN, NOT RETRY (3.2 / 6.4): on "replan" the planner receives the
  reflection (reason + practices to exclude) and must return a materially
  different subtask. If it returns the same subtask it is treated as a retry
  and escalated instead of looping.
- replan_count is tracked per subtask and capped (MAX_REPLANS = 3), after
  which the run escalates to human review (3.5).
- State is checkpointed (SqliteSaver) so a run can pause at human_review
  and resume later (3.5).
- The agents are injected via `Agents`, so the control flow is testable
  without an LLM and the real LLM-backed agents plug in unchanged.
"""

import operator
from dataclasses import dataclass
from typing import Annotated, Any, Callable, Literal, TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, StateGraph

MAX_REPLANS = 3

Decision = Literal["continue", "replan", "escalate"]


class State(TypedDict, total=False):
    goal: str
    farm_profile: dict
    plan: list[dict]                                   # ordered subtasks {kind, description, params, status}
    current: int                                       # index of the active subtask
    subtask_results: dict[int, dict]
    retrieved_evidence: Annotated[list[dict], operator.add]
    reflection_history: Annotated[list[dict], operator.add]
    replan_count: dict[int, int]
    excluded_practices: list[str]
    status: str                                        # running | finalized | escalated | rejected
    escalation_reason: str | None
    human_decision: str | None                         # approve | reject
    final_plan: dict | None


@dataclass
class Reflection:
    decision: Decision
    reason: str
    exclude_practices: tuple[str, ...] = ()


@dataclass
class Agents:
    """Injected behaviours. All are plain callables over dict state."""
    planner: Callable[[State], list[dict]]                     # full plan; on replan, replacement subtask(s) for the failed one
    executor: Callable[[dict, State], dict]                    # (subtask, state) -> result (may include "evidence")
    reflector: Callable[[dict, dict, State], Reflection]       # (subtask, result, state)


def _signature(task: dict) -> tuple:
    return (task.get("kind"), tuple(sorted((task.get("params") or {}).items())))


def can_approve(state: State) -> bool:
    """True when the run paused for sign-off, not because planning failed."""
    history = state.get("reflection_history") or []
    return bool(history) and history[-1]["decision"] == "escalate"


def build_graph(agents: Agents, checkpointer: BaseCheckpointSaver | None = None):
    def plan_node(state: State) -> dict:
        replanning = state.get("status") == "replanning"
        new_tasks = agents.planner(state)
        if not replanning:
            plan = [{**t, "status": "pending"} for t in new_tasks]
            return {"plan": plan, "current": 0, "status": "running", "replan_count": {},
                    "subtask_results": {}, "excluded_practices": [], "reflection_history": []}

        cur = state["current"]
        old = state["plan"][cur]
        tail = [{**t, "status": "pending"} for t in new_tasks]
        if not tail or _signature(tail[0]) == _signature(old):
            # Planner repeated the same approach: that is a retry, not a replan.
            return {"status": "escalated",
                    "escalation_reason": f"replan of subtask {cur} did not change the approach"}
        # Targeted replan: replace only the failed subtask; later subtasks stay.
        return {"plan": state["plan"][:cur] + tail + state["plan"][cur + 1:], "status": "running"}

    def execute_node(state: State) -> dict:
        cur = state["current"]
        task = state["plan"][cur]
        result = agents.executor(task, state)
        results = dict(state.get("subtask_results", {}))
        results[cur] = result
        out: dict[str, Any] = {"subtask_results": results}
        if result.get("evidence"):
            out["retrieved_evidence"] = list(result["evidence"])
        return out

    def reflect_node(state: State) -> dict:
        cur = state["current"]
        task = state["plan"][cur]
        refl = agents.reflector(task, state["subtask_results"][cur], state)
        entry = {"subtask": cur, "decision": refl.decision, "reason": refl.reason,
                 "exclude": list(refl.exclude_practices)}
        out: dict[str, Any] = {"reflection_history": [entry]}
        plan = list(state["plan"])

        if refl.decision == "continue":
            plan[cur] = {**plan[cur], "status": "done"}
            out["plan"] = plan
            out["current"] = cur + 1
            return out

        if refl.decision == "replan":
            counts = dict(state.get("replan_count", {}))
            counts[cur] = counts.get(cur, 0) + 1
            out["replan_count"] = counts
            plan[cur] = {**plan[cur], "status": "failed"}
            out["plan"] = plan
            if counts[cur] > MAX_REPLANS:
                out.update(status="escalated",
                           escalation_reason=f"subtask {cur} exceeded {MAX_REPLANS} replans")
                return out
            out["excluded_practices"] = sorted(
                set(state.get("excluded_practices", [])) | set(refl.exclude_practices))
            out["status"] = "replanning"
            return out

        out.update(status="escalated", escalation_reason=refl.reason)
        return out

    def route_after_reflect(state: State) -> str:
        if state.get("status") == "escalated":
            return "human_review"
        if state.get("status") == "replanning":
            return "make_plan"
        return "finalize" if state["current"] >= len(state["plan"]) else "run_subtask"

    def route_after_plan(state: State) -> str:
        return "human_review" if state.get("status") == "escalated" else "run_subtask"

    def human_review_node(state: State) -> dict:
        # Graph is compiled with interrupt_before=["human_review"]; reaching
        # this body means a human resumed the run after reviewing.
        decision = state.get("human_decision")
        if decision == "reject":
            return {"status": "rejected", "human_decision": None}
        if decision != "approve" or not can_approve(state):
            return {"status": "escalated", "human_decision": None}
        cur = state["current"]
        plan = list(state["plan"])
        plan[cur] = {**plan[cur], "status": "done"}
        return {"plan": plan, "current": cur + 1, "status": "running",
                "human_decision": None, "escalation_reason": None,
                "reflection_history": [{"subtask": cur, "decision": "approved",
                                        "reason": "approved by human reviewer", "exclude": []}]}

    def route_after_review(state: State) -> str:
        if state.get("status") != "running":
            return END
        return "finalize" if state["current"] >= len(state["plan"]) else "run_subtask"

    def finalize_node(state: State) -> dict:
        return {"status": "finalized",
                "final_plan": {"goal": state.get("goal"), "subtasks": state["plan"],
                               "results": state["subtask_results"],
                               "evidence": state.get("retrieved_evidence", []),
                               "reflections": state.get("reflection_history", [])}}

    g = StateGraph(State)
    g.add_node("make_plan", plan_node)
    g.add_node("run_subtask", execute_node)
    g.add_node("reflect", reflect_node)
    g.add_node("human_review", human_review_node)
    g.add_node("finalize", finalize_node)
    g.set_entry_point("make_plan")
    g.add_conditional_edges("make_plan", route_after_plan, {"run_subtask": "run_subtask", "human_review": "human_review"})
    g.add_edge("run_subtask", "reflect")
    g.add_conditional_edges("reflect", route_after_reflect,
                            {"run_subtask": "run_subtask", "make_plan": "make_plan",
                             "human_review": "human_review", "finalize": "finalize"})
    g.add_conditional_edges("human_review", route_after_review,
                            {"run_subtask": "run_subtask", "finalize": "finalize", END: END})
    g.add_edge("finalize", END)
    return g.compile(checkpointer=checkpointer, interrupt_before=["human_review"])
