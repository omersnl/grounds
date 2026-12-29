"""Questions about places: where to study, where to hold an event, what connects to what."""
from __future__ import annotations

import math
from functools import lru_cache

import numpy as np

from .baseline import ordinary_day
from .campus import MX, MY, get_campus
from .scenario import Scenario, clock


def crow_minutes(a: dict, b: dict) -> float:
    return math.hypot((a["lon"] - b["lon"]) * MX, (a["lat"] - b["lat"]) * MY) * 1.3 / 80


def busy_at(s: Scenario, minute: int) -> np.ndarray:
    occ = ordinary_day(get_campus(), s).occupancy
    return occ[:, min(25, max(0, minute // 60))]


def study_spots(here: dict, minute: int, s: Scenario, quiet: bool = True, max_walk: float = 10, food_walk: float | None = None) -> list[dict]:
    """Rank study places. Score mixes quiet, free seats and distance, and says why."""
    campus = get_campus()
    occ = busy_at(s, minute)
    walk = campus.walk.tree(campus.walk_node(here))[0]
    out = []
    for i, b in enumerate(campus.buildings):
        if not b["study"] or b["id"] in s.closed_buildings:
            continue
        minutes = float(walk[campus.walk_node(b)])
        if minutes > max_walk:
            continue
        food = min(((crow_minutes(b, f), f["name"]) for f in campus.food), default=(99, ""))
        if food_walk is not None and food[0] > food_walk:
            continue
        full = min(1.0, occ[i] / b["capacity"])
        score = (.5 * b["study"]["quiet"] if quiet else .15) + .3 * (1 - full) + .2 * (1 - minutes / max(max_walk, 1))
        out.append({"id": b["id"], "name": b["name"], "lon": b["lon"], "lat": b["lat"], "walk_minutes": round(minutes),
                    "estimated_full": round(full * 100), "quiet": b["study"]["quiet"], "note": b["study"]["note"],
                    "food": food[1], "food_minutes": max(1, round(food[0])), "score": round(score, 3)})
    return sorted(out, key=lambda x: -x["score"])[:5]


def rank_venues(attendees: int, minute: int, s: Scenario, avoid: list[dict] | None = None) -> list[dict]:
    """Rank rooms for an event by fit, how easily people can reach them, and what else is on."""
    campus = get_campus()
    homes = [i for i, b in enumerate(campus.buildings) if b["kind"] in ("residence", "apartment")]
    weight = np.array([campus.buildings[i]["capacity"] for i in homes], dtype=float)
    minutes = campus.zone_trees[0][:, campus.zone_nodes]
    h = min(25, minute // 60)
    from .baseline import headways
    gaps = headways(campus, s)
    out = []
    for i, b in enumerate(campus.buildings):
        room = b["bookable"]
        if not room or room["capacity"] < attendees or b["id"] in s.closed_buildings:
            continue
        walk = float(np.average(np.minimum(minutes[homes, i], 45), weights=weight))
        lines = [r["name"] for r in campus.routes if np.isfinite(gaps[r["id"]][h])
                 and min(crow_minutes(b, campus.stop[x]) for x in r["stops"]) < 5]
        spaces = sum(l["spaces"] for l in campus.parking if crow_minutes(b, l) < 7)
        fill = attendees / room["capacity"]
        clash = [e["name"] for e in avoid or [] if crow_minutes(b, e) < 8]
        score = .35 * math.exp(-((fill - .75) / .4) ** 2) + .3 * math.exp(-walk / 18) * 1.6 + .2 * min(1, len(lines) / 3) + .15 * min(1, spaces / 400) - .25 * bool(clash)
        out.append({"id": b["id"], "name": b["name"], "lon": b["lon"], "lat": b["lat"], "capacity": room["capacity"], "note": room["note"],
                    "average_walk": round(walk), "bus_lines": lines, "parking_nearby": spaces, "clashes": clash, "score": round(score, 3)})
    return sorted(out, key=lambda x: -x["score"])[:5]


@lru_cache(maxsize=1)
def knowledge_graph() -> nx.MultiDiGraph:
    """Buildings, stops, lines, lots and food as typed nodes with typed links.

    This is the part that maps onto an ontology later: node `type` becomes an object
    type and edge `rel` becomes a link type.
    """
    import networkx as nx          # only this needs it, and the browser demo leaves it out

    campus, g = get_campus(), nx.MultiDiGraph()
    main = [b for b in campus.buildings if b["kind"] != "apartment"]
    for b in main:
        g.add_node(b["id"], type="Building", name=b["name"], kind=b["kind"], lon=b["lon"], lat=b["lat"])
    for x in campus.stops:
        g.add_node("stop:" + x["id"], type="Stop", name=x["name"], lon=x["lon"], lat=x["lat"])
    for r in campus.routes:
        g.add_node("route:" + r["id"], type="Route", name=r["name"])
        for x in dict.fromkeys(r["stops"]):
            g.add_edge("stop:" + x, "route:" + r["id"], rel="served by")
    for l in campus.parking:
        g.add_node("lot:" + l["id"], type="Parking", name=l["name"], lon=l["lon"], lat=l["lat"], spaces=l["spaces"])
    for k, f in enumerate(campus.food):
        g.add_node(f"food:{k}", type="Food", name=f["name"], lon=f["lon"], lat=f["lat"])
    for b in main:
        def link(items, prefix, rel, within, limit):
            near = sorted((crow_minutes(b, x), key) for key, x in items)
            for m, key in near[:limit]:
                if m <= within:
                    g.add_edge(b["id"], prefix + str(key), rel=rel, minutes=max(1, round(m)))
        link([(x["id"], x) for x in campus.stops], "stop:", "nearest stop", 6, 3)
        link([(x["id"], x) for x in campus.parking], "lot:", "parking nearby", 6, 3)
        link(list(enumerate(campus.food)), "food:", "food nearby", 5, 4)
        link([(x["id"], x) for x in main if x is not b], "", "next to", 3, 3)
    return g


def neighbourhood(node: str) -> dict | None:
    g = knowledge_graph()
    if node not in g:
        return None
    links = [{"id": v, "rel": d["rel"], "minutes": d.get("minutes"), **{k: g.nodes[v].get(k) for k in ("type", "name", "lon", "lat")}}
             for _, v, d in g.out_edges(node, data=True)]
    if not node.startswith("route:"):
        links += [{"id": u, "rel": d["rel"], "minutes": d.get("minutes"), **{k: g.nodes[u].get(k) for k in ("type", "name", "lon", "lat")}}
                  for u, _, d in g.in_edges(node, data=True) if d["rel"] != "next to"][:8]
    else:
        links = [{"id": u, "rel": "stops at", "minutes": None, **{k: g.nodes[u].get(k) for k in ("type", "name", "lon", "lat")}}
                 for u, _, _ in g.in_edges(node, data=True)]
    lines = sorted({g.nodes[r]["name"] for l in links if l["type"] == "Stop" for _, r in g.out_edges(l["id"])})
    return {"id": node, **g.nodes[node], "links": links, "lines": lines}


def busy_text(building: dict, minute: int, s: Scenario) -> str:
    campus = get_campus()
    n = busy_at(s, minute)[campus.buildings.index(building)]
    return f"{building['name']} is probably about {round(100 * n / building['capacity'])}% full at {clock(minute)}, roughly {round(n):,} people. That is an estimate, not a live count."
