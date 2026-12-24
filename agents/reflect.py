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

import re

from orchestration.graph_state_machine import Reflection

_GENERIC_TERMS = {"and", "climate", "region", "regions", "zone", "zones", "area", "areas", "the"}


def _tokens(value: str | None) -> set[str]:
    text = re.sub(r"\b(sub|semi)[- ]", r"\1", (value or "").lower())
    return {w for w in re.findall(r"[a-z]+", text) if len(w) > 2} - _GENERIC_TERMS


def _compatible(required: str, farm_profile: dict) -> bool:
    need = _tokens(required)
    region, climate = _tokens(farm_profile.get("region")), _tokens(farm_profile.get("climate"))
    return bool(need) and (need <= region | climate or any(t and t <= need for t in (region, climate)))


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
    if not (_tokens(farm_profile.get("region")) | _tokens(farm_profile.get("climate"))):
        return None
    if any(_compatible(region, farm_profile) for region in required):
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
