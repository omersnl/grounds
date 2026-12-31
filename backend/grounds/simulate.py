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
from functools import lru_cache
from dataclasses import dataclass, field

import numpy as np
import simpy

from .baseline import WEATHER, Day, ordinary_day
from .campus import MX, MY, Campus, get_campus, path_to_source
from .scenario import BIG, JPJ, MEASURES, NEEDS, Scenario, clock, the

T0, T1, STEP = 360, 1560, 5                  # simulated day, minutes after midnight
BINS = (T1 - T0) // STEP
TIME = T0 + STEP * (np.arange(BINS) + .5)
OUT = 3                                      # 5 minute bins per output frame

CAPACITY_PER_M = 82.0                        # walkers per metre of width per minute before flow breaks down
LOS = [(23, "Free"), (33, "Comfortable"), (49, "Busy"), (66, "Crowded"), (82, "Very crowded"), (math.inf, "Over capacity")]
SEATS = 60
NO_SPACE = 20                                # minutes lost hunting for a spot when every lot is full
AWAY = .45                                   # over a break, this share of the usual walk-up crowd is in town
POLICE = 1.3                                 # officers waving traffic through junctions at big events
FLEET = {"JPJ and North Grounds shuttle": 14, "Fontaine shuttle": 5, "The Park shuttle": 3}      # UVA does not publish fleet size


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
    w = np.exp(-z * z / 2)
    if "early_doors" in s.measures:                        # a third of the crowd takes the offer
        w = .67 * w + .33 * shift(w, -30 // STEP)
    w *= TIME < e.start + 45
    if at_jpj(s):
        w *= TIME > e.start - lots_open(s) + 5             # nobody is inside before the lots open
    return w / w.sum()


def at_jpj(s: Scenario) -> bool:
    return bool(s.event and s.event.venue_id == JPJ and s.event.attendees >= BIG)


def lots_open(s: Scenario) -> int:
    """Minutes before tipoff that JPJ's lots open."""
    return get_campus().jpj["lots_open"] + (30 if "early_doors" in s.measures else 0)


def copeley(s: Scenario) -> str:
    return "one_way" if s.copeley == "closed" and "copeley_one_way" in s.measures else s.copeley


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


def park(campus: Campus, s: Scenario, cars: float, arrive: np.ndarray, venue: dict, small: bool):
    """Cars arrive through the day and pick from the lots that still have room, so handy ones fill first.

    Returns cars per lot, spaces open, walking minutes, cars left over, and when each lot's cars arrive.
    """
    walk = campus.walk.tree(campus.gates(venue), nearest=True)[0]
    minutes = np.array([walk[campus.walk_node(l)] for l in campus.parking])
    spaces = np.array([l["spaces"] for l in campus.parking], dtype=float)
    rules = campus.jpj["lots"] if at_jpj(s) else None
    status = [rules.get(l["id"], "closed") if rules else l["gameday"] for l in campus.parking]
    if small:
        # Ordinary evening: permit lots free up after hours, some spaces are already taken.
        open_now, price = spaces * .35, np.zeros(len(spaces))
    else:
        opened = "open_lots" in s.measures
        # A paid garage still holds commuters on a weekday evening, when a football Saturday finds it empty.
        paid = .7 if rules and not s.weekend and s.day_type == "academic" else .9
        spare = np.array([not rules or l["id"] in campus.jpj["overflow"] for l in campus.parking])
        shut = spare * (.85 if opened else 0)
        open_now = spaces * np.array([{"free": .95, "paid": paid, "pass": .95, "unknown": 0}.get(x, np.nan) for x in status])
        open_now = np.where(np.isnan(open_now), spaces * shut, open_now)
        price = np.array([{"paid": 9.0}.get(x, 0) for x in status])
    shuttle_ok = np.array([bool(shuttle_line(campus, s, l)) and not small for l in campus.parking])
    effort = np.where(shuttle_ok, np.minimum(minutes, 22), minutes) + price
    reserved = np.array([x == "pass" for x in status]) if not small else np.zeros(len(status), bool)
    share = pass_share(s) if reserved.any() else 0.
    used, left, when = allocate_cars(cars * arrive, open_now, np.exp(-effort / 7), reserved, share)
    return used, open_now, minutes, float(left), when / np.maximum(used, 1e-9)[:, None]


def pass_share(s: Scenario) -> float:
    """Illustrative share of arriving cars with passes, pending permit counts."""
    return .40 if at_jpj(s) else .20


def allocate_cars(arriving, spaces, appeal, reserved, share):
    """Permit demand gets first access to reserved lots. Excess joins public demand."""
    used = np.zeros_like(spaces, dtype=float)
    when = np.zeros((len(spaces), len(arriving)))
    left = 0.

    def place(count, eligible, t):
        for _ in range(len(spaces) + 1):
            room = np.maximum(0, spaces - used)
            pull = room * appeal * eligible
            total = pull.sum()
            if count <= 1e-9 or total <= 0:
                break
            put = np.minimum(count * (pull / total), room)
            used[:] += put
            when[:, t] += put
            count -= put.sum()
        return max(0., count)

    for t in np.flatnonzero(arriving):
        spill = place(arriving[t] * share, reserved, t)
        left += place(arriving[t] * (1 - share) + spill, ~reserved, t)
    return used, left, when


def shuttle_line(campus: Campus, s: Scenario, lot: dict) -> str | None:
    """Game-day shuttles, from the football and basketball pages on virginiasports.com."""
    if at_jpj(s):
        return campus.jpj["shuttle"]["name"] if lot["id"] in campus.jpj["shuttle"]["lots"] else None
    if lot["name"].startswith("Fontaine"):
        return "Fontaine shuttle"
    if lot["gameday"] == "free":
        return "JPJ and North Grounds shuttle"
    return None


def run_shuttles(demand: np.ndarray, buses: int, trip: float, seed: int, first_bus: float) -> tuple[dict, np.ndarray]:
    """Small lines are luckier or unluckier from run to run, so average several evenings of them."""
    return _shuttle_runs(demand.astype(np.float64, copy=False).tobytes(), buses, trip, seed, first_bus)


@lru_cache(maxsize=64)
def _shuttle_runs(series, buses, trip, seed, first_bus):
    # For example, staggering exits leaves the inbound shuttle queue unchanged.
    demand = np.frombuffer(series, dtype=np.float64)
    runs = [shuttle_evening(demand, buses, trip, seed + 17 * k, first_bus) for k in range(8 if demand.sum() < 1500 else 1)]
    out = {k: np.mean([r[0][k] for r in runs], axis=0) for k in runs[0][0]}
    out = {k: v.round().astype(int).tolist() if k == "line" else round(float(v), 1) if k.startswith("wait") else round(float(v)) for k, v in out.items()}
    return out, np.mean([r[1] for r in runs], axis=0)


def shuttle_evening(demand: np.ndarray, buses: int, trip: float, seed: int, first_bus: float) -> tuple[dict, np.ndarray]:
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
    waits.extend(T1 - t for t in queue)
    return {"riders": len(waits), "gave_up": int(walked.sum()),
            "wait_avg": round(float(np.mean(waits)), 1) if waits else 0.0,
            "wait_p90": round(float(np.percentile(waits, 90)), 1) if waits else 0.0,
            "longest_line": int(line.max()), "line": line[::OUT].astype(int).tolist()}, walked


def walk_crowd(campus: Campus, gates, src: Sources, series: np.ndarray, inbound: bool, speed: float,
               width: np.ndarray, background: np.ndarray, rounds: int = 5):
    """Assign walkers to paths, then let crowding push some of them elsewhere, and repeat."""
    flow = np.zeros((len(campus.edges), BINS))
    # Keep edges from earlier rounds too, so rerouted traffic decays correctly.
    touched = np.zeros(len(flow), dtype=bool)
    base = campus.walk_min / speed
    cap = width * CAPACITY_PER_M * STEP
    # The ordinary-day flow is constant for twelve bins per hour.
    cost, paths, quiet = base, [], background[:, ::60 // STEP].max(1)
    new = np.zeros(flow.shape)
    for r in range(rounds):
        dist, pred = campus.walk.tree(gates, edge_cost=cost, nearest=True)[:2]
        paths = []
        for o, node in enumerate(src.nodes):
            hop = np.array(path_to_source(pred, node))
            if len(hop) < 2:
                paths.append((np.array([], int), np.array([0.0]), hop))
                continue
            edges = campus.walk.edges_between(hop[1:], hop[:-1])
            touched[edges] = True
            clock_ = np.r_[0, np.cumsum(base[edges])]            # minutes from the origin
            paths.append((edges, clock_, hop))
            total = clock_[-1]
            if inbound:                                          # series is arrival at the gate
                lag = -np.round((total - clock_[:-1]) / STEP).astype(int)
            else:                                                # series is leaving the gate
                lag = np.round((total - clock_[1:]) / STEP).astype(int)
            # All edges in one lag group share an offset. Slice instead of
            # allocating a shifted time series for each group.
            cuts = np.flatnonzero(np.diff(lag)) + 1
            for left, right in zip([0, *cuts], [*cuts, len(edges)]):
                k = int(lag[left])
                lo, hi = max(k, 0), min(BINS + k, BINS)
                if lo < hi:
                    new[edges[left:right], lo:hi] += series[o, lo-k:hi-k]
        used = np.flatnonzero(touched)
        previous = flow[used]
        blended = previous + (new[used] - previous) / (r + 1)
        flow[used] = blended
        new[used] = 0
        # Judge each path by its busiest 20 minutes, which is what people react to.
        busy = quiet.copy()
        busy[used] = busiest(blended + background[used], 4)
        cost = base * (1 + 1.2 * np.minimum(busy / cap, 3) ** 3)
    return flow, paths


def busiest(flow: np.ndarray, bins: int) -> np.ndarray:
    return np.partition(flow, -bins, axis=1)[:, -bins:].mean(1)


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
    # Keep edges from earlier rounds too, so rerouted traffic decays correctly.
    touched = np.zeros(len(flow), dtype=bool)
    base = campus.drive_min.copy()
    base[blocked] = 200
    cost = base
    nodes = [campus.drive_node(campus.parking[l]) for l in lots]
    paths = {}
    # People tend to use the lot on their own side of town.
    pull = {g["id"]: g["share"] * np.exp(-np.minimum(campus.drive.tree(campus.drive_node(g))[0][nodes], 60) / 5) for g in campus.gateways}
    total = sum(pull.values())
    split = {k: v / total for k, v in pull.items()}
    ordinary = busiest(background[None, :], 6)[0] * cap
    new = np.zeros(flow.shape)
    for r in range(rounds):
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
                touched[edges] = True
                new[edges] += series[i] * split[g["id"]][i]
        used = np.flatnonzero(touched)
        previous = flow[used]
        blended = previous + (new[used] - previous) / (r + 1)
        flow[used] = blended
        new[used] = 0
        busy = ordinary.copy()
        busy[used] = busiest(blended + cap[used, None] * background, 6)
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
        "timeline": [], "tips": [], "lost": None, "metrics": None,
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
        if s.event.attendees >= BIG:
            result["tips"] = fan_tips(campus, s, result)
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
    small, jpj = e.attendees < BIG, at_jpj(s)
    p = PROFILES["small" if small else "stadium" if e.attendees > 18_000 else "arena"]
    wx = WEATHER[s.weather.kind]
    wet = s.weather.kind != "clear"
    arrive, leave = arrivals(p, s), departures(p, s)
    end = e.start + e.duration
    wet_in, wet_out = wet and s.weather.start < e.start, wet and s.weather.start < end + 60 and s.weather.end > end

    on_foot = p.on_foot * (.9 if wet_in else 1) * (AWAY if s.day_type == "recess" else 1)
    dropped = p.dropped * (1.6 if wet_in else 1)
    drivers = e.attendees * (1 - on_foot - dropped)
    cars = drivers / p.party
    used, room, lot_walk, overflow, when = park(campus, s, cars, arrive, venue, small)

    src = Sources()
    riders_by_line: dict[str, list[tuple[int, float]]] = {}
    for i, lot in enumerate(campus.parking):
        people = used[i] * p.party
        line = None if small else shuttle_line(campus, s, lot)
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
        mids = campus.midpoints
        near = np.hypot(*(mids - [venue["lon"] * MX, venue["lat"] * MY]).T) < 520
        blocked = near & np.array([x["cls"] in ("secondary", "tertiary", "residential", "unclassified") for x in campus.edges])
        if jpj:                                              # Massie Road past the doors, not Emmet Street or the garage exits
            blocked &= np.array([x["name"] == "Massie Road" for x in campus.edges])
        width = np.where(blocked, 9.0 * (wx["width"] if wet else 1), width)

    gates = campus.gates(venue)
    speed_in, speed_out = (wx["walk"] if wet_in else 1), (wx["walk"] if wet_out else 1)
    # Same dice for every measure, so a difference between two plans is the plan and not luck.
    seed = int(s.model_copy(update={"measures": []}).key()[:8], 16)
    series_in, series_out = people[:, None] * arrive, people[:, None] * leave
    for row, i in enumerate(src.lot):
        if i >= 0:
            series_in[row] = people[row] * when[i]
    shuttles = []
    for line, lots in riders_by_line.items():
        n = sum(r for _, r in lots)
        lot = campus.parking[max(lots, key=lambda x: x[1])[0]]
        trip = float(campus.drive.tree(campus.drive_node(lot))[0][campus.drive_node(venue)]) * 1.6 / (wx["bus"] if wet_in else 1)
        buses = FLEET[line] * (2 if "extra_shuttles" in s.measures else 1)
        first = campus.jpj["shuttle"]["starts"] + (30 if "early_doors" in s.measures else 0) if jpj else 180
        before, walked_in = run_shuttles(shift(sum(when[i] * r for i, r in lots), -int(trip // STEP) - 2), buses, trip, seed, e.start - first)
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
    spots = hotspots(campus, walk_day + walk_flow, width, flow_in, flow_out)
    del flow_in, flow_out

    # Cars: reach the lot a few minutes before the walk starts; leave as fast as the exits allow.
    lots = np.flatnonzero(used >= 1)
    cap = np.maximum(campus.road_cap, 1) / (60 / STEP) * (wx["road"] if wet_in or wet_out else 1) * (1 if small else POLICE)
    works = np.zeros(len(campus.edges), bool)
    works[campus.jpj["copeley_edges"]] = True
    road = copeley(s)
    if road == "closed":
        blocked = blocked | works
    elif road == "one_way":
        cap = np.where(works, cap * .6, cap)                   # one lane past the road works
    ordinary = background_traffic(s)
    car_in = np.array([shift(when[i] * used[i], -int((lot_walk[i] / speed_in + 6) // STEP)) for i in lots])
    want_out = np.array([shift(leave * used[i], int((lot_walk[i] / speed_out + 4) // STEP)) for i in lots])
    car_out, lot_queue = np.zeros_like(want_out), 0.0
    for row, i in enumerate(lots):
        exits, waiting = max(35.0, used[i] / 7), 0.0              # roughly 420 cars an hour per exit
        for t in range(BINS):
            waiting += want_out[row, t]
            car_out[row, t] = min(waiting, exits)
            waiting -= car_out[row, t]
            lot_queue += waiting * STEP
    drive_in, car_paths, _ = drive(campus, lots, car_in, True, cap, ordinary, blocked)
    drive_out, out_paths, split = drive(campus, lots, car_out, False, cap, ordinary, blocked)
    # Background cars only enter the model on roads used by event traffic.
    roads = np.flatnonzero((drive_in.max(1) > 0) | (drive_out.max(1) > 0))
    incoming, outgoing = drive_in[roads], drive_out[roads]
    vc = np.zeros(drive_in.shape)
    background = cap[roads, None] * ordinary
    vc[roads] = (incoming + outgoing + background) / cap[roads, None]
    street = np.array([campus.edges[i]["cls"] != "service" for i in roads])
    jam_in, jam_out = np.zeros(len(cap)), np.zeros(len(cap))
    jam_in[roads] = queue_minutes(incoming + background * (incoming.max(1) > 0)[:, None], cap[roads]) * street
    jam_out[roads] = queue_minutes(outgoing + background * (outgoing.max(1) > 0)[:, None], cap[roads]) * street
    del drive_in, drive_out
    # When is each lot's traffic gone? Its last car plus the worst queue on the way out.
    gone, weight, street_queue, wait_out = [], [], 0.0, np.zeros(len(lots))
    for row, i in enumerate(lots):
        last = TIME[np.searchsorted(car_out[row].cumsum(), .95 * car_out[row].sum())]
        for g in campus.gateways:
            path = out_paths.get((g["id"], int(i)))
            if path is not None and len(path):
                gone.append(last + jam_out[path].max())
                weight.append(used[i] * split[g["id"]][row])
                way_in = car_paths.get((g["id"], int(i)), [])
                # The average car waits about half as long as the unluckiest one.
                wait_out[row] += split[g["id"]][row] * jam_out[path].max() / 2
                street_queue += weight[-1] * (jam_out[path].max() + (jam_in[way_in].max() if len(way_in) else 0)) / 2
    clear = float(end)
    if gone:
        order = np.argsort(gone)
        clear = float(np.array(gone)[order][np.searchsorted(np.cumsum(np.array(weight)[order]), .95 * sum(weight))])
    # Only edges with event walkers contribute to the event's delay.
    active = np.flatnonzero(walk_flow.max(1) > 0)
    event_flow = walk_flow[active]
    crowded = np.maximum(walk_day[active] + event_flow, 0) / STEP / width[active, None]
    # Person-minutes spent on paths that are crowded or worse. One number to compare options with.
    squeezed = float((np.where(crowded > 49, event_flow, 0) * campus.walk_min[active, None]).sum())
    waits = [x["after"]["wait_p90"] for x in shuttles] or [0]
    # One yardstick for comparing plans: minutes the average person loses to crowds, queues and hunting for a space.
    slow = 1.2 * np.minimum(crowded / CAPACITY_PER_M, 3) ** 3 * campus.walk_min[active, None]
    lost = {"walking": float((event_flow * slow).sum()), "shuttles": sum(x[w]["riders"] * x[w]["wait_avg"] for x in shuttles for w in ("before", "after")),
            "leaving lots": lot_queue * p.party, "traffic": street_queue * p.party, "finding a space": overflow * p.party * NO_SPACE}
    lost = {k: round(float(v) / e.attendees, 1) for k, v in lost.items()}
    metrics = {"lost": round(sum(lost.values()), 1),
               "crowding": round(squeezed), "clear_minutes": round(max(0, clear - end)),
               "shuttle_wait": max(waits), "overflow_cars": round(overflow)}

    inside = np.clip(np.cumsum(arrive) - np.cumsum(leave), 0, 1) * e.attendees
    lots_out, rules = [], campus.jpj["lots"] if jpj else None
    for row, i in enumerate(lots):
        fill = np.clip(np.cumsum(car_in[row]) - np.cumsum(car_out[row]), 0, None)
        full = np.flatnonzero(np.cumsum(car_in[row]) >= .97 * room[i])
        lots_out.append({"id": campus.parking[i]["id"], "cars": round(used[i]), "open": round(room[i]),
                         "full_at": clock(TIME[full[0]]) if used[i] > .97 * room[i] and len(full) else None,
                         "full_minute": int(TIME[full[0]]) if len(full) else None,
                         "rule": rules.get(campus.parking[i]["id"], "closed") if rules else campus.parking[i]["gameday"],
                         "walk_minutes": round(lot_walk[i] / speed_in),
                         # From the final buzzer to clear of the traffic, for the average car here.
                         "out_minutes": round(float(car_out[row] @ TIME / max(car_out[row].sum(), 1e-9) - end + wait_out[row])),
                         "fill": np.rint(fill[::OUT]).astype(int).tolist()})
    lots_out.sort(key=lambda x: -x["cars"])
    worst = spots[0] if spots else None
    kpis = [
        {"label": "Lost per person", "value": f"{metrics['lost']:.0f} min", "detail": "to crowds, queues and parking"},
        {"label": "Tightest path", "value": worst["level"] if worst else "Free",
         "detail": f"{worst['name']}, {worst['time']}" if worst else "No crowding"},
        {"label": "Cars with no space", "value": f"{metrics['overflow_cars']:,}", "detail": f"of {round(cars):,} arriving"},
        {"label": "95% of cars gone by", "value": clock(clear), "detail": f"{metrics['clear_minutes']} min after the end"},
    ]
    kpis.append({"label": "Shuttle line, 1 in 10 wait", "value": f"{round(metrics['shuttle_wait'])}+ min", "detail": f"{sum(x['after']['gave_up'] for x in shuttles):,} give up and walk"} if shuttles else
                {"label": "Average walk in", "value": f"{round(float((people * [walk_to[n] for n in src.nodes]).sum() / people.sum()) / speed_in)} min", "detail": "door to door"})
    if not small:
        kpis = kpis[:4]
    if jpj and metrics["overflow_cars"] == 0:
        full = min((l for l in lots_out if l["rule"] == "pass" and l["full_at"]), key=lambda l: l["full_minute"], default=None)
        kpis[2] = {"label": "JPJ's own lots start to fill", "value": full["full_at"] if full else "They don't", "detail": f"{round(cars):,} cars arriving, and all find a space"}
    return {
        "lost": lost, "timeline": [] if small else timeline(campus, s, lots_out, spots, shuttles, end, clear, first_bus=e.start - campus.jpj["shuttle"]["starts"] if jpj else None),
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
                    "crowded": window(rate[i]), "queue_minutes": round(float(queue[i])), "lon": round(mid[0] / MX, 5), "lat": round(mid[1] / MY, 5),
                    "phase": None if flow_in is None else "arriving" if flow_in[i, t] >= flow_out[i, t] else "leaving"})
        if len(out) == limit:
            break
    return out


def window(rate: np.ndarray) -> list[str] | None:
    """When a path is crowded or worse, from first to last."""
    on = np.flatnonzero(rate > 49)
    return [clock(T0 + on[0] * STEP), clock(T0 + (on[-1] + 1) * STEP)] if len(on) else None


def timeline(campus: Campus, s: Scenario, lots, spots, shuttles, end, clear, first_bus) -> list[dict]:
    """The event as a running order, for whoever has to staff it."""
    e, out = s.event, []
    add = lambda minute, text: out.append({"minute": int(round(minute)), "time": clock(minute), "text": text})
    early = 30 if "early_doors" in s.measures else 0
    if at_jpj(s):
        add(e.start - lots_open(s), "Lots open")
        add(first_bus - early, f"{campus.jpj['shuttle']['name']} starts")
    for l in [l for l in lots if l["full_at"] and l["cars"] >= 100][:4]:
        add(l["full_minute"], f"{campus.lot[l['id']]['name']} fills up")
    for phase, words in (("arriving", "Arrivals peak on"), ("leaving", "Departures peak on")):
        worst = next((h for h in spots if h["phase"] == phase), None)
        if worst:
            add(worst["minute"], f"{words} {the(worst['name'])}, {worst['people_per_min']} people a minute")
    add(e.start, "Tipoff" if at_jpj(s) else "Start")
    add(end, "Final buzzer" if at_jpj(s) else "End")
    add(clear, "95% of cars are gone")
    return sorted(out, key=lambda x: x["minute"])


def fan_tips(campus: Campus, s: Scenario, r: dict) -> list[dict]:
    """What one person going to the event can do about all this."""
    out, hoops = [], at_jpj(s)
    name = lambda l: campus.lot[l["id"]]["name"]
    fills = lambda l: f"It fills around {l['full_at']}." if l["full_at"] else "It should not fill."
    lots = sorted((l for l in r["lots"] if l["cars"] and l["rule"] not in ("pass", "closed")), key=lambda l: l["walk_minutes"] + l["out_minutes"])
    if lots:
        a, free = lots[0], next((l for l in lots[1:] if l["rule"] == "free"), None)
        text = f"{name(a)}{', which is free,' if a['rule'] == 'free' else ''} is a {a['walk_minutes']} minute walk and needs no pass. {fills(a)}"
        if free and a["rule"] != "free":
            text += f" {name(free)} is free, and a {free['walk_minutes']} minute walk."
        out.append({"do": "Park", "text": text})
    full = min((l for l in lots if l["full_at"]), key=lambda l: l["full_minute"], default=None)
    way_in = next((x for x in r["roads"] if x["minute"] < s.event.start and x["peak_in"] >= 1), None)
    if way_in:
        out.append({"do": "Arrive", "text": f"Be parked well before {way_in['time']}, when traffic on {way_in['name']} is worst."})
    elif full:
        out.append({"do": "Arrive", "text": f"Aim for before {full['full_at']}, when {name(full)} fills."})
    crush, gone = next((h for h in r["hotspots"] if h["phase"] == "leaving" and h["crowded"]), None), r["event"]["end"] + r["metrics"]["clear_minutes"]
    cap = lambda x: x[0].upper() + x[1:]
    text = f"{cap(the(crush['name']))} is crowded until about {crush['crowded'][1]}, so waiting inside until then skips the worst of the crowd. " if crush else ""
    out.append({"do": "Leave", "text": f"{text}Most cars are gone by {clock(gone)}."})
    watch = []
    if hoops and s.copeley != "open":
        watch.append("Copeley Road is closed for road works, so come another way." if s.copeley == "closed" else "Copeley Road is down to one way for road works.")
    if s.weather.kind != "clear":
        watch.append(f"{'Heavy rain' if s.weather.kind == 'rain' else 'Snow'} slows both walking and driving, so allow extra time.")
    if watch:
        out.append({"do": "Watch for", "text": " ".join(watch)})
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
        worst, t = np.unravel_index(int(v.argmax()), v.shape)
        spot = campus.edges[ids[worst]]
        mid = campus.xy[[spot["a"], spot["b"]]].mean(0)
        rows.append({"name": name, "minute": int(TIME[t]), "lon": round(mid[0] / MX, 5), "lat": round(mid[1] / MY, 5), "peak_in": round(float(v[:, before].max()), 2), "peak_out": round(float(v[:, after].max()), 2),
                     "delay_in": round(float(jam_in[ids].max())), "delay_out": round(float(jam_out[ids].max())),
                     "time": clock(TIME[t])})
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
    keep = np.flatnonzero(flow.max(1) >= floor)
    f = flow[keep, :BINS // OUT * OUT].reshape(len(keep), BINS // OUT, OUT).max(2)
    return {"edges": keep.tolist(), "values": np.rint(f).astype(int).tolist()}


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


def measures_for(s: Scenario) -> list[str]:
    """What could be tried here that isn't already being done."""
    skip = set(s.measures)
    if not at_jpj(s):
        skip.add("early_doors")
    if not at_jpj(s) or s.copeley != "closed":
        skip.add("copeley_one_way")
    return [m for m in MEASURES if m not in skip]


def effects(now: dict, then: dict) -> list[dict]:
    out = []
    for key, label, unit, floor in (("lost", "time lost per person", " min", .5), ("crowding", "crowding on paths", "%", 5),
                                    ("clear_minutes", "time to clear the cars", " min", 4), ("shuttle_wait", "longest shuttle waits", " min", 4),
                                    ("overflow_cars", "cars with no space", "", 60)):
        change = then[key] - now[key]
        if unit == "%":
            change = 100 * change / max(now[key], 1)
        if abs(change) >= floor:
            out.append({"what": label, "change": round(change, 1) if key == "lost" else round(change), "unit": unit, "better": change < 0})
    return out


def recommend(s: Scenario, result: dict, progress=lambda done, note: None, *, trial=None) -> dict:
    for update in recommendation_steps(s, result, trial=trial):
        if "run" in update:
            progress(update["run"], update["note"])
        if "advice" in update:
            return update["advice"]


def recommendation_steps(s: Scenario, result: dict, *, trial=None):
    """Find a short list of measures that work together.

    First each measure runs alone. Then the best one is kept and the others are tried on
    top of it, and so on, until the next step would save under 5% of the time people lose.
    Trying every combination could take 64 runs; this takes about 10 and shows its reasons.
    """
    if not s.event or s.event.attendees < BIG:
        yield {"advice": {"options": [], "plan": None, "runs": 0}}
        return
    now, runs = result["metrics"], 0

    def attempt(measures: list[str]):
        nonlocal runs
        runs += 1
        yield {"run": runs, "note": " + ".join(MEASURES[m] for m in measures)}
        return (trial or simulate)(s.model_copy(update={"measures": sorted([*s.measures, *measures])}), detail=False)

    alone, options = {}, []
    for m in measures_for(s):
        r = yield from attempt([m])
        alone[m] = r
        option = {"measure": m, "title": MEASURES[m], "needs": NEEDS[m],
                  "effects": effects(now, r["metrics"]), "lost": r["metrics"]["lost"]}
        options.append(option)
        yield {"option": option}
    options.sort(key=lambda o: o["lost"])
    worth = max(.05 * now["lost"], .3)
    useful = [o["measure"] for o in options if o["lost"] < now["lost"] - .1]
    chosen, best, steps = [], result, []
    while useful and len(chosen) < 3:
        tries = {}
        for m in useful:
            tries[m] = (yield from attempt([*chosen, m])) if chosen else alone[m]
        pick = min(tries, key=lambda m: tries[m]["metrics"]["lost"])
        saved = best["metrics"]["lost"] - tries[pick]["metrics"]["lost"]
        if saved < worth:
            break
        chosen.append(pick)
        useful.remove(pick)
        best = tries[pick]
        steps.append({"measure": pick, "title": MEASURES[pick], "needs": NEEDS[pick], "saves": round(saved, 1)})
    plan = {"measures": sorted([*s.measures, *chosen]), "steps": steps, "before": now, "after": best["metrics"], "effects": effects(now, best["metrics"]),
            "kpis": best["kpis"]} if steps else None
    if plan and {"stagger_exit", "early_doors"} & set(chosen):
        plan["note"] = "Extra time fans choose to spend at the venue, before or after, is not counted as lost."
    yield {"advice": {"options": options, "plan": plan, "runs": runs}}


def assumptions(s: Scenario) -> list[str]:
    out = ["Building occupancy is estimated from floor area and typical daily rhythms. UVA does not publish live counts."]
    out.append("Bus riders on an ordinary weekday are tuned to the 10,100 a day UVA counted in 2024.")
    if s.event:
        p = PROFILES["small" if s.event.attendees < BIG else "stadium" if s.event.attendees > 18_000 else "arena"]
        foot = p.on_foot * (AWAY if s.day_type == "recess" else 1)
        out += [f"{round(foot * 100)}% of attendees start within walking distance, {round(p.dropped * 100)}% are dropped off, the rest drive at {p.party} people per car, before any weather effect.",
                "Most lot sizes are estimated from their mapped area. Only the Emmet/Ivy Garage count is published.",
                "Ordinary traffic uses up to 55% of road capacity at rush hour and about 15% late at night.",
                "Police traffic control at big events lifts road capacity by 30%.",
                f"Time lost per person adds up slow walking, shuttle and traffic queues, and {NO_SPACE} minutes for each car with nowhere to park.",
                f"Shuttle fleet size ({3 if at_jpj(s) else 19} buses) is a guess. Shuttle lots are published."]
        if s.event.attendees >= BIG:
            out.append(f"Assume {pass_share(s):.0%} of cars have passes. Only those cars can use reserved lots. Excess joins public demand.")
        if at_jpj(s):
            out += ["Lot rules for basketball are published. Permit lots not on that list are treated as closed.",
                    "30% of a paid garage's spaces are still taken by commuters on a class-day evening."]
    if s.weather.kind != "clear":
        w = WEATHER[s.weather.kind]
        out.append(f"{s.weather.kind.title()} cuts walking speed by {round((1 - w['walk']) * 100)}%, usable path width by {round((1 - w['width']) * 100)}% and road capacity by {round((1 - w['road']) * 100)}%.")
    out.append("Bus paths, stops and running times are from UVA's bus tracker in December 2026, when some lines were on detour. Service frequency is published, except on the Purple Line.")
    return out
