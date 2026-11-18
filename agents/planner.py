"""
agents/planner.py

Planner agent (design doc 3.3). Produces an ordered list of subtasks, and on
a replan returns replacement subtask(s) for the failed one.

The plan is validated with a Pydantic schema. An LLM planner (Instructor +
local Ollama) can be supplied via `llm_plan`; if it is absent or returns an
invalid plan, the deterministic default plan is used so the pipeline never
depends on a small model producing valid JSON.

On replan, the replacement subtask carries an `exclude` parameter listing the
practices rejected so far. That makes it materially different from the failed
subtask, which the state machine requires (replan, not retry).
"""

from typing import Callable, Literal

from pydantic import BaseModel, Field, ValidationError

Kind = Literal["assess", "select_practice", "chemistry", "carbon"]
REQUIRED_ORDER: tuple[str, ...] = ("assess", "select_practice", "chemistry", "carbon")


class SubtaskSpec(BaseModel):
    kind: Kind
    description: str = Field(min_length=3)
    params: dict[str, str | int | float] = Field(default_factory=dict)


class PlanSpec(BaseModel):
    subtasks: list[SubtaskSpec] = Field(min_length=1)


def default_plan(goal: str, horizon_years: int) -> list[dict]:
    texts = {
        "assess": f"Assess current soil condition for: {goal}",
        "select_practice": "Retrieve evidence and select a region-appropriate regenerative practice",
        "chemistry": f"Estimate nutrient balance, pH and SOC trajectory over {horizon_years} years",
        "carbon": "Score the plan against carbon-credit eligibility rules",
    }
    return [{"kind": k, "description": texts[k], "params": {}} for k in REQUIRED_ORDER]


def _validated(raw: object) -> list[dict] | None:
    try:
        plan = PlanSpec.model_validate(raw)
    except ValidationError:
        return None
    kinds = [s.kind for s in plan.subtasks]
    # Must contain every stage, in order (extra repeated stages are not allowed).
    if kinds != list(REQUIRED_ORDER):
        return None
    return [s.model_dump() for s in plan.subtasks]


def make_planner(
    horizon_years: int = 3,
    llm_plan: Callable[[str, int], object] | None = None,
):
    def plan(state: dict) -> list[dict]:
        goal = state.get("goal", "")
        if state.get("status") == "replanning":
            cur = state["current"]
            failed = state["plan"][cur]
            excluded = ",".join(sorted(state.get("excluded_practices", [])))
            return [{
                "kind": failed["kind"],
                "description": f"{failed['description']} (excluding: {excluded or 'none'})",
                "params": {**failed.get("params", {}), "exclude": excluded},
            }]
        if llm_plan is not None:
            try:
                validated = _validated(llm_plan(goal, horizon_years))
                if validated:
                    return validated
            except Exception:
                pass   # fall through to the deterministic plan
        return default_plan(goal, horizon_years)
    return plan
