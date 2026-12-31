"""An ordinary day: how full buildings are, who walks where, who takes the bus.

None of this is measured. UVA does not publish live occupancy, so we combine
building size with typical daily rhythms and call the result an estimate. When real
counts arrive (door counters, wifi, dining swipes) they replace CURVES and nothing
downstream changes.

How it works
  1. occupancy  = building capacity x hourly curve for its kind
  2. trips      = a gravity model: people leave buildings in proportion to how full
                  they are and head for busy buildings, preferring nearby ones
  3. mode       = each trip picks walking or a bus line with a logit on travel time
  4. flows      = walkers are loaded onto their shortest paths
"""
from __future__ import annotations

import os
from pathlib import Path
from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from .campus import Campus, get_campus
from .scenario import Scenario

HOURS = 26                       # 0..25, so nights run to 2 AM
BUS_SEATS = 60                   # seated plus standing on a 40 foot transit bus

# How many minutes of walking people would rather do than bother with a bus. Set so an
# ordinary weekday matches the riders UVA counts: 6,700 a day on academic lines and 3,400
# on health system lines (Parking & Transportation, October 2024).
BUS_HASSLE = {"academic": 15.2, "health": 4.5}


def curve(points: dict[int, float]) -> np.ndarray:
    return np.interp(np.arange(HOURS), list(points), list(points.values()))


C = curve
CURVES: dict[str, dict[str, np.ndarray]] = {
    "academic": {
        "academic": C({0: 0, 7: .04, 9: .42, 11: .55, 12: .48, 14: .54, 16: .38, 18: .17, 21: .07, 24: .01, 25: 0}),
        "library": C({0: .12, 6: .03, 9: .2, 12: .45, 15: .62, 18: .5, 21: .66, 23: .4, 25: .15}),
        "dining": C({0: 0, 6: 0, 8: .24, 10: .18, 12: .72, 13: .62, 15: .2, 18: .75, 20: .28, 22: .1, 23: 0, 25: 0}),
        "gym": C({0: 0, 5: 0, 7: .22, 12: .3, 17: .62, 20: .45, 23: .06, 24: 0, 25: 0}),
        "residence": C({0: .93, 7: .88, 10: .42, 14: .34, 18: .45, 22: .74, 25: .92}),
        "apartment": C({0: .92, 7: .86, 10: .45, 14: .36, 18: .5, 22: .74, 25: .9}),
        "hospital": C({0: .5, 6: .58, 9: .92, 15: .9, 18: .66, 25: .5}),
        "office": C({0: 0, 7: .08, 9: .72, 12: .6, 14: .74, 17: .35, 19: .03, 25: 0}),
        "venue": C({0: 0, 8: .02, 11: .1, 14: .12, 18: .16, 21: .12, 23: 0, 25: 0}),
    },
}
CURVES["exam"] = CURVES["academic"] | {
    "academic": CURVES["academic"]["academic"] * .55,
    "library": C({0: .55, 3: .2, 7: .15, 9: .52, 12: .82, 15: .92, 18: .84, 21: .95, 23: .82, 25: .6}),
    "residence": C({0: .9, 7: .88, 10: .56, 14: .47, 18: .5, 22: .7, 25: .86}),
    "gym": CURVES["academic"]["gym"] * .7,
}
CURVES["recess"] = {k: v * {"academic": .08, "library": .1, "dining": .05, "gym": .22, "residence": .08,
                            "apartment": .42, "hospital": 1, "office": .6, "venue": .1}[k]
                    for k, v in CURVES["academic"].items()}
WEEKEND = {"academic": .12, "library": .72, "dining": .8, "gym": .75, "residence": 1.12, "apartment": 1.1,
           "hospital": .62, "office": .05, "venue": 1.3}

# Share of a building's people who set off somewhere else in a given hour.
CHURN = {"academic": .42, "library": .22, "dining": .85, "gym": .55, "residence": .13, "apartment": .10,
         "hospital": .05, "office": .08, "venue": .3, "stadium": 0, "arena": 0}

