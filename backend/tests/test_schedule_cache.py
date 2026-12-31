import gzip
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event

from grounds import service
from grounds.planning import Analysis
from grounds.scenario import Scenario
from grounds.store import MemoryStore


def test_scheduled_game_bypasses_busy_slot_and_survives_eviction(tmp_path, monkeypatch, jpj):
    monkeypatch.setenv("SIM_SLOTS", "1")
    monkeypatch.setenv("GROUNDS_FORECASTS", str(tmp_path))
    key = service.Service.key(jpj)
    result = gzip.compress(json.dumps({"id": key}).encode())
    (tmp_path / key).write_bytes(result)
    (tmp_path / (key + "-advice")).write_bytes(gzip.compress(b'{"runs":12}'))
    svc = service.Service(MemoryStore(limit=0))
    with svc._slot():
        assert svc.run(jpj) == svc.saved(key) == result
        assert json.loads(gzip.decompress(svc.advice(jpj))) == {"runs": 12}
        assert svc.saved("../" + key) is None


def test_comparison_yields_to_waiting_game_and_reuses_trials(monkeypatch, jpj):
    monkeypatch.setenv("SIM_SLOTS", "1")
    svc = service.Service(MemoryStore())
    started, release = Event(), Event()
    calls = []

    def fake(s, detail=True):
        calls.append("map" if detail else "trial")
        if len(calls) == 1:
            started.set()
            assert release.wait(5)
        return {"metrics": {"lost": 10}, "kpis": []}

    monkeypatch.setattr(service, "simulate", fake)
    request = Analysis(scenario=jpj, limits={"budget": 800, "staff": 3, "buses": 0})
    with ThreadPoolExecutor(2) as pool:
        plan = pool.submit(svc.analysis, request)
        assert started.wait(5)
        game = pool.submit(svc.run, Scenario())
        with svc.available:
            assert svc.available.wait_for(lambda: bool(svc.queue), timeout=2)
        release.set()
        game.result(timeout=5)
        plan.result(timeout=5)
    assert calls == ["trial", "map", "trial"]
    request.limits.budget = 900
    svc.analysis(request)
    assert len(calls) == 3


def test_full_map_provides_trial_metrics_without_a_second_simulation(monkeypatch, jpj):
    svc = service.Service(MemoryStore())
    calls = []
    def fake(s, detail=True):
        calls.append(detail)
        return {"metrics": {"lost": 8}, "kpis": []}
    monkeypatch.setattr(service, "simulate", fake)
    svc.run(jpj)
    request = Analysis(scenario=jpj, limits={"budget": 0, "staff": 0, "buses": 0})
    assert json.loads(gzip.decompress(svc.analysis(request)))["before"] == 8
    assert calls == [True]
