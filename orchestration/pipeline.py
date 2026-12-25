"""
orchestration/pipeline.py

Wires the real agents (planner, retriever, recommender, soil chemistry,
carbon eligibility, reflector) into the Plan-Execute-Reflect state machine and
exposes run_plan().

Assumption flags: the per-practice carbon-input uplift below is an
ILLUSTRATIVE PLACEHOLDER until sequestration parameters are extracted from
cited literature into the graph. Every result that uses it lists it under
"assumptions", so downstream consumers and auditors can see it.
"""

import uuid
from typing import Callable

from agents.carbon_eligibility import ILLUSTRATIVE_METHODOLOGY, Methodology, PlanPractice, evaluate
from agents.methodology_search import SearchFn, add_references
from agents.planner import make_planner, ollama_plan
from agents.recommender import explain, rank_practices
from agents.reflect import climate_conflict, make_reflector
from agents.soil_chemistry import (lime_requirement_t_ha, nutrient_balance, ph_trajectory,
                                   soc_change_summary, soc_stock_t_ha, soc_trajectory)
from observability import traced
from orchestration.graph_state_machine import Agents, build_graph

# ILLUSTRATIVE PLACEHOLDER (t C/ha/yr extra carbon input). Not from literature.
ASSUMED_CARBON_INPUT_UPLIFT = {
    "cover cropping": 1.5, "no-till": 0.8, "biochar application": 1.2,
    "crop rotation": 0.9, "compost application": 1.4,
}
DEFAULT_BASELINE_CARBON_INPUT = 3.0   # t C/ha/yr, overridable via farm_profile
HUMIFICATION_FRACTION = 0.15          # share of carbon input stabilised as SOC (assumption)
MAX_SEQUENCED_PRACTICES = 3


def _schedule(ranked: list, triples: list[dict], farm_profile: dict, horizon_years: int) -> list[dict]:
    """One new practice per year, best supported first, skipping climate conflicts."""
    viable = ranked[:1] + [r for r in ranked[1:]
                           if not climate_conflict(triples, r.practice, farm_profile)]
    limit = max(1, min(MAX_SEQUENCED_PRACTICES, horizon_years))
    return [{"practice": r.practice, "start_year": year, "score": r.score, "citations": r.citations}
            for year, r in enumerate(viable[:limit], start=1)]


def _soc_path(stock: float, horizon_years: int, base: float, decay_rate: float,
              schedule: list[dict]) -> list[float]:
    path = [round(stock, 3)]
    for year in range(1, horizon_years + 1):
        uplift = sum(ASSUMED_CARBON_INPUT_UPLIFT.get(s["practice"].lower(), 0.0)
                     for s in schedule if s["start_year"] <= year)
        path.append(soc_trajectory(path[-1], 1, base + uplift, humification_fraction=HUMIFICATION_FRACTION,
                                   decay_rate=decay_rate)[-1])
    return path


