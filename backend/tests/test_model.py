"""Does the simulation obey common sense? These guard behaviour, not exact numbers."""
import numpy as np
import pytest

from grounds.baseline import ordinary_day
from grounds.scenario import Scenario
from grounds.simulate import simulate


def test_known_walk(campus):
    minutes = campus.walk_minutes(campus.find("Rotunda"), campus.find("Scott Stadium"))
    assert 11 < minutes < 18


def test_nicknames(campus):
    assert campus.find("Alderman Library")["name"] == "Shannon Library"
    assert campus.find("jpj")["name"] == "John Paul Jones Arena"
    assert campus.find("zzzz") is None


def test_weekday_population_is_near_the_published_total(campus):
    # UVA's 2019 transport plan counts about 38,300 people.
    people = ordinary_day(campus, Scenario()).occupancy[:, 11].sum()
    assert 30_000 < people < 44_000


def test_no_building_overflows(campus):
    for s in (Scenario(), Scenario(day_type="exam", closed_buildings=["shannon-library", "clemons-library"]), Scenario(weather={"kind": "snow"})):
        occ = ordinary_day(campus, s).occupancy
        caps = np.array([b["capacity"] for b in campus.buildings])
        assert (occ <= caps[:, None] + 1e-6).all() and (occ >= 0).all()


def test_closing_a_library_moves_people_and_keeps_the_total(campus):
    a = ordinary_day(campus, Scenario(day_type="exam"))
    b = ordinary_day(campus, Scenario(day_type="exam", closed_buildings=["shannon-library"]))
    ids = [x["id"] for x in campus.buildings]
    assert b.occupancy[ids.index("shannon-library")].sum() == 0
    assert b.occupancy[ids.index("newcomb-hall"), 21] > a.occupancy[ids.index("newcomb-hall"), 21]
    assert a.occupancy[:, 21].sum() == pytest.approx(b.occupancy[:, 21].sum() + b.unplaced, rel=.01)


def test_suspending_a_line_pushes_riders_elsewhere(campus):
    a, b = ordinary_day(campus, Scenario()), ordinary_day(campus, Scenario(suspended_routes=["gold"]))
    assert b.bus_riders["gold"].sum() == 0
    assert b.bus_riders["silver"].sum() > a.bus_riders["silver"].sum()
    assert b.walk_flow.sum() > a.walk_flow.sum()


def test_game_accounts_for_everyone(game_result):
    modes = game_result["event"]["modes"]
    assert sum(modes.values()) == pytest.approx(55_000, abs=5)
    parked = sum(l["cars"] for l in game_result["lots"])
    assert parked + game_result["metrics"]["overflow_cars"] == pytest.approx(game_result["event"]["cars"], abs=50)
    assert all(l["cars"] <= l["open"] + 1 for l in game_result["lots"])


def test_game_is_repeatable(game, game_result):
    assert simulate(game) == game_result


def test_stadium_is_empty_before_and_full_during(campus, game_result):
    row = game_result["occupancy"]["scenario"][[b["id"] for b in campus.buildings].index("scott-stadium")]
    assert row[8] < 100 and row[20] > 45_000 and row[25] < 2_000


def test_bigger_crowds_are_worse(game, game_result):
    smaller = game.model_copy(update={"event": game.event.model_copy(update={"attendees": 30_000})})
    r = simulate(smaller, detail=False)["metrics"]
    assert r["crowding"] < game_result["metrics"]["crowding"]
    assert r["overflow_cars"] < game_result["metrics"]["overflow_cars"]


def test_measures_do_what_they_say(game, game_result):
    now = game_result["metrics"]
    run = lambda m: simulate(game.model_copy(update={"measures": [m]}), detail=False)["metrics"]
    assert run("extra_shuttles")["shuttle_wait"] < now["shuttle_wait"]
    assert run("open_lots")["overflow_cars"] < now["overflow_cars"]
    assert run("stagger_exit")["crowding"] < now["crowding"]
    assert run("open_streets")["crowding"] < now["crowding"]


def test_bus_loops_only_go_forwards(campus):
    # On the Gold Line, North Grounds is a short hop from JPJ but the way back goes round the loop.
    route, ride = campus.route["gold"], campus.ride_minutes["gold"]
    a, b = 0, 5
    assert ride[a, b] < 15
    assert ride[a, b] + ride[b, a] == pytest.approx(sum(route["seconds"]) / 60)


def test_buses_never_carry_negative_riders(campus):
    for load in ordinary_day(campus, Scenario()).bus_load.values():
        assert (load >= -1e-6).all()


def test_weekday_bus_riders_match_uvas_count(campus):
    # Tuned to these, so this guards against drift rather than proving the model right.
    riders = {k: v.sum() for k, v in ordinary_day(campus, Scenario()).bus_riders.items()}
    assert riders["purple"] == pytest.approx(3_400, rel=.05)
    assert sum(riders.values()) == pytest.approx(10_100, rel=.05)
