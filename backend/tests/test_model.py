"""Does the simulation obey common sense? These guard behaviour, not exact numbers."""
import numpy as np
import pytest

from grounds.baseline import ordinary_day
from grounds.scenario import Scenario
from grounds.simulate import recommend, simulate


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


def test_jpj_uses_basketball_lots_not_football_ones(campus, jpj_result):
    rules = campus.jpj["lots"]
    assert {l["id"] for l in jpj_result["lots"]} <= set(rules)
    assert [x["name"] for x in jpj_result["shuttles"]] == ["The Park shuttle"]


def test_reserved_demand_at_jpj(jpj_result):
    lots = {l["id"]: l for l in jpj_result["lots"]}
    reserved = sum(l["cars"] for l in lots.values() if l["rule"] == "pass")
    assert reserved == pytest.approx(jpj_result["event"]["cars"] * .40, abs=2)
    assert lots["arena-parking-garage"]["full_minute"] is None
    assert lots["darden-parking-garage"]["full_minute"] is None


def test_nobody_parks_before_the_lots_open(jpj_result):
    before = (17 * 60 + 15 - 360) // 15                      # lots open at 5:30 for a 7 PM tip
    assert sum(l["fill"][before - 1] for l in jpj_result["lots"]) == 0


def test_closed_copeley_road_carries_no_cars(campus, jpj):
    r = simulate(jpj.model_copy(update={"copeley": "closed"}))
    at = {e: i for i, e in enumerate(r["road_load"]["edges"])}
    usual = simulate(jpj)["road_load"]
    was = {e: i for i, e in enumerate(usual["edges"])}
    assert any(e in was for e in campus.jpj["copeley_edges"]) and not any(e in at for e in campus.jpj["copeley_edges"])


def test_plan_beats_doing_nothing_and_any_single_measure(jpj, jpj_result):
    advice = recommend(jpj, jpj_result)
    plan = advice["plan"]
    assert plan["after"]["lost"] < plan["before"]["lost"]
    assert plan["after"]["lost"] <= min(o["lost"] for o in advice["options"])
    assert simulate(jpj.model_copy(update={"measures": plan["measures"]}), detail=False)["metrics"] == plan["after"]


def test_measures_meet_the_same_luck(jpj):
    # Shuttle riders arrive at random. A measure that doesn't touch the shuttle must not change its story.
    a = simulate(jpj, detail=False)["shuttles"][0]["before"]
    b = simulate(jpj.model_copy(update={"measures": ["stagger_exit"]}), detail=False)["shuttles"][0]["before"]
    assert a == b
