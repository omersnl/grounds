"""Run a scenario: who arrives, how they get there, what gets crowded, what would help.

For an event the pipeline is
  1. split attendees by how they travel (car, on foot, drop-off)
  2. park the cars: lots fill in order of convenience and turn cars away when full
  3. walk everyone to the venue, re-routing a few times as paths get crowded
  4. run park-and-ride shuttles as a discrete-event queue (SimPy)
  5. drive the cars in and out over the road network
  6. repeat the walk and the drive in reverse after the event
Results land on a 15 minute grid from 6 AM to 2 AM. Same scenario, same answer:
every random draw is seeded from the scenario itself.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import simpy

from .baseline import WEATHER, Day, ordinary_day
from .campus import MX, MY, Campus, get_campus, path_to_source
from .scenario import MEASURES, Scenario, clock

T0, T1, STEP = 360, 1560, 5                  # simulated day, minutes after midnight
BINS = (T1 - T0) // STEP
TIME = T0 + STEP * (np.arange(BINS) + .5)
OUT = 3                                      # 5 minute bins per output frame

CAPACITY_PER_M = 82.0                        # walkers per metre of width per minute before flow breaks down
LOS = [(23, "Free"), (33, "Comfortable"), (49, "Busy"), (66, "Crowded"), (82, "Very crowded"), (math.inf, "Over capacity")]
SEATS = 60
POLICE = 1.3                                 # officers waving traffic through junctions at big events
FLEET = {"JPJ and North Grounds shuttle": 14, "Fontaine shuttle": 5}      # UVA does not publish fleet size


@dataclass(frozen=True)
class Profile:
    """How a kind of event behaves. Every number is an assumption shown to the user."""
    on_foot: float          # live or stay close enough to walk
    dropped: float          # ride-hail and drop-off
    party: float            # people per car
    early: float            # average arrival before the start, minutes
    spread: float
    leave: float            # median exit delay after the end, minutes
    leave_early: float      # share gone before the end


PROFILES = {
    "stadium": Profile(.30, .06, 2.8, 65, 42, 16, .18),
    "arena": Profile(.32, .08, 2.6, 38, 20, 11, .10),
    "small": Profile(.86, .05, 2.2, 6, 9, 8, .06),
}


@dataclass
class Sources:
    """Places event-goers start walking from."""
    names: list[str] = field(default_factory=list)
    nodes: list[int] = field(default_factory=list)
    people: list[float] = field(default_factory=list)
    kind: list[str] = field(default_factory=list)
    lot: list[int] = field(default_factory=list)

    def add(self, name, node, people, kind, lot=-1):
        if people >= 1:
            for k, v in zip(("names", "nodes", "people", "kind", "lot"), (name, node, people, kind, lot)):
                getattr(self, k).append(v)


def at(minute: float) -> int:
    return int(np.clip((minute - T0) // STEP, 0, BINS - 1))


def shift(series: np.ndarray, steps: int) -> np.ndarray:
    """Move a time series later (or earlier if negative) without wrapping around."""
    out = np.zeros_like(series)
    if steps >= 0:
        out[steps:] = series[:BINS - steps] if steps else series
    else:
        out[:steps] = series[-steps:]
    return out


def arrivals(p: Profile, s: Scenario) -> np.ndarray:
    e = s.event
    early = p.early
    if s.weather.kind != "clear" and s.weather.start < e.start:
        early *= .75                                       # bad weather: less lingering outside
    z = (TIME - (e.start - early)) / p.spread
    w = np.exp(-z * z / 2) * (TIME < e.start + 45)
    return w / w.sum()


def departures(p: Profile, s: Scenario) -> np.ndarray:
    e = s.event
    end = e.start + e.duration
    after = np.maximum(TIME - end, 0)
    main = np.where(after > 0, np.exp(-(np.log(np.maximum(after, .1) / p.leave)) ** 2 / (2 * .55 ** 2)) / np.maximum(after, .1), 0)
    main /= max(main.sum(), 1e-9)
    if "stagger_exit" in s.measures:                       # a third stay for the program
        main = .67 * main + .33 * shift(main, 30 // STEP)
        main /= main.sum()
    wet = s.weather.kind != "clear" and s.weather.start < end
    early = p.leave_early * (1.8 if wet else 1)
    before = ((TIME > end - 50) & (TIME < end)).astype(float)
    return early * before / max(before.sum(), 1) + (1 - early) * main


def clusters(campus: Campus, kinds: tuple[str, ...], cell: float = 160.0) -> list[tuple[dict, float]]:
    """Group homes into neighbourhoods so we route a few dozen origins, not hundreds."""
    groups: dict[tuple, list[dict]] = {}
    for b in campus.buildings:
        if b["kind"] in kinds:
            groups.setdefault((int(b["lon"] * MX // cell), int(b["lat"] * MY // cell)), []).append(b)
    return [(max(g, key=lambda b: b["capacity"]), sum(b["capacity"] for b in g)) for g in groups.values()]


def park(campus: Campus, s: Scenario, cars: float, venue: dict, small: bool):
    """Fill lots by convenience until the cars or the spaces run out."""
    walk = campus.walk.tree(campus.gates(venue), nearest=True)[0]
    minutes = np.array([walk[campus.walk_node(l)] for l in campus.parking])
    spaces = np.array([l["spaces"] for l in campus.parking], dtype=float)
    status = [l["gameday"] for l in campus.parking]
    if small:
        # Ordinary evening: permit lots free up after hours, some spaces are already taken.
        open_now, price = spaces * .35, np.zeros(len(spaces))
    else:
        opened = "open_lots" in s.measures
        open_now = spaces * np.array([{"free": .95, "paid": .9, "pass": .95, "closed": .85 if opened else 0}[x] for x in status])
        price = np.array([{"paid": 9.0}.get(x, 0) for x in status])
        price -= np.array([6.0 if x == "pass" else 0 for x in status])        # pass holders go to their lot
    shuttle_ok = np.array([bool(shuttle_line(l)) and not small for l in campus.parking])
    effort = np.where(shuttle_ok, np.minimum(minutes, 22), minutes) + price
    used, left = np.zeros(len(spaces)), cars
    for _ in range(12):
        room = open_now - used
        pull = room * np.exp(-effort / 7)
        if left < 1 or pull.sum() < 1e-9:
            break
        put = np.minimum(pull / pull.sum() * left, room)
        used += put
        left -= put.sum()
    return used, open_now, minutes, max(left, 0.0)


def shuttle_line(lot: dict) -> str | None:
    """Game-day shuttles, from virginiasports.com/football-gameday-parking."""
    if lot["name"].startswith("Fontaine"):
        return "Fontaine shuttle"
    if lot["gameday"] == "free":
        return "JPJ and North Grounds shuttle"
    return None


def run_shuttles(demand: np.ndarray, buses: int, trip: float, seed: int, first_bus: float) -> tuple[dict, np.ndarray]:
    """A bus queue, one event at a time: people line up, buses load, drive, come back.

    People look at the line before joining. If the wait looks longer than they will
    put up with (somewhere between 15 and 45 minutes) they walk instead, and the
    second return value feeds them back into the walking model.
    """
    rng = np.random.default_rng(seed)
    env = simpy.Environment(initial_time=T0)
    queue: list[float] = []
    waits, line, walked = [], np.zeros(BINS), np.zeros(BINS)
    cycle = 2 * trip + 4
    per_minute = buses * SEATS / cycle

    def riders():
        for i, mean in enumerate(demand):
            n = rng.poisson(mean)
            for t in np.sort(rng.uniform(0, STEP, n)):
                yield env.timeout(max(0, T0 + i * STEP + t - env.now))
                look = len(queue) / per_minute + max(0, first_bus - env.now)
                if look > rng.uniform(15, 45):
                    walked[i] += 1
                else:
                    queue.append(env.now)
            yield env.timeout(max(0, T0 + (i + 1) * STEP - env.now))
            line[i] = len(queue)

    def bus(offset: float):
        yield env.timeout(max(0, first_bus - T0) + offset)
        while True:
            opened = env.now
            while not queue or (len(queue) < SEATS * .6 and env.now - opened < 5):
                yield env.timeout(1)
            aboard, queue[:] = queue[:SEATS], queue[SEATS:]
            waits.extend(env.now - t for t in aboard)
            yield env.timeout(1 + len(aboard) / 40 + trip)       # board through two doors, drive
            yield env.timeout(1 + trip * .85)                    # unload, return empty

    env.process(riders())
    for b in range(buses):
        env.process(bus(b * cycle / buses))
    env.run(until=T1)
    return {"riders": len(waits) + len(queue), "gave_up": int(walked.sum()),
            "wait_avg": round(float(np.mean(waits)), 1) if waits else 0.0,
            "wait_p90": round(float(np.percentile(waits, 90)), 1) if waits else 0.0,
            "longest_line": int(line.max()), "line": line[::OUT].astype(int).tolist()}, walked


def walk_crowd(campus: Campus, gates, src: Sources, series: np.ndarray, inbound: bool, speed: float,
               width: np.ndarray, background: np.ndarray, rounds: int = 5):
    """Assign walkers to paths, then let crowding push some of them elsewhere, and repeat."""
    flow = np.zeros((len(campus.edges), BINS))
    base = campus.walk_min / speed
    cap = width * CAPACITY_PER_M * STEP
    cost, paths = base, []
    for r in range(rounds):
        dist, pred = campus.walk.tree(gates, edge_cost=cost, nearest=True)[:2]
        new = np.zeros_like(flow)
        paths = []
        for o, node in enumerate(src.nodes):
            hop = np.array(path_to_source(pred, node))
            if len(hop) < 2:
                paths.append((np.array([], int), np.array([0.0]), hop))
                continue
            edges = campus.walk.edges_between(hop[1:], hop[:-1])
            clock_ = np.r_[0, np.cumsum(base[edges])]            # minutes from the origin
            paths.append((edges, clock_, hop))
            total = clock_[-1]
            if inbound:                                          # series is arrival at the gate
                lag = -np.round((total - clock_[:-1]) / STEP).astype(int)
            else:                                                # series is leaving the gate
                lag = np.round((total - clock_[1:]) / STEP).astype(int)
            for k in np.unique(lag):
                new[edges[lag == k]] += shift(series[o], int(k))
        flow += (new - flow) / (r + 1)
        # Judge each path by its busiest 20 minutes, which is what people react to.
        busy = np.sort(flow + background, axis=1)[:, -4:].mean(1)
        cost = base * (1 + 1.2 * np.minimum(busy / cap, 3) ** 3)
    return flow, paths


def queue_minutes(flow: np.ndarray, cap: np.ndarray) -> np.ndarray:
    """Longest wait where more people (or cars) turn up than fit through."""
    hot = np.flatnonzero((flow > cap[:, None]).any(1))
    out = np.zeros(len(flow))
    q = np.zeros(len(hot))
    for t in range(flow.shape[1]):
        q = np.maximum(0, q + flow[hot, t] - cap[hot])
        out[hot] = np.maximum(out[hot], q / cap[hot] * STEP)
    return out


def drive(campus: Campus, lots: np.ndarray, series: np.ndarray, inbound: bool, cap: np.ndarray, background, blocked, rounds=4):
    """Cars between gateways and lots, sharing the road with ordinary traffic."""
    flow = np.zeros((len(campus.edges), BINS))
    base = campus.drive_min.copy()
    base[blocked] = 200
    cost = base
    nodes = [campus.drive_node(campus.parking[l]) for l in lots]
    paths = {}
    # People tend to use the lot on their own side of town.
    pull = {g["id"]: g["share"] * np.exp(-np.minimum(campus.drive.tree(campus.drive_node(g))[0][nodes], 60) / 5) for g in campus.gateways}
    total = sum(pull.values())
    split = {k: v / total for k, v in pull.items()}
    for r in range(rounds):
        new = np.zeros_like(flow)
        for g in campus.gateways:
            root = campus.drive_node(g)
            dist, pred = campus.drive.tree(root, edge_cost=cost, reverse=not inbound)
            for i, node in enumerate(nodes):
                if not np.isfinite(dist[node]):
                    continue
                hop = np.array(path_to_source(pred, node))
                if len(hop) < 2:
                    continue
                u, v = (hop[1:], hop[:-1]) if inbound else (hop[:-1], hop[1:])
                edges = campus.drive.edges_between(u, v)
                paths[g["id"], int(lots[i])] = edges[::-1] if inbound else edges
                new[edges] += series[i] * split[g["id"]][i]
        flow += (new - flow) / (r + 1)
        busy = np.sort(flow + cap[:, None] * background, axis=1)[:, -6:].mean(1)
        cost = base * (1 + .8 * np.minimum(busy / cap, 3) ** 4)
    return flow, paths, split


def background_traffic(s: Scenario) -> np.ndarray:
    """Share of road capacity ordinary traffic already uses, through the day."""
    peak = {"academic": .55, "exam": .5, "recess": .4}[s.day_type] * (.75 if s.weekend else 1)
    return peak * np.interp(TIME / 60, [6, 8, 10, 13, 17, 19, 21, 23, 26], [.3, 1, .7, .8, 1, .75, .5, .3, .1])


def simulate(s: Scenario, detail: bool = True) -> dict:
    campus = get_campus()
    usual = ordinary_day(campus, Scenario(day_type=s.day_type, weekend=s.weekend))
    day = ordinary_day(campus, s)
    hours = np.minimum((TIME // 60).astype(int), 25)
    walk_day = day.walk_flow[:, hours] / (60 / STEP)
    result = {
        "id": s.key(), "scenario": s.model_dump(), "basis": "forecast",
        "grid": {"start": T0, "step": STEP * OUT, "frames": BINS // OUT},
        "occupancy": {"usual": np.rint(usual.occupancy).astype(int).tolist(), "scenario": None},
        "routes": route_report(campus, usual, day, s),
        "event": None, "agents": None, "lots": [], "shuttles": [], "roads": [], "hotspots": [],
    }
    occ = day.occupancy.copy()
    total, road_vc = walk_day, None
    kpis: list[dict] = []
    if s.event:
        ev = simulate_event(campus, s, day, walk_day, detail)
        total, road_vc = walk_day + ev.pop("walk_flow"), ev.pop("road_vc")
        occ[[b["id"] for b in campus.buildings].index(s.event.venue_id)] += ev.pop("inside")
        kpis = ev.pop("kpis")
        result |= ev
    else:
        kpis = day_kpis(campus, s, usual, day)
        width = campus.width * WEATHER[s.weather.kind]["width"]
        result["hotspots"] = hotspots(campus, walk_day, width)
    result["occupancy"]["scenario"] = np.rint(occ).astype(int).tolist()
    result["kpis"] = kpis
    result["shifts"] = biggest_shifts(campus, s, usual, day)
    result["notes"] = assumptions(s)
    if detail:
        result["walk"] = pack_flow(total / STEP, 1.5)
        if road_vc is not None:
            result["road_load"] = pack_flow(road_vc * 100, 60)
    return result


def simulate_event(campus: Campus, s: Scenario, day: Day, walk_day: np.ndarray, detail: bool) -> dict:
    e, venue = s.event, campus.building[s.event.venue_id]
    small = e.attendees < 2500
    p = PROFILES["small" if small else "stadium" if e.attendees > 18_000 else "arena"]
    wx = WEATHER[s.weather.kind]
    wet = s.weather.kind != "clear"
    arrive, leave = arrivals(p, s), departures(p, s)
    end = e.start + e.duration
    wet_in, wet_out = wet and s.weather.start < e.start, wet and s.weather.start < end + 60 and s.weather.end > end

    on_foot = p.on_foot * (.9 if wet_in else 1)
    dropped = p.dropped * (1.6 if wet_in else 1)
    drivers = e.attendees * (1 - on_foot - dropped)
    cars = drivers / p.party
    used, room, lot_walk, overflow = park(campus, s, cars, venue, small)

    src = Sources()
    riders_by_line: dict[str, list[tuple[int, float]]] = {}
    for i, lot in enumerate(campus.parking):
        people = used[i] * p.party
        line = None if small else shuttle_line(lot)
        ride = 0.0
        if line and lot_walk[i] > 10:
            ride = min(.85, .30 + .018 * (lot_walk[i] - 10) + (.18 if wet_in else 0))
            riders_by_line.setdefault(line, []).append((i, people * ride))
        src.add(lot["name"], campus.walk_node(lot), people * (1 - ride), "lot", i)
    homes = clusters(campus, ("residence", "apartment"))
    walk_to = campus.walk.tree(campus.gates(venue), nearest=True)[0]
    weight = np.array([n * math.exp(-walk_to[campus.walk_node(b)] / 25) for b, n in homes])
    for (b, _), w in zip(homes, weight / weight.sum()):
        src.add(b["name"], campus.walk_node(b), e.attendees * on_foot * .72 * w, "home")
    corner = {"lon": -78.5000, "lat": 38.0355}
    src.add("The Corner", campus.walk_node(corner), e.attendees * on_foot * .28, "corner")
    # Cars that did not fit end up on neighbourhood streets a longish walk away.
    street = [("West Main St", -78.4935, 38.0325), ("Fry's Spring", -78.5140, 38.0232), ("Rugby and Venable", -78.4975, 38.0412), ("Ivy Rd", -78.5170, 38.0437)]
    for name, lon, lat in street:
        src.add(f"Street parking, {name}", campus.walk_node({"lon": lon, "lat": lat}), overflow * p.party / 4, "street")
    ring = [i for i in campus._walk_nodes if 5 < walk_to[i] < 6]
    for i in ring[:: max(1, len(ring) // 4)][:4]:
        src.add("Drop-off", int(i), e.attendees * dropped / 4, "dropoff")
    people = np.array(src.people)

    width = campus.width * (wx["width"] if wet else 1)
    blocked = np.zeros(len(campus.edges), bool)
    if "open_streets" in s.measures:
        mids = np.array([campus.xy[[x["a"], x["b"]]].mean(0) for x in campus.edges])
        near = np.hypot(*(mids - [venue["lon"] * MX, venue["lat"] * MY]).T) < 520
        blocked = near & np.array([x["cls"] in ("secondary", "tertiary", "residential", "unclassified") for x in campus.edges])
        width = np.where(blocked, 9.0 * (wx["width"] if wet else 1), width)

    gates = campus.gates(venue)
    speed_in, speed_out = (wx["walk"] if wet_in else 1), (wx["walk"] if wet_out else 1)
    seed = int(s.key()[:8], 16)
    series_in, series_out = people[:, None] * arrive, people[:, None] * leave
    shuttles = []
    for line, lots in riders_by_line.items():
        n = sum(r for _, r in lots)
        lot = campus.parking[max(lots, key=lambda x: x[1])[0]]
        trip = float(campus.drive.tree(campus.drive_node(lot))[0][campus.drive_node(venue)]) * 1.6 / (wx["bus"] if wet_in else 1)
        buses = FLEET[line] * (2 if "extra_shuttles" in s.measures else 1)
        before, walked_in = run_shuttles(shift(arrive * n, -int(trip // STEP) - 2), buses, trip, seed, e.start - 180)
        after, walked_out = run_shuttles(leave * n, buses, trip * 1.25, seed + 1, end - 45)
        for i, r in lots:
            if i in src.lot:
                row = src.lot.index(i)
                series_in[row] += shift(walked_in, 2) * r / n
                series_out[row] += walked_out * r / n
        shuttles.append({"name": line, "buses": buses, "trip_minutes": round(trip, 1), "before": before, "after": after})

    flow_in, paths_in = walk_crowd(campus, gates, src, series_in, True, speed_in, width, walk_day)
    flow_out, paths_out = walk_crowd(campus, gates, src, series_out, False, speed_out, width, walk_day)
    walk_flow = flow_in + flow_out

    # Cars: reach the lot a few minutes before the walk starts; leave as fast as the exits allow.
    lots = np.flatnonzero(used >= 1)
    cap = np.maximum(campus.road_cap, 1) / (60 / STEP) * (wx["road"] if wet_in or wet_out else 1) * (1 if small else POLICE)
    ordinary = background_traffic(s)
    car_in = np.array([shift(arrive * used[i], -int((lot_walk[i] / speed_in + 6) // STEP)) for i in lots])
    want_out = np.array([shift(leave * used[i], int((lot_walk[i] / speed_out + 4) // STEP)) for i in lots])
    car_out = np.zeros_like(want_out)
    for row, i in enumerate(lots):
        exits, waiting = max(35.0, used[i] / 7), 0.0              # roughly 420 cars an hour per exit
        for t in range(BINS):
            waiting += want_out[row, t]
            car_out[row, t] = min(waiting, exits)
            waiting -= car_out[row, t]
    drive_in, car_paths, _ = drive(campus, lots, car_in, True, cap, ordinary, blocked)
    drive_out, out_paths, split = drive(campus, lots, car_out, False, cap, ordinary, blocked)
    drive_flow = drive_in + drive_out
    usual_cars = lambda f: np.where(f.max(1) > 0, 1, 0)[:, None] * cap[:, None] * ordinary
    vc = (drive_flow + usual_cars(drive_flow)) / cap[:, None]
    # Lot exits are metered above, so only real streets can add a queue on top.
    street_only = np.where([x["cls"] == "service" for x in campus.edges], 0, 1)
    jam_out = queue_minutes(drive_out + usual_cars(drive_out), cap) * street_only
    jam_in = queue_minutes(drive_in + usual_cars(drive_in), cap) * street_only

    spots = hotspots(campus, walk_day + walk_flow, width, flow_in, flow_out)
    # When is each lot's traffic gone? Its last car plus the worst queue on the way out.
    gone, weight = [], []
    for row, i in enumerate(lots):
        last = TIME[np.searchsorted(car_out[row].cumsum(), .95 * car_out[row].sum())]
        for g in campus.gateways:
            path = out_paths.get((g["id"], int(i)))
            if path is not None and len(path):
                gone.append(last + jam_out[path].max())
                weight.append(used[i] * split[g["id"]][row])
    clear = float(end)
    if gone:
        order = np.argsort(gone)
        clear = float(np.array(gone)[order][np.searchsorted(np.cumsum(np.array(weight)[order]), .95 * sum(weight))])
    crowded = np.maximum(walk_day + walk_flow, 0) / STEP / width[:, None]
    # Person-minutes spent on paths that are crowded or worse. One number to compare options with.
    squeezed = float((np.where(crowded > 49, walk_flow, 0) * campus.walk_min[:, None]).sum())
    waits = [x["after"]["wait_p90"] for x in shuttles] or [0]
    metrics = {"crowding": round(squeezed), "clear_minutes": round(max(0, clear - end)),
               "shuttle_wait": max(waits), "overflow_cars": round(overflow)}

    inside = np.clip(np.cumsum(arrive) - np.cumsum(leave), 0, 1) * e.attendees
    lots_out = []
    for row, i in enumerate(lots):
        fill = np.clip(np.cumsum(car_in[row]) - np.cumsum(car_out[row]), 0, None)
        full = np.flatnonzero(np.cumsum(car_in[row]) >= .97 * room[i])
        lots_out.append({"id": campus.parking[i]["id"], "cars": round(used[i]), "open": round(room[i]),
                         "full_at": clock(TIME[full[0]]) if used[i] > .97 * room[i] and len(full) else None,
                         "walk_minutes": round(lot_walk[i] / speed_in), "fill": np.rint(fill[::OUT]).astype(int).tolist()})
    lots_out.sort(key=lambda x: -x["cars"])
    worst = spots[0] if spots else None
    kpis = [
        {"label": "Tightest path", "value": worst["level"] if worst else "Free",
         "detail": f"{worst['name']}, {worst['time']}" if worst else "No crowding"},
        {"label": "Cars with no space", "value": f"{metrics['overflow_cars']:,}", "detail": f"of {round(cars):,} arriving"},
        {"label": "95% of cars gone by", "value": clock(clear), "detail": f"{metrics['clear_minutes']} min after the end"},
    ]
    kpis.append({"label": "Shuttle line, 1 in 10 wait", "value": f"{round(metrics['shuttle_wait'])}+ min", "detail": f"{sum(x['after']['gave_up'] for x in shuttles):,} give up and walk"} if shuttles else
                {"label": "Average walk in", "value": f"{round(float((people * [walk_to[n] for n in src.nodes]).sum() / people.sum()) / speed_in)} min", "detail": "door to door"})
    return {
        "event": {"venue": venue["name"], "end": end, "modes": {"Drive and park": round(drivers), "Walk from nearby": round(e.attendees * on_foot),
                  "Dropped off": round(e.attendees * dropped)}, "cars": round(cars)},
        "metrics": metrics, "kpis": kpis, "lots": lots_out, "shuttles": shuttles, "hotspots": spots,
        "roads": road_report(campus, vc, jam_in, jam_out, e.start, end), "walk_flow": walk_flow, "road_vc": vc,
        "inside": np.array([inside[min(BINS - 1, max(0, (h * 60 + 30 - T0) // STEP))] if h >= 6 else 0 for h in range(26)]),
        "agents": sample_agents(campus, src, paths_in, paths_out, arrive, leave, car_paths, lots, used, car_in, speed_in, seed) if detail else None,
    }


def hotspots(campus: Campus, flow, width, flow_in=None, flow_out=None, limit=8) -> list[dict]:
    """The worst places to walk, one entry per named place."""
    rate = flow / STEP / width[:, None]
    peak = rate.max(1)
    out, seen, spots = [], set(), []
    queue = queue_minutes(flow, width * CAPACITY_PER_M * STEP)
    for i in np.argsort(-peak)[:400]:
        e = campus.edges[i]
        mid = campus.xy[[e["a"], e["b"]]].mean(0)
        if e["name"] in seen or e["len"] < 6 or peak[i] < 23 or any(np.hypot(*(mid - m)) < 70 for m in spots):
            continue
        seen.add(e["name"])
        spots.append(mid)
        t = int(rate[i].argmax())
        out.append({"edge": int(i), "name": e["name"], "people_per_min": round(float(flow[i, t] / STEP)), "width_m": round(float(width[i]), 1),
                    "density": round(float(peak[i])), "level": next(n for lim, n in LOS if peak[i] <= lim), "time": clock(TIME[t]), "minute": int(TIME[t]),
                    "queue_minutes": round(float(queue[i])), "lon": round(mid[0] / MX, 5), "lat": round(mid[1] / MY, 5),
                    "phase": None if flow_in is None else "arriving" if flow_in[i, t] >= flow_out[i, t] else "leaving"})
        if len(out) == limit:
            break
    return out


def road_report(campus: Campus, vc, jam_in, jam_out, start, end) -> list[dict]:
    named: dict[str, list[int]] = {}
    for i, e in enumerate(campus.edges):
        if e["drive"] and e["name"] and e["cls"] in ("trunk", "primary", "secondary", "tertiary"):
            named.setdefault(e["name"], []).append(i)
    before, after = TIME < start + 30, TIME > end - 50
    rows = []
    for name, ids in named.items():
        if name.startswith(("Path", "Drive", "Sidewalk")):
            continue
        v = vc[ids]
        if v.max() < .75:
            continue
        rows.append({"name": name, "peak_in": round(float(v[:, before].max()), 2), "peak_out": round(float(v[:, after].max()), 2),
                     "delay_in": round(float(jam_in[ids].max())), "delay_out": round(float(jam_out[ids].max())),
                     "time": clock(TIME[int(v.max(0).argmax())])})
    return sorted(rows, key=lambda r: -max(r["peak_in"], r["peak_out"]))[:8]


def route_report(campus: Campus, usual: Day, day: Day, s: Scenario) -> list[dict]:
    out = []
    for r in campus.routes:
        rid = r["id"]
        before = np.divide(usual.bus_load[rid], usual.bus_seats[rid], out=np.zeros(26), where=usual.bus_seats[rid] > 0)
        now = np.divide(day.bus_load[rid], day.bus_seats[rid], out=np.zeros(26), where=day.bus_seats[rid] > 0)
        h = int(now.argmax())
        out.append({"id": rid, "name": r["name"], "running": bool(day.bus_seats[rid].any()), "suspended": rid in s.suspended_routes,
                    "riders": round(float(day.bus_riders[rid].sum())), "riders_usual": round(float(usual.bus_riders[rid].sum())),
                    "peak_load": round(float(now.max()), 2), "peak_usual": round(float(before.max()), 2), "peak_at": clock(h * 60)})
    return sorted(out, key=lambda r: -r["peak_load"])


def biggest_shifts(campus: Campus, s: Scenario, usual: Day, day: Day) -> list[dict]:
    """Where people end up instead, at the hour that changes most."""
    d = day.occupancy - usual.occupancy
    if np.abs(d).max() < 5:
        return []
    h = int(np.abs(d).sum(0).argmax())
    if s.closed_buildings:                                   # talk about the closed building's busiest hour
        ids = [b["id"] for b in campus.buildings]
        h = int(usual.occupancy[[ids.index(i) for i in s.closed_buildings if i in ids]].sum(0).argmax())
    rows = [{"id": b["id"], "name": b["name"], "usual": round(usual.occupancy[i, h]), "now": round(day.occupancy[i, h]),
             "capacity": b["capacity"], "hour": clock(h * 60), "kind": b["kind"]}
            for i, b in enumerate(campus.buildings) if b["kind"] != "apartment"]
    return sorted((r for r in rows if abs(r["now"] - r["usual"]) >= 5), key=lambda r: -abs(r["now"] - r["usual"]))[:8]


def day_kpis(campus, s, usual, day) -> list[dict]:
    h = int(day.occupancy[[b["kind"] not in ("apartment", "residence") for b in campus.buildings]].sum(0).argmax())
    out = [{"label": "Out on Grounds at the peak", "value": f"{round(day.occupancy[[b['kind'] not in ('apartment', 'residence') for b in campus.buildings], h].sum()):,}", "detail": clock(h * 60)}]
    a, b = sum(v.sum() for v in usual.bus_riders.values()), sum(v.sum() for v in day.bus_riders.values())
    out.append({"label": "Bus trips in the day", "value": f"{round(b):,}", "detail": f"usually {round(a):,}"})
    busiest = max(route_report(campus, usual, day, s), key=lambda r: r["peak_load"])
    out.append({"label": "Fullest bus line", "value": f"{round(busiest['peak_load'] * 100)}% full", "detail": f"{busiest['name']}, {busiest['peak_at']}"})
    if s.closed_buildings:
        out.append({"label": "People with nowhere to go", "value": f"{round(day.unplaced):,}", "detail": "at the worst hour"})
    return out


def pack_flow(flow: np.ndarray, floor: float) -> dict:
    """Keep only edges that matter, as whole numbers, on the output grid."""
    f = flow[:, :BINS // OUT * OUT].reshape(len(flow), -1, OUT).max(2)
    keep = np.flatnonzero(f.max(1) >= floor)
    return {"edges": keep.tolist(), "values": np.rint(f[keep]).astype(int).tolist()}


def sample_agents(campus, src, paths_in, paths_out, arrive, leave, car_paths, lots, used, car_in, speed, seed, walkers=2600, cars=900) -> dict:
    """A few thousand representative people and cars for the animation. Each stands for many."""
    rng = np.random.default_rng(seed)
    people = np.array(src.people)
    share = people / people.sum()
    routes, trips = [], []
    for flow_paths, series, inbound in ((paths_in, arrive, True), (paths_out, leave, False)):
        first = len(routes)
        for edges, minutes, hop in flow_paths:
            pts = [[int(round(x * 1e5)), int(round(y * 1e5))] for x, y in campus.nodes[hop]]
            t = minutes
            if not inbound:
                pts, t = pts[::-1], minutes[-1] - minutes[::-1]
            routes.append({"p": [v for xy in pts for v in xy], "t": np.round(t, 2).tolist()})
        who = rng.choice(len(people), walkers // 2, p=share)
        when = TIME[rng.choice(BINS, walkers // 2, p=series / series.sum())] + rng.uniform(-2.5, 2.5, walkers // 2)
        for o, t in zip(who, when):
            total = flow_paths[o][1][-1]
            if total:
                trips.append([first + int(o), round(float(t - total if inbound else t), 1), 0])
    keys = [k for k in car_paths if used[k[1]] >= 1 and len(car_paths[k])]
    if keys:
        row_of = {int(l): r for r, l in enumerate(lots)}
        w = np.array([used[k[1]] for k in keys])
        first = {}
        for i in rng.choice(len(keys), cars, p=w / w.sum()):
            k = keys[i]
            if i not in first:
                pts, t = [], [0.0]
                for e in car_paths[k]:
                    t.append(t[-1] + campus.drive_min[e] * 1.6)
                gate = next(g for g in campus.gateways if g["id"] == k[0])
                node = campus.drive_node(gate)
                pts.append(campus.nodes[node])
                for e in car_paths[k]:
                    ed = campus.edges[e]
                    node = ed["b"] if ed["a"] == node else ed["a"]
                    pts.append(campus.nodes[node])
                first[i] = len(routes)
                routes.append({"p": [int(round(v * 1e5)) for xy in pts for v in xy], "t": np.round(t, 2).tolist()})
            s_ = car_in[row_of[k[1]]]
            if s_.sum() > 0:
                t = TIME[rng.choice(BINS, p=s_ / s_.sum())] + rng.uniform(-2.5, 2.5)
                trips.append([first[i], round(float(t - routes[first[i]]["t"][-1]), 1), 1])
    return {"routes": routes, "trips": trips, "each_walker": round(people.sum() / (walkers / 2))}


def recommend(s: Scenario, result: dict) -> list[dict]:
    """Try each measure on its own and keep the ones the model says actually help."""
    if not s.event or s.event.attendees < 2500:
        return []
    now, out = result["metrics"], []
    for m in MEASURES:
        if m in s.measures:
            continue
        then = simulate(s.model_copy(update={"measures": sorted([*s.measures, m])}), detail=False)["metrics"]
        gains = []
        for key, label, unit, floor in (("crowding", "crowding on paths", "%", 5), ("clear_minutes", "time to clear the cars", " min", 4),
                                        ("shuttle_wait", "longest shuttle waits", " min", 4), ("overflow_cars", "cars with no space", "", 60)):
            change = then[key] - now[key]
            if unit == "%":
                change = round(100 * change / max(now[key], 1))
            if abs(change) >= floor:
                gains.append({"what": label, "change": round(change), "unit": unit, "better": change < 0})
        if any(g["better"] for g in gains):
            out.append({"measure": m, "title": MEASURES[m], "effects": gains})
    rank = lambda r: sum(g["change"] / max(now[k], 1) * (1 if g["unit"] != "%" else now[k] / 100)
                         for g in r["effects"] for k, l in (("crowding", "crowding on paths"), ("clear_minutes", "time to clear the cars"),
                                                            ("shuttle_wait", "longest shuttle waits"), ("overflow_cars", "cars with no space")) if l == g["what"])
    return sorted(out, key=rank)


def assumptions(s: Scenario) -> list[str]:
    out = ["Building occupancy is estimated from floor area and typical daily rhythms. UVA does not publish live counts."]
    out.append("Bus riders on an ordinary weekday are tuned to the 10,100 a day UVA counted in 2024.")
    if s.event:
        p = PROFILES["small" if s.event.attendees < 2500 else "stadium" if s.event.attendees > 18_000 else "arena"]
        out += [f"{round(p.on_foot * 100)}% of attendees start within walking distance, {round(p.dropped * 100)}% are dropped off, the rest drive at {p.party} people per car, before any weather effect.",
                "Most lot sizes are estimated from their mapped area. Only the Emmet/Ivy Garage count is published.",
                "Ordinary traffic uses up to 55% of road capacity at rush hour and about 15% late at night.",
                "Police traffic control at big events lifts road capacity by 30%.",
                "Shuttle fleet size (19 buses) is a guess. Shuttle routes and lots are published."]
    if s.weather.kind != "clear":
        w = WEATHER[s.weather.kind]
        out.append(f"{s.weather.kind.title()} cuts walking speed by {round((1 - w['walk']) * 100)}%, usable path width by {round((1 - w['width']) * 100)}% and road capacity by {round((1 - w['road']) * 100)}%.")
    out.append("Bus paths, stops and running times are from UVA's bus tracker in December 2026, when some lines were on detour. Service frequency is published, except on the Purple Line.")
    return out
