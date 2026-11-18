from fastapi.testclient import TestClient

from api.main import create_app
from tests.test_pipeline import FAKE_TRIPLES


def fake_retrieve(q):
    return {"query": q, "passages": [], "triples": FAKE_TRIPLES, "entities": [], "context": ""}


BODY = {
    "goal": "Raise soil organic carbon over 5 years",
    "horizon_years": 5,
    "farm_profile": {"region": "Midwest", "climate": "temperate", "soc_percent": 2.0, "ph": 5.6,
                     "area_ha": 200, "evidence": ["baseline soil samples", "land tenure proof",
                                                  "management records"]},
}


def client(tmp_path):
    return TestClient(create_app(fake_retrieve, str(tmp_path / "c.sqlite"), use_llm_explanations=False))


def test_create_and_fetch_plan(tmp_path):
    c = client(tmp_path)
    r = c.post("/plans", json=BODY)
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "finalized" and data["excluded_practices"] == ["Agroforestry"]
    assert data["results"]["1"]["practice"] == "Cover cropping"
    again = c.get(f"/plans/{data['thread_id']}").json()
    assert again["status"] == "finalized" and again["results"]["3"]["status"] == "eligible"


def test_invalid_input_is_rejected_with_422(tmp_path):
    bad = {**BODY, "farm_profile": {**BODY["farm_profile"], "soc_percent": 99}}
    assert client(tmp_path).post("/plans", json=bad).status_code == 422


def test_unknown_thread_is_404(tmp_path):
    assert client(tmp_path).get("/plans/nope").status_code == 404


def test_human_review_pause_and_resume(tmp_path):
    c = client(tmp_path)
    data = c.post("/plans", json={**BODY, "require_human_for_carbon": True}).json()
    assert data["paused_for_human_review"] is True and "sign-off" in data["escalation_reason"]
    resumed = c.post(f"/plans/{data['thread_id']}/resume").json()
    assert resumed["paused_for_human_review"] is False
    assert c.post(f"/plans/{data['thread_id']}/resume").status_code == 409   # no longer paused


def test_health_reports_services(tmp_path):
    h = client(tmp_path).get("/health").json()
    assert set(h) == {"qdrant", "ollama", "neo4j_http"}
