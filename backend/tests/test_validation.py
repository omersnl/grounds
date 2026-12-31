import runpy
from pathlib import Path

import pytest

compare = runpy.run_path(str(Path(__file__).resolve().parents[2] / "pipeline/validate_forecast.py"))["compare"]
SNAP = {"id": "demo", "metrics": {"clear_minutes": 42}, "shuttles": [],
        "lots": [{"id": "a", "walk_minutes": 8, "full_minute": None}]}
ROW = dict(forecast="demo", metric="fill_minute", location="a", source="test", observed="never")


def test_missing_and_categorical_fills():
    assert list(compare(SNAP, [ROW | {"observed": ""}])) == []
    assert list(compare(SNAP, [ROW]))[0][-1] == "match"
    assert list(compare(SNAP, [ROW | {"observed": "1030"}]))[0][-1] == "missed fill"
    assert list(compare(SNAP, [ROW | {"metric": "walk_minutes", "observed": "10"}]))[0][-2] == 2


@pytest.mark.parametrize("bad", [{"source": ""}, {"observed": "nan"}, {"forecast": "other"}])
def test_invalid_rows(bad):
    with pytest.raises(ValueError):
        list(compare(SNAP, [ROW | bad]))
