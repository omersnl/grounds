import numpy as np
import pytest
from pydantic import ValidationError

from grounds import planning
from grounds.planning import Analysis, analyze
from grounds.simulate import allocate_cars


@pytest.mark.parametrize("share, expected, overflow", [
    (0, [0, 3], 5), (.25, [2, 3], 3), (1, [4, 3], 1)])
def test_reserved_access_and_spillover(share, expected, overflow):
    used, left, times = allocate_cars(np.array([3, 5]), np.array([4, 3]), np.ones(2),
                                      np.array([True, False]), share)
    assert used == pytest.approx(expected)
    assert left == pytest.approx(overflow)
    assert used.sum() + left == pytest.approx(8)
    assert times.sum(axis=1) == pytest.approx(used)


def test_limits_and_synergy(monkeypatch, jpj):
    def fake(s, detail):
        delay = 5 if set(s.measures) == {"early_doors", "open_lots"} else 12 if s.measures else 10
        return {"metrics": {"lost": delay}}

    monkeypatch.setattr(planning, "simulate", fake)
    def query(**kwargs):
        return Analysis(scenario=jpj, limits=dict(budget=2000, staff=7, buses=0) | kwargs)
    result = analyze(query())
    assert result["measures"] == ("early_doors", "open_lots")
    assert (result["after"], result["cost"], result["staff"]) == (5, 2000, 7)
    assert analyze(query(staff=6))["measures"] == ()
    assert analyze(query(budget=1999))["measures"] == ()
    assert analyze(query(budget=0))["runs"] == 1
    assert analyze(query(buses=3))["runs"] > result["runs"]
    assert query().tag() != query(staff=6).tag()
    with pytest.raises(ValidationError):
        query(staff=-1)


def test_sold_out_sweep(monkeypatch, jpj):
    jpj = jpj.model_copy(deep=True)
    jpj.event.attendees = 14623
    jpj.measures = ["open_lots"]
    def fake(s, detail):
        assert s.measures == ["open_lots"]
        return {"metrics": {"lost": 7, "clear_minutes": 20}}
    monkeypatch.setattr(planning, "simulate", fake)
    samples = analyze(Analysis(scenario=jpj))["samples"]
    assert [r["attendance"] for r in samples] == [13161, 13892, 14623]
