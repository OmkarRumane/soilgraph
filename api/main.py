"""
api/main.py

FastAPI layer (design doc section 5). Typed request/response models around
the Plan-Execute-Reflect pipeline.

    GET  /health                 service reachability (Neo4j, Qdrant, Ollama)
    GET  /plans                  list saved runs, newest first
    POST /plans                  run a plan; returns the thread_id and result
    GET  /plans/{thread_id}      read a checkpointed run (also paused ones)
    POST /plans/{thread_id}/resume   approve or reject a run paused at human review

When SOILGRAPH_API_KEY is set, /plans routes require it in the X-API-Key header.

Runs are checkpointed in SQLite (CHECKPOINT_DB, default data/checkpoints.sqlite)
so they can be inspected and resumed after a restart.

Run locally:  uvicorn api.main:app --reload
"""

import os
import secrets
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

import requests
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from langgraph.checkpoint.sqlite import SqliteSaver
from neo4j.exceptions import ServiceUnavailable
from pydantic import BaseModel, Field
from qdrant_client.http.exceptions import ResponseHandlingException

from agents.carbon_eligibility import ILLUSTRATIVE_METHODOLOGY, load_methodology
from orchestration.graph_state_machine import can_approve
from orchestration.pipeline import build_pipeline_graph, run_plan

WEB_DIST = Path(__file__).resolve().parents[1] / "web" / "dist"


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
    horizon_years: int = Field(5, ge=1, le=30)
    require_human_for_carbon: bool = False


class ResumeRequest(BaseModel):
    approved: bool


class PlanResponse(BaseModel):
    thread_id: str
    status: str
    paused_for_human_review: bool = False
    can_approve: bool = False
    escalation_reason: str | None = None
    plan: list[dict] = []
    results: dict = {}
    reflections: list[dict] = []
    excluded_practices: list[str] = []


class PlanSummary(BaseModel):
    thread_id: str
    goal: str
    status: str
    paused_for_human_review: bool
    updated_at: str


def _response(thread_id: str, values: dict, paused: bool) -> PlanResponse:
    return PlanResponse(
        thread_id=thread_id,
        status=values.get("status", "unknown"),
        paused_for_human_review=paused,
        can_approve=paused and can_approve(values),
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


def _neo4j_http_url() -> str:
    host = urlparse(os.environ.get("NEO4J_URI", "")).hostname or "localhost"
    return os.environ.get("NEO4J_HTTP_URL", f"http://{host}:7474")


def require_api_key(x_api_key: str | None = Header(None)) -> None:
    expected = os.environ.get("SOILGRAPH_API_KEY")
    if expected and not secrets.compare_digest((x_api_key or "").encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="invalid or missing API key")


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
            "neo4j_http": _ping(_neo4j_http_url()),
        }

    methodology_file = os.environ.get("METHODOLOGY_FILE")
    methodology = load_methodology(methodology_file) if methodology_file else ILLUSTRATIVE_METHODOLOGY

    def unavailable(request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(status_code=503,
                            content={"detail": f"a backing service is unavailable ({type(exc).__name__})"})

    for error in (requests.ConnectionError, requests.Timeout, ServiceUnavailable, ResponseHandlingException):
        app.add_exception_handler(error, unavailable)

    auth = [Depends(require_api_key)]

    @app.post("/plans", response_model=PlanResponse, dependencies=auth)
    def create_plan(req: PlanRequest) -> PlanResponse:
        with SqliteSaver.from_conn_string(db) as saver:
            try:
                state, graph, cfg = run_plan(
                    req.goal, req.farm_profile.model_dump(exclude_none=True), req.horizon_years,
                    retrieve_fn=retrieve_fn, checkpointer=saver, methodology=methodology,
                    require_human_for_carbon=req.require_human_for_carbon,
                    use_llm_explanations=use_llm_explanations)
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e))
            snap = graph.get_state(cfg)
            return _response(cfg["configurable"]["thread_id"], snap.values, bool(snap.next))

    def _load(saver, thread_id: str):
        graph = build_pipeline_graph(retrieve_fn=retrieve_fn, checkpointer=saver,
                                     methodology=methodology,
                                     use_llm_explanations=use_llm_explanations)
        cfg = {"configurable": {"thread_id": thread_id}}
        snap = graph.get_state(cfg)
        if not snap.values:
            raise HTTPException(status_code=404, detail="unknown thread_id")
        return graph, cfg, snap

    @app.get("/plans", response_model=list[PlanSummary], dependencies=auth)
    def list_plans(limit: int = 50) -> list[PlanSummary]:
        with SqliteSaver.from_conn_string(db) as saver:
            latest: dict[str, str] = {}
            for item in saver.list(None):
                latest.setdefault(item.config["configurable"]["thread_id"], item.checkpoint["ts"])
            graph = build_pipeline_graph(retrieve_fn=retrieve_fn, checkpointer=saver,
                                         methodology=methodology,
                                         use_llm_explanations=use_llm_explanations)
            plans = []
            for thread_id, updated_at in sorted(latest.items(), key=lambda p: p[1], reverse=True)[:max(limit, 0)]:
                snap = graph.get_state({"configurable": {"thread_id": thread_id}})
                plans.append(PlanSummary(
                    thread_id=thread_id, goal=snap.values.get("goal", ""),
                    status=snap.values.get("status", "unknown"),
                    paused_for_human_review=bool(snap.next), updated_at=updated_at))
            return plans

    @app.get("/plans/{thread_id}", response_model=PlanResponse, dependencies=auth)
    def get_plan(thread_id: str) -> PlanResponse:
        with SqliteSaver.from_conn_string(db) as saver:
            _, _, snap = _load(saver, thread_id)
            return _response(thread_id, snap.values, bool(snap.next))

    @app.post("/plans/{thread_id}/resume", response_model=PlanResponse, dependencies=auth)
    def resume_plan(thread_id: str, req: ResumeRequest) -> PlanResponse:
        with SqliteSaver.from_conn_string(db) as saver:
            graph, cfg, snap = _load(saver, thread_id)
            if not snap.next:
                raise HTTPException(status_code=409, detail="run is not paused")
            if req.approved and not can_approve(snap.values):
                raise HTTPException(status_code=409, detail="run cannot be approved, only rejected")
            graph.update_state(cfg, {"human_decision": "approve" if req.approved else "reject"})
            graph.invoke(None, cfg)
            snap = graph.get_state(cfg)
            return _response(thread_id, snap.values, bool(snap.next))

    if WEB_DIST.is_dir():
        app.mount("/", StaticFiles(directory=WEB_DIST, html=True), name="web")

    return app


app = create_app()