WEATHER = {      # walking speed, path width, bus speed, bus frequency, attendance on Grounds, road capacity
    "clear": dict(walk=1.0, width=1.0, bus=1.0, freq=1.0, presence=1.0, road=1.0),
    "rain": dict(walk=.95, width=.82, bus=.88, freq=1.0, presence=.96, road=.86),
    "snow": dict(walk=.68, width=.55, bus=.6, freq=.5, presence=.45, road=.55),
}


@dataclass
class Day:
    occupancy: np.ndarray            # building x hour
    walk_flow: np.ndarray            # edge x hour, people per hour
    bus_load: dict[str, np.ndarray]  # route -> hour, riders on the busiest stretch per hour
    bus_seats: dict[str, np.ndarray] # route -> hour, places offered per hour
    bus_riders: dict[str, np.ndarray]
    unplaced: float = 0.0


def weather_by_hour(s: Scenario, field: str) -> np.ndarray:
    h = np.arange(HOURS) * 60
    on = (h + 60 > s.weather.start) & (h < s.weather.end)
    return np.where(on, WEATHER[s.weather.kind][field], 1.0)


def headways(campus: Campus, s: Scenario) -> dict[str, np.ndarray]:
    """Minutes between buses, per route and hour. Infinity means not running."""
    out = {}
    for r in campus.routes:
        h = np.full(HOURS, np.inf)
        if r["id"] not in s.suspended_routes:
            for day, week, start, end, gap in r["service"]:
                if day == s.day_type and week in ("any", "weekend" if s.weekend else "weekday"):
                    mid = np.arange(HOURS) + .5
                    h[(mid >= start) & (mid < end)] = gap
        out[r["id"]] = h / weather_by_hour(s, "freq")
    return out


def occupancy(campus: Campus, s: Scenario) -> tuple[np.ndarray, float]:
    curves = CURVES[s.day_type]
    zero = np.zeros(HOURS)
    occ = np.array([b["capacity"] * curves.get(b["kind"], zero) * (WEEKEND.get(b["kind"], 1) if s.weekend else 1)
                    for b in campus.buildings])
    cap = np.array([b["capacity"] for b in campus.buildings], dtype=float)
    occ = np.minimum(occ, cap[:, None])
    going_out = np.array([b["kind"] in ("academic", "library", "gym", "office", "venue", "dining") for b in campus.buildings])
    home = np.array([b["kind"] in ("residence", "apartment") for b in campus.buildings])
    presence = weather_by_hour(s, "presence")
    staying_in = (occ * going_out[:, None] * (1 - presence)).sum(0)
    occ = np.where(going_out[:, None], occ * presence, occ)
    spare = np.maximum(cap[:, None] - occ, 0) * home[:, None]
    occ += spare * np.minimum(1, staying_in / np.maximum(spare.sum(0), 1))

    unplaced = 0.0
    if s.closed_buildings:
        ids = [b["id"] for b in campus.buildings]
        shut = np.array([i in s.closed_buildings for i in ids])
        minutes = campus.zone_trees[0][:, campus.zone_nodes]
        for i in np.flatnonzero(shut):
            moved = occ[i].copy()
            occ[i] = 0
            me = campus.buildings[i]
            for _ in range(4):       # refill in rounds, since the first choice may fill up
                room = np.maximum(cap[:, None] * .95 - occ, 0)
                fit = np.array([0 if shut[j] else affinity(me, b) for j, b in enumerate(campus.buildings)])
                pull = room * (fit * np.exp(-minutes[i] / 6))[:, None]
                want = pull / np.maximum(pull.sum(0), 1e-9) * moved
                placed = np.minimum(want, room)
                occ += placed
                moved = moved - placed.sum(0)
            unplaced = max(unplaced, float(moved.max()))
    return occ, unplaced


def affinity(closed: dict, other: dict) -> float:
    """How good a stand-in `other` is for a building that has closed."""
    if other["kind"] == closed["kind"]:
        return 1.0
    if closed["kind"] == "library":
        return .55 if other["study"] else .06 if other["kind"] == "academic" else 0
    return .1 if {closed["kind"], other["kind"]} <= {"academic", "venue", "office"} else 0


