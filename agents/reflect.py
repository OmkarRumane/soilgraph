"""
agents/reflect.py

Reflect agent (design doc 3.3 / 6.4). Evaluates a subtask result against the
plan's intent and returns continue / replan / escalate. The checks are
deterministic and graph-based, so a replan is always justified by a concrete,
auditable diagnosis (not a vague model opinion).

Checks implemented:
- Climate conflict: a chosen practice has requiresClimate edges and none of
  the required regions/climates matches the farm's region or climate.
- Missing selection / missing evidence for a practice-selection subtask.
- Optional human sign-off before the carbon-credit claim is finalised
  (design doc 3.1), via require_human_for_carbon.
"""

from orchestration.graph_state_machine import Reflection


def _tokens(*values: str | None) -> set[str]:
    out: set[str] = set()
    for v in values:
        if v:
            out |= {w for w in v.lower().replace("-", " ").split() if len(w) > 2}
    return out


def climate_conflict(triples: list[dict], practice: str, farm_profile: dict) -> str | None:
    """Returns a human-readable conflict description, or None if compatible/unknown.

    Unknown (no requiresClimate edge) is NOT a conflict: absence of evidence
    must not trigger a replan.
    """
    required = [t["object"] for t in triples
                if t["relation"] == "requiresClimate"
                and t["subject"].strip().lower() == practice.strip().lower()]
    if not required:
        return None
    farm = _tokens(farm_profile.get("region"), farm_profile.get("climate"))
    if not farm:
        return None
    for region in required:
        if _tokens(region) & farm:
            return None
    return (f"{practice} requires climate/region {sorted(set(required))} but the farm is "
            f"{farm_profile.get('region') or farm_profile.get('climate')}")


def make_reflector(require_human_for_carbon: bool = False):
    def reflect(task: dict, result: dict, state: dict) -> Reflection:
        kind = task.get("kind")
        if kind == "select_practice":
            practice = result.get("practice")
            if not practice:
                return Reflection("replan", "no practice could be selected from the evidence")
            conflict = climate_conflict(result.get("triples", []), practice,
                                        state.get("farm_profile", {}))
            if conflict:
                return Reflection("replan", conflict, (practice,))
        if kind == "carbon" and require_human_for_carbon:
            return Reflection("escalate", "carbon-credit eligibility claim requires human sign-off")
        return Reflection("continue", "result consistent with plan intent")
    return reflect
