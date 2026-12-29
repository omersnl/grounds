import os
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from grounds import api
from grounds.scenario import Scenario
from grounds.service import Service
from grounds.store import MemoryStore, PostgresStore


@pytest.fixture(scope="module")
def web():
    os.environ.pop("ANTHROPIC_API_KEY", None)
    with TestClient(api.app) as c:
        yield c


def test_run_then_share(web):
    r = web.post("/api/scenarios", json={"weather": {"kind": "snow"}})
    assert r.status_code == 200 and r.json()["basis"] == "forecast"
    again = web.get(f"/api/scenarios/{r.json()['id']}")
    assert again.json() == r.json()


@pytest.mark.parametrize("body", [
    {"event": {"venue_id": "nowhere", "attendees": 100, "start": 1140}},
    {"event": {"venue_id": "scott-stadium", "attendees": 10**9, "start": 1140}},
    {"closed_buildings": ["nope"]}, {"suspended_routes": ["mauve"]}, {"surprise": 1},
    {"closed_buildings": ["newcomb-hall"], "event": {"venue_id": "newcomb-hall", "attendees": 100, "start": 1140}},
])
def test_bad_input_is_rejected(web, body):
    assert web.post("/api/scenarios", json=body).status_code == 422


def test_graph(web):
    g = web.get("/api/graph/shannon-library").json()
    assert {"Stop", "Food"} <= {l["type"] for l in g["links"]}
    assert web.get("/api/graph/route:gold").json()["links"]
    assert web.get("/api/graph/nope").status_code == 404


def test_ask(web):
    r = web.post("/api/ask", json={"text": "Where can I study somewhere quiet?", "minute": 840}).json()
    assert r["by"] == "rules" and r["actions"][0]["places"]


def test_brief(web):
    game = {"event": {"venue_id": "john-paul-jones-arena", "attendees": 9000, "start": 1140, "duration": 130}}
    r = web.post("/api/brief", json=game)
    assert r.status_code == 200 and r.json()["by"] == "rules" and "minutes" in r.json()["answer"]
    assert web.post("/api/brief", json={}).status_code == 422


def test_rate_limit():
    limit = api.Limiter(per_minute=1, burst=2)
    limit.take("a"), limit.take("a"), limit.take("b")
    with pytest.raises(api.HTTPException):
        limit.take("a")


def test_title_does_not_change_the_key():
    assert Scenario(title="a").key() == Scenario(title="b").key() != Scenario(weekend=True).key()


def stores():
    yield MemoryStore()
    if os.environ.get("TEST_DATABASE_URL"):
        yield PostgresStore(os.environ["TEST_DATABASE_URL"])


@pytest.mark.parametrize("store", list(stores()), ids=lambda s: type(s).__name__)
def test_store_round_trip(store):
    store.put("k", {"a": 1}, b"zip")
    store.put("k", {"a": 1}, b"other")
    assert store.get("missing") is None and store.get("k") in (b"zip", b"other")
    store.log_question("hi", "rules", ["study_spots"], 5)
    assert store.ping()


def test_identical_requests_run_once(monkeypatch):
    from grounds import service as module
    runs = []
    monkeypatch.setattr(module, "simulate", lambda s: runs.append(1) or __import__("time").sleep(.2) or {})
    svc = Service(MemoryStore())
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(lambda _: svc.run(Scenario()), range(6)))
    assert len(runs) == 1
