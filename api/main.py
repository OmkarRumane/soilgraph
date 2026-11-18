"""
api/main.py

FastAPI layer (design doc section 5). Typed request/response models around
the Plan-Execute-Reflect pipeline.

    GET  /health                 service reachability (Neo4j, Qdrant, Ollama)
    POST /plans                  run a plan; returns the thread_id and result
    GET  /plans/{thread_id}      read a checkpointed run (also paused ones)
    POST /plans/{thread_id}/resume   resume a run paused at human review

Runs are checkpointed in SQLite (CHECKPOINT_DB, default data/checkpoints.sqlite)
so they can be inspected and resumed after a restart.

Run locally:  uvicorn api.main:app --reload
"""

import os
from typing import Callable

import requests
from fastapi import FastAPI, HTTPException
from langgraph.checkpoint.sqlite import SqliteSaver
from pydantic import BaseModel, Field

from orchestration.pipeline import build_pipeline_graph, run_plan


class FarmProfile(BaseModel):
    region: str | None = None
    climate: str | None = None
    soc_percent: float = Field(..., ge=0, le=60, description="Soil organic carbon, %")
    bulk_density: float = Field(1.3, ge=0.3, le=2.0, description="g/cm3")
    ph: float | None = Field(None, gt=0, lt=14)
    area_ha: float = Field(..., gt=0)
    evidence: list[str] = Field(default_factory=list, description="Evidence documents held")
    baseline_carbon_input_t_ha: float | None = Field(None, ge=0)
    n_applied_kg_ha: float | None = Field(None, ge=0)
    n_fixed_kg_ha: float | None = Field(None, ge=0)
    n_removal_kg_ha: float | None = Field(None, ge=0)


class PlanRequest(BaseModel):
    goal: str = Field(..., min_length=5)
    farm_profile: FarmProfile
    horizon_years: int = Field(3, ge=1, le=30)
    require_human_for_carbon: bool = False


class PlanResponse(BaseModel):
    thread_id: str
    status: str
    paused_for_human_review: bool = False
    escalation_reason: str | None = None
    plan: list[dict] = []
    results: dict = {}
    reflections: list[dict] = []
    excluded_practices: list[str] = []


def _response(thread_id: str, values: dict, paused: bool) -> PlanResponse:
    return PlanResponse(
        thread_id=thread_id,
        status=values.get("status", "unknown"),
        paused_for_human_review=paused,
        escalation_reason=values.get("escalation_reason"),
        plan=values.get("plan", []),
        results={str(k): v for k, v in values.get("subtask_results", {}).items()},
        reflections=values.get("reflection_history", []),
        excluded_practices=values.get("excluded_practices", []),
    )


def _ping(url: str) -> bool:
    try:
        return requests.get(url, timeout=2).status_code < 500
    except Exception:
        return False


def create_app(
    retrieve_fn: Callable[[str], dict] | None = None,
    checkpoint_db: str | None = None,
    use_llm_explanations: bool = True,
) -> FastAPI:
    app = FastAPI(title="SoilGraph", version="0.1.0")
    db = checkpoint_db or os.environ.get("CHECKPOINT_DB", "data/checkpoints.sqlite")
    os.makedirs(os.path.dirname(os.path.abspath(db)), exist_ok=True)

    @app.get("/health")
    def health() -> dict:
        return {
            "qdrant": _ping(os.environ.get("QDRANT_URL", "http://localhost:6333") + "/collections"),
            "ollama": _ping(os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434") + "/api/tags"),
            "neo4j_http": _ping("http://localhost:7474"),
        }

    @app.post("/plans", response_model=PlanResponse)
    def create_plan(req: PlanRequest) -> PlanResponse:
        with SqliteSaver.from_conn_string(db) as saver:
            try:
                state, graph, cfg = run_plan(
                    req.goal, req.farm_profile.model_dump(exclude_none=True), req.horizon_years,
                    retrieve_fn=retrieve_fn, checkpointer=saver,
                    require_human_for_carbon=req.require_human_for_carbon,
                    use_llm_explanations=use_llm_explanations)
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e))
            snap = graph.get_state(cfg)
            return _response(cfg["configurable"]["thread_id"], snap.values, bool(snap.next))

    def _load(saver, thread_id: str):
        graph = build_pipeline_graph(retrieve_fn=retrieve_fn, checkpointer=saver,
                                     use_llm_explanations=use_llm_explanations)
        cfg = {"configurable": {"thread_id": thread_id}}
        snap = graph.get_state(cfg)
        if not snap.values:
            raise HTTPException(status_code=404, detail="unknown thread_id")
        return graph, cfg, snap

    @app.get("/plans/{thread_id}", response_model=PlanResponse)
    def get_plan(thread_id: str) -> PlanResponse:
        with SqliteSaver.from_conn_string(db) as saver:
            _, _, snap = _load(saver, thread_id)
            return _response(thread_id, snap.values, bool(snap.next))

    @app.post("/plans/{thread_id}/resume", response_model=PlanResponse)
    def resume_plan(thread_id: str) -> PlanResponse:
        with SqliteSaver.from_conn_string(db) as saver:
            graph, cfg, snap = _load(saver, thread_id)
            if not snap.next:
                raise HTTPException(status_code=409, detail="run is not paused")
            graph.invoke(None, cfg)
            snap = graph.get_state(cfg)
            return _response(thread_id, snap.values, bool(snap.next))

    return app


app = create_app()
