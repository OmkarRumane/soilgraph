from fastapi.testclient import TestClient

from api.main import _neo4j_http_url, create_app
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
    url = f"/plans/{data['thread_id']}/resume"
    assert c.post(url).status_code == 422
    resumed = c.post(url, json={"approved": True}).json()
    assert resumed["paused_for_human_review"] is False and resumed["status"] == "finalized"
    assert c.post(url, json={"approved": True}).status_code == 409   # no longer paused


def test_human_review_can_reject(tmp_path):
    c = client(tmp_path)
    data = c.post("/plans", json={**BODY, "require_human_for_carbon": True}).json()
    resumed = c.post(f"/plans/{data['thread_id']}/resume", json={"approved": False}).json()
    assert resumed["status"] == "rejected" and resumed["paused_for_human_review"] is False


def test_api_key_is_enforced_when_set(tmp_path, monkeypatch):
    monkeypatch.setenv("SOILGRAPH_API_KEY", "test-key")
    c = client(tmp_path)
    assert c.get("/plans/nope").status_code == 401
    assert c.get("/plans/nope", headers={"X-API-Key": "wrong"}).status_code == 401
    assert c.get("/plans/nope", headers={"X-API-Key": "test-key"}).status_code == 404


def test_neo4j_health_url_follows_the_driver_host(monkeypatch):
    monkeypatch.delenv("NEO4J_HTTP_URL", raising=False)
    monkeypatch.setenv("NEO4J_URI", "bolt://neo4j:7687")
    assert _neo4j_http_url() == "http://neo4j:7474"


def test_health_reports_services(tmp_path):
    h = client(tmp_path).get("/health").json()
    assert set(h) == {"qdrant", "ollama", "neo4j_http"}


def test_built_web_app_is_served_without_hiding_the_api(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    import api.main

    (tmp_path / "index.html").write_text("<title>SoilGraph</title>", encoding="utf-8")
    monkeypatch.setattr(api.main, "WEB_DIST", tmp_path)
    client = TestClient(api.main.create_app(checkpoint_db=str(tmp_path / "c.sqlite")))
    assert "SoilGraph" in client.get("/").text
    assert client.get("/plans/unknown").status_code == 404


def test_saved_plans_are_listed_newest_first(tmp_path):
    from fastapi.testclient import TestClient

    from api.main import create_app

    empty = lambda q: {"query": q, "passages": [], "triples": [], "entities": [], "context": ""}
    client = TestClient(create_app(retrieve_fn=empty, checkpoint_db=str(tmp_path / "c.sqlite"),
                                   use_llm_explanations=False))
    assert client.get("/plans").json() == []
    farm = {"soc_percent": 1.0, "area_ha": 5}
    first = client.post("/plans", json={"goal": "first goal", "farm_profile": farm}).json()["thread_id"]
    second = client.post("/plans", json={"goal": "second goal", "farm_profile": farm}).json()["thread_id"]
    listed = client.get("/plans").json()
    assert [p["thread_id"] for p in listed] == [second, first]
    assert listed[0]["goal"] == "second goal" and listed[0]["status"] == "escalated"


def test_incomplete_paused_plan_says_it_cannot_be_approved(tmp_path):
    from fastapi.testclient import TestClient

    from api.main import create_app

    empty = lambda q: {"query": q, "passages": [], "triples": [], "entities": [], "context": ""}
    client = TestClient(create_app(retrieve_fn=empty, checkpoint_db=str(tmp_path / "c.sqlite"),
                                   use_llm_explanations=False))
    plan = client.post("/plans", json={"goal": "a goal", "farm_profile": {"soc_percent": 1.0, "area_ha": 5}}).json()
    assert plan["paused_for_human_review"] and not plan["can_approve"]