def ordinary_day(campus: Campus, s: Scenario) -> Day:
    """A full day without an event. Cached, because many scenarios share one."""
    return _day(_background(s).model_dump_json())


def _background(s: Scenario) -> Scenario:
    base = s.model_copy(update={"event": None, "measures": [], "copeley": "open", "title": ""})
    # Ordinary traffic uses hourly weather, even when game inputs use minutes.
    w = base.weather
    start = (w.start // 60) * 60
    end = ((w.end + 59) // 60) * 60
    if w.kind == "clear":
        start, end = 0, 1560
    base.weather = w.model_copy(update={"start": start, "end": end})
    return base


def save_day(directory: Path, scenario: Scenario):
    """Freeze the background only. Event demand and interventions remain live."""
    base = _background(scenario)
    day = ordinary_day(get_campus(), base)
    target = directory / f"day-{base.key()}.npz"
    routes = list(day.bus_load)
    np.savez_compressed(target, occupancy=day.occupancy, walk_flow=day.walk_flow, unplaced=day.unplaced,
                        routes=routes, seats=[day.bus_seats[r] for r in routes],
                        riders=[day.bus_riders[r] for r in routes],
                        **{f"load_{i}": day.bus_load[r] for i, r in enumerate(routes)})


def read_day(path: Path) -> Day:
    with np.load(path, allow_pickle=False) as d:
        routes = d["routes"].tolist()
        return Day(d["occupancy"], d["walk_flow"],
                   {r: d[f"load_{i}"] for i, r in enumerate(routes)},
                   dict(zip(routes, d["seats"])), dict(zip(routes, d["riders"])), float(d["unplaced"]))


@lru_cache(maxsize=20)
def _day(body: str) -> Day:
    s, campus = Scenario.model_validate_json(body), get_campus()
    if directory := os.environ.get("GROUNDS_FORECASTS"):
        path = Path(directory) / f"day-{s.key()}.npz"
        if path.is_file():
            return read_day(path)
    occ, unplaced = occupancy(campus, s)
    churn = np.array([CHURN[b["kind"]] for b in campus.buildings])[:, None]
    leaving = occ * churn
    arriving = np.roll(occ, -1, axis=1) * churn
    arriving[:, -1] = occ[:, -1] * churn[:, 0]

    dist, _ = campus.zone_trees
    minutes = dist[:, campus.zone_nodes]
    pull = np.exp(-minutes / 9.0)
    np.fill_diagonal(pull, 0)
    reach = np.maximum(pull @ arriving, 1e-9)

    choice = bus_choice(campus, s, minutes)
    n = len(campus.buildings)
    walkers = np.zeros((n, n, HOURS), dtype=np.float32)
    load = {r["id"]: np.zeros((len(r["stops"]), HOURS)) for r in campus.routes}
    riders = {r["id"]: np.zeros(HOURS) for r in campus.routes}
    for h in range(HOURS):
        trips = (leaving[:, h] / reach[:, h])[:, None] * pull * arriving[:, h][None, :]
        walk_share, shares = choice(h)
        walkers[:, :, h] = trips * walk_share
        for rid, (share, board, alight) in shares.items():
            add_riders(load[rid], riders[rid], trips * share, board, alight, h)

    flow = load_walkers(campus, walkers)
    gaps = headways(campus, s)
    return Day(occ, flow, {r: v.cumsum(0).max(0) for r, v in load.items()},
               {r: 60 / g * BUS_SEATS for r, g in gaps.items()}, riders, unplaced)


def add_riders(load, riders, people, board, alight, h) -> None:
    i, j = np.nonzero(people > 1e-3)
    p, b, a = people[i, j], board[i, j], alight[i, j]
    # +1 where people get on and -1 where they get off, so a running sum gives people on board.
    np.add.at(load, (b, h), p)
    np.add.at(load, (a, h), -p)
    load[0, h] += p[a < b].sum()                    # still on board as the loop starts over
    riders[h] += p.sum()


def bus_choice(campus: Campus, s: Scenario, walk_minutes: np.ndarray, to_stop=None, from_stop=None):
    """Returns f(hour) -> walking share and, per route, (share, boarding stop, alighting stop)."""
    stop_index = {x["id"]: i for i, x in enumerate(campus.stops)}
    to_stop = campus.stop_minutes if to_stop is None else to_stop
    from_stop = campus.stop_minutes if from_stop is None else from_stop
    gaps, options = headways(campus, s), {}
    for r in campus.routes:
        k = [stop_index[x] for x in r["stops"]]
        ride = campus.ride_minutes[r["id"]]
        a, b = to_stop[k], from_stop[k]                         # stops x origins, stops x destinations
        tail = ride[:, :, None] + b[None, :, :]                 # board x alight x destination
        alight = tail.argmin(1)
        door = a[:, :, None] + tail.min(1)[:, None, :]          # board x origin x destination
        board = door.argmin(0)
        out = alight[board, np.arange(board.shape[1])[None, :]]
        options[r["id"]] = (door.min(0), board, out)
    walk_factor, bus_factor = weather_by_hour(s, "walk"), weather_by_hour(s, "bus")
    wet = weather_by_hour(s, "width") < 1

    def at(h: int):
        dislike = 1.25 if wet[h] else 1.0                       # people put up with less walking in the wet
        w = np.exp(-walk_minutes / walk_factor[h] * dislike / 5)
        total, picks = w.copy(), {}
        for rid, (door, board, out) in options.items():
            gap = gaps[rid][h]
            if np.isinf(gap):
                continue
            hassle = BUS_HASSLE["health" if rid == "purple" else "academic"]
            e = np.exp(-(door / bus_factor[h] + min(gap / 2, 8) + hassle) / 5) * (board != out)
            picks[rid] = (e, board, out)
            total = total + e
        total = np.maximum(total, 1e-30)
        return w / total, {rid: (e / total, b, o) for rid, (e, b, o) in picks.items()}
    return at


@lru_cache(maxsize=1)
def _walking_trees(campus: Campus):
    """Compact the fixed routes once. Only the trip counts vary across days."""
    _, pred = campus.zone_trees
    active = np.unique(campus.zone_nodes)
    offsets, starts, children, parents, depths, edges = [0], [], [], [], [], []
    for o, root in enumerate(campus.zone_nodes):
        depth = np.full(campus.walk.n, -1, dtype=np.int32)
        depth[root] = 0
        chain = []
        for node in active:
            stack = []
            while depth[node] < 0 and pred[o, node] >= 0:
                stack.append(node)
                node = pred[o, node]
            for up in reversed(stack):
                depth[up] = depth[pred[o, up]] + 1
                chain.append(up)
        chain = np.asarray(chain, dtype=np.int32)
        up = pred[o, chain]
        # A compact index for each (origin, node) on a route to a building.
        local = np.full(campus.walk.n, offsets[-1], dtype=np.int32)
        local[chain] = offsets[-1] + 1 + np.arange(len(chain))
        starts.append(local[campus.zone_nodes])
        children.append(local[chain])
        parents.append(local[up])
        depths.append(depth[chain])
        edges.append(campus.walk.edges_between(up, chain))
        offsets.append(offsets[-1] + 1 + len(chain))
    child, parent, depth = map(np.concatenate, (children, parents, depths))
    order = np.argsort(-depth, kind="stable")
    levels = np.split(order, np.flatnonzero(np.diff(depth[order])) + 1)
    return offsets[-1], np.concatenate(starts), child, np.concatenate(edges), [
        (child[level], parent[level]) for level in levels
    ]


def load_walkers(campus: Campus, walkers) -> np.ndarray:
    """Accumulate one tree depth at a time across all origins, deepest first."""
    size, starts, child, edges, levels = _walking_trees(campus)
    hours = walkers.shape[2]
    demand = np.zeros((size, hours), dtype=np.float32)
    np.add.at(demand, starts, walkers.reshape(-1, hours))
    for nodes, parents in levels:
        np.add.at(demand, parents, demand[nodes])
    flow = np.zeros((len(campus.edges), hours), dtype=np.float32)
    # Keep the original origin order for reproducible floating-point totals.
    for i in range(0, len(child), 8192):
        block = slice(i, i + 8192)
        np.add.at(flow, edges[block], demand[child[block]])
    return flow