def make_executor(horizon_years: int, retrieve_fn: Callable[[str], dict],
                  methodology: Methodology, use_llm_explanations: bool,
                  methodology_search: SearchFn | None = None):
    @traced("execute_subtask")
    def executor(task: dict, state: dict) -> dict:
        kind, fp = task["kind"], state.get("farm_profile", {})
        results = state.get("subtask_results", {})

        if kind == "assess":
            stock = soc_stock_t_ha(fp["soc_percent"], fp.get("bulk_density", 1.3))
            out = {"soc_stock_t_c_ha": stock}
            if "ph" in fp:
                out["lime_t_ha_to_6_5"] = lime_requirement_t_ha(fp["ph"], 6.5)
            return out

        if kind == "select_practice":
            query = f"{state['goal']} {fp.get('region', '')} {fp.get('climate', '')}".strip()
            if task.get("params", {}).get("scope") == "goal_only":
                query = state["goal"]
            ev = retrieve_fn(query)
            excluded = [e for e in task.get("params", {}).get("exclude", "").split(",") if e]
            ranked = rank_practices(ev["triples"], excluded=excluded, farm_profile=fp)
            if not ranked:
                return {"practice": None, "triples": ev["triples"], "evidence": [ev]}
            top = ranked[0]
            text = explain(top, state["goal"]) if use_llm_explanations else \
                f"{top.practice} (score {top.score}); sources: {'; '.join(top.citations)}"
            return {"practice": top.practice, "score": top.score, "paths": top.paths,
                    "citations": top.citations, "explanation": text,
                    "schedule": (schedule := _schedule(ranked, ev["triples"], fp, horizon_years)),
                    "alternatives": [r.practice for r in ranked[1:4]
                                     if r.practice not in {s["practice"] for s in schedule}],
                    "triples": ev["triples"], "evidence": [ev]}

        practice = next((r["practice"] for r in results.values() if r.get("practice")), None)
        schedule = next((r["schedule"] for r in results.values() if r.get("schedule")), [])
        if kind == "chemistry":
            base = fp.get("baseline_carbon_input_t_ha", DEFAULT_BASELINE_CARBON_INPUT)
            stock = soc_stock_t_ha(fp["soc_percent"], fp.get("bulk_density", 1.3))
            # Assume current management holds SOC steady (equilibrium baseline):
            # choose decay k so that h*base/k == current stock. Only the practice
            # uplift then changes the trajectory.
            h = HUMIFICATION_FRACTION
            k = min(max(h * base / stock, 1e-4), 0.99) if stock > 0 else 0.02
            traj = _soc_path(stock, horizon_years, base, k, schedule)
            rates, previous = {}, 0.0
            for i, step in enumerate(schedule, start=1):
                gain = soc_change_summary(_soc_path(stock, horizon_years, base, k, schedule[:i]))
                rates[step["practice"]] = round(gain["annual_t_co2e_ha_yr"] - previous, 3)
                previous = gain["annual_t_co2e_ha_yr"]
            summ = soc_change_summary(traj) if horizon_years >= 1 else {}
            out = {"soc_trajectory_t_c_ha": traj, **summ, "practice_rates_t_co2e_ha_yr": rates,
                   "assumptions": [*(f"carbon input uplift for {s['practice']}: "
                                     f"{ASSUMED_CARBON_INPUT_UPLIFT.get(s['practice'].lower(), 0.0)} t C/ha/yr "
                                     f"from year {s['start_year']} (illustrative placeholder)" for s in schedule),
                                   "uplifts of stacked practices are assumed to add up",
                                   f"baseline carbon input: {base} t C/ha/yr",
                                   f"baseline assumed at SOC equilibrium (decay rate calibrated to "
                                   f"{round(k, 5)}/yr, humification {h})"]}
            if "ph" in fp:
                out["ph_trajectory"] = ph_trajectory(fp["ph"], horizon_years)
            if "n_applied_kg_ha" in fp:
                out["nitrogen_balance"] = nutrient_balance(
                    fp["n_applied_kg_ha"], fp.get("n_fixed_kg_ha", 0.0),
                    fp.get("n_removal_kg_ha", 0.0)).__dict__
            return out

        if kind == "carbon":
            chem = next((r for r in results.values() if "soc_trajectory_t_c_ha" in r), {})
            area = fp.get("area_ha", 0.0)
            planned = [PlanPractice(name, area, rate)
                       for name, rate in chem.get("practice_rates_t_co2e_ha_yr", {}).items()]
            rep = evaluate(planned or [PlanPractice(practice or "unknown", area, 0.0)],
                           horizon_years, set(fp.get("evidence", [])), methodology)
            return {"status": rep.status.value, "net_tco2e_per_year": rep.net_tco2e_per_year,
                    "total_net_credits": rep.total_net_credits, "missing_evidence": rep.missing_evidence,
                    "checks": add_references([c.__dict__ for c in rep.checks], methodology_search),
                    "methodology": rep.methodology}
        raise ValueError(f"unknown subtask kind {kind}")
    return executor


def build_pipeline_graph(
    horizon_years: int = 3,
    retrieve_fn: Callable[[str], dict] | None = None,
    checkpointer=None,
    methodology: Methodology = ILLUSTRATIVE_METHODOLOGY,
    require_human_for_carbon: bool = False,
    use_llm_explanations: bool = True,
    use_llm_planner: bool | None = None,
    methodology_search: SearchFn | None = None,
):
    """Builds the compiled graph with the real agents wired in."""
    if retrieve_fn is None:
        from agents.graphrag_retriever import gather_evidence
        from agents.methodology_search import search_methodology
        retrieve_fn = gather_evidence
        methodology_search = methodology_search or search_methodology
    agents = Agents(
        planner=make_planner(horizon_years, ollama_plan if (
            use_llm_explanations if use_llm_planner is None else use_llm_planner) else None),
        executor=make_executor(horizon_years, retrieve_fn, methodology, use_llm_explanations,
                               methodology_search),
        reflector=make_reflector(require_human_for_carbon),
    )
    return build_graph(agents, checkpointer=checkpointer)


def run_plan(
    goal: str,
    farm_profile: dict,
    horizon_years: int = 3,
    retrieve_fn: Callable[[str], dict] | None = None,
    checkpointer=None,
    thread_id: str | None = None,
    methodology: Methodology = ILLUSTRATIVE_METHODOLOGY,
    require_human_for_carbon: bool = False,
    use_llm_explanations: bool = True,
):
    """Runs the full pipeline. Returns (final_state, graph, config)."""
    graph = build_pipeline_graph(horizon_years, retrieve_fn, checkpointer, methodology,
                                 require_human_for_carbon, use_llm_explanations)
    cfg = {"configurable": {"thread_id": thread_id or uuid.uuid4().hex}}
    state = graph.invoke({"goal": goal, "farm_profile": farm_profile}, cfg)
    return state, graph, cfg
