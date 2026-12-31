import gzip
import json

import numpy as np
from fastapi.testclient import TestClient

from grounds import api, baseline, service
from grounds.scenario import Weather
from grounds.store import MemoryStore


def test_stream_resume_and_cached_advice(monkeypatch, jpj):
    calls = []

    def fake(s, detail=True):
        calls.append(tuple(s.measures))
        return {"metrics": dict(lost=15 - len(s.measures), crowding=1, clear_minutes=10,
                                overflow_cars=0, shuttle_wait=0), "kpis": []}

    monkeypatch.setattr(service, "simulate", fake)
    monkeypatch.delenv("GROUNDS_FORECASTS", raising=False)
    with TestClient(api.app) as client:
        svc = service.Service(MemoryStore())
        monkeypatch.setattr(api, "service", svc)
        stream = svc.advice_updates(jpj)
        assert next(stream)["run"] == 1
        option = next(stream)["option"]
        stream.close()
        assert len(calls) == 2 and svc.saved(svc.key(jpj, "advice")) is None
        response = client.post("/api/advice/stream", json=jpj.model_dump())
        assert response.headers["content-type"].startswith("text/event-stream")
        events = [json.loads(line[6:]) for line in response.iter_lines() if line.startswith("data: ")]
        assert events[1] == {"option": option}
        assert len(calls) == len(set(calls))
        final = events[-1]["advice"]
        assert final["runs"] == len(calls) - 1
        assert list(svc.advice_updates(jpj)) == [{"advice": final}]
        assert json.loads(gzip.decompress(svc.advice(jpj))) == final


def test_baked_background_matches_live_day(tmp_path, monkeypatch, campus, jpj):
    s = jpj.model_copy(update={"weather": Weather(kind="rain", start=1021)})
    day = baseline.ordinary_day(campus, s)
    baseline.save_day(tmp_path, s)
    monkeypatch.setenv("GROUNDS_FORECASTS", str(tmp_path))
    baseline._day.cache_clear()
    monkeypatch.setattr(baseline, "occupancy", lambda *_: (_ for _ in ()).throw(AssertionError("cache miss")))
    other = s.model_copy(update={"weather": Weather(kind="rain", start=1059)})
    baked = baseline.ordinary_day(campus, other)
    assert baked.unplaced == day.unplaced
    for field in ("occupancy", "walk_flow", "bus_load", "bus_seats", "bus_riders"):
        original, stored = getattr(day, field), getattr(baked, field)
        if isinstance(original, dict):
            assert original.keys() == stored.keys()
            for key in original:
                np.testing.assert_array_equal(original[key], stored[key])
        else:
            np.testing.assert_array_equal(original, stored)
