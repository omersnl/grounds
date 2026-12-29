"""Turn raw map layers plus hand-curated facts into the campus dataset.

Reads   data/raw/*.parquet and data/curated/*
Writes  data/campus/campus.json      what the simulation needs
        web/public/basemap.json      what the 3D map draws

Every estimated number carries a basis of "published" or "estimated" so the app
can tell people which is which.

    python pipeline/build_campus.py
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path

import networkx as nx
import pyarrow.parquet as pq
import shapely
import yaml
from shapely.ops import substring
from shapely.strtree import STRtree

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
CURATED = yaml.safe_load((ROOT / "data/curated/campus.yaml").read_text())
JPJ = yaml.safe_load((ROOT / "data/curated/jpj.yaml").read_text())
BOX = shapely.box(-78.5300, 38.0215, -78.4890, 38.0560)

# A local flat projection. Over 4 km the error is centimetres.
LAT0 = 38.036
MX = 111_320 * math.cos(math.radians(LAT0))
MY = 110_990


SPELLING = {"Elson Builiding": "Elson Building", "Central Grounds Parking": "Central Grounds Garage"}


def read(layer: str, columns: list[str]) -> list[dict]:
    rows = pq.read_table(RAW / f"{layer}.parquet", columns=[*columns, "geometry"]).to_pylist()
    for row in rows:
        row["geom"] = shapely.from_wkb(row.pop("geometry"))
        row["name"] = SPELLING.get(n := (row.get("names") or {}).get("primary"), n)
    return rows


def to_m(geom):
    return shapely.transform(geom, lambda c: c * [MX, MY])


def r5(x: float) -> float:
    return round(x, 5)


def coords(line) -> list[list[float]]:
    return [[r5(x), r5(y)] for x, y, *_ in line.coords]


def pack(points: list[list[float]]) -> list[int]:
    """Delta-encode a line in 1e-5 degree steps. A third of the size of raw coordinates."""
    out, px, py = [], 0, 0
    for x, y in points:
        ix, iy = round(x * 1e5), round(y * 1e5)
        out += [ix - px, iy - py]
        px, py = ix, iy
    return out


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


# --- network ---------------------------------------------------------------
WALK_ONLY = {"footway", "steps", "path", "pedestrian", "cycleway", "track"}
NO_WALK = {"motorway", "trunk"}
DRIVE = {"motorway", "trunk", "primary", "secondary", "tertiary", "residential", "unclassified", "service"}
# Usable walking width in metres. Roads count both sidewalks.
WIDTH = {"footway": 2.4, "path": 1.8, "steps": 2.2, "pedestrian": 6.0, "cycleway": 3.0, "track": 2.5,
         "primary": 3.0, "secondary": 3.0, "tertiary": 3.0, "residential": 3.0, "unclassified": 3.0,
         "service": 3.5, "unknown": 2.0}
# Vehicles per hour, one direction, allowing for signals.
ROAD_CAP = {"motorway": 3600, "trunk": 3200, "primary": 1300, "secondary": 900, "tertiary": 700,
            "residential": 400, "unclassified": 400, "service": 350}
ROAD_KMH = {"motorway": 88, "trunk": 75, "primary": 45, "secondary": 40, "tertiary": 36,
            "residential": 30, "unclassified": 30, "service": 16}


def is_oneway(segment: dict) -> bool:
    for rule in segment["access_restrictions"] or []:
        when = rule.get("when") or {}
        if rule["access_type"] == "denied" and when.get("heading") == "backward" and not when.get("mode"):
            return True
    return False


def build_network(segments: list[dict], connectors: dict[str, tuple[float, float]]):
    edges = []
    for seg in segments:
        cls = seg["class"]
        if seg["subtype"] != "road" or cls not in WALK_ONLY | DRIVE | {"unknown"} or not seg["geom"].intersects(BOX):
            continue
        if seg["subclass"] == "driveway" and seg["geom"].length * MX < 25:
            continue
        cuts = sorted({(c["at"], c["connector_id"]) for c in seg["connectors"]})
        for (a, ida), (b, idb) in zip(cuts, cuts[1:]):
            if b - a < 1e-6 or ida not in connectors or idb not in connectors:
                continue
            line = substring(seg["geom"], a, b, normalized=True)
            if line.geom_type != "LineString":
                continue
            edges.append({
                "a": ida, "b": idb, "len": to_m(line).length, "cls": cls, "name": seg["name"],
                "walk": cls not in NO_WALK, "drive": cls in DRIVE, "oneway": is_oneway(seg),
                "crossing": seg["subclass"] == "crosswalk", "line": line,
            })
    # Keep the part of the network everyone can reach on foot, plus roads joined to it.
    graph = nx.Graph()
    graph.add_edges_from((e["a"], e["b"]) for e in edges)
    keep = max(nx.connected_components(graph), key=len)
    walk = nx.Graph()
    walk.add_edges_from((e["a"], e["b"]) for e in edges if e["walk"])
    walkable = max(nx.connected_components(walk), key=len)
    out = []
    for e in edges:
        if e["a"] in keep and e["a"] != e["b"]:
            e["walk"] = e["walk"] and e["a"] in walkable
            if e["walk"] or e["drive"]:
                out.append(e)
    ids = {n: i for i, n in enumerate(sorted({n for e in out for n in (e["a"], e["b"])}))}
    nodes = [list(map(r5, connectors[n])) for n in ids]
    for e in out:
        e["a"], e["b"] = ids[e["a"]], ids[e["b"]]
    return nodes, out


def label_edges(edges: list[dict], buildings: list[dict]) -> None:
    """Give every edge a name a person would recognise."""
    streets = [e for e in edges if e["name"] and e["drive"]]
    street_tree = STRtree([to_m(e["line"]) for e in streets])
    named = [b for b in buildings if b["kind"] != "apartment"]
    place_tree = STRtree([shapely.Point(b["lon"] * MX, b["lat"] * MY) for b in named])
    for e in edges:
        if e["name"]:
            continue
        mid = to_m(e["line"]).interpolate(0.5, normalized=True)
        i, d = street_tree.query_nearest(mid, max_distance=16, return_distance=True, all_matches=False)
        if len(i):
            e["name"] = ("Crossing on " if e["crossing"] else "Sidewalk on ") + streets[i[0]]["name"]
        else:
            what = {"steps": "Steps", "service": "Drive"}.get(e["cls"], "Path")
            e["name"] = f"{what} by {named[place_tree.nearest(mid)]['name']}"


# --- buildings -------------------------------------------------------------
KIND_OF = {name: kind for kind, names in CURATED["kinds"].items() for name in names}
# Square metres of floor per person when a building is as full as it normally gets.
M2_PER_PERSON = {"academic": 14, "office": 25, "library": 8, "dining": 5, "gym": 14, "residence": 26,
                 "apartment": 42, "hospital": 30, "venue": 9, "stadium": 1, "arena": 1}
LEVEL_M = 3.8


def floors_of(row: dict, kind: str) -> int:
    if row["name"] in CURATED["floors"]:
        return CURATED["floors"][row["name"]]
    if row["num_floors"]:
        return row["num_floors"]
    if row["height"]:
        return max(1, round(row["height"] / LEVEL_M))
    return {"apartment": 3, "residence": 3, "academic": 3, "hospital": 5}.get(kind, 2)


def build_buildings(rows: list[dict]) -> list[dict]:
    out, seen = [], Counter()
    for row in rows:
        c = row["geom"].centroid
        if not BOX.contains(c):
            continue
        name, area = row["name"], to_m(row["geom"]).area
        kind = KIND_OF.get(name)
        if name and not kind and row["subtype"] == "education" and not re.search(
                r"Plant|Garage|Shed|Storage|Quonset|Modular|Annex|Hotel [A-F]|Greenhouse|Elementary|School City|Montessori|Permit|Pavil|Garage|Warehouse|Stores|Print and Mail|Ivy Stacks|Facilit", name):
            kind = "academic"
        if not kind and row["subtype"] == "residential" and area > 420:
            kind = "apartment"
        if not kind or area < 120:
            continue
        floors = floors_of(row, kind)
        published = CURATED["published_capacity"].get(name)
        capacity = published["value"] if published else max(8, round(area * floors / M2_PER_PERSON[kind]))
        basis, source = ("published", published["source"]) if published else ("estimated", None)
        if name == "John Paul Jones Arena":
            capacity = CURATED["bookable"][name]["capacity"]
        name = name or f"Apartments near {row['geom'].centroid.y:.4f}, {row['geom'].centroid.x:.4f}"
        base = slug(name)
        seen[base] += 1
        out.append({
            "id": base if seen[base] == 1 else f"{base}-{seen[base]}", "name": name, "kind": kind,
            "lon": r5(c.x), "lat": r5(c.y), "area": round(area), "floors": floors, "capacity": capacity,
            "capacity_basis": basis, "capacity_source": source, "aliases": CURATED["aliases"].get(name, []),
            "bookable": CURATED["bookable"].get(name), "study": CURATED["study_spots"].get(name),
            "overture_id": row["id"],
        })
    return out


def name_apartments(buildings: list[dict], segments: list[dict]) -> None:
    roads = [s for s in segments if s["name"] and s["class"] in {"primary", "secondary", "tertiary", "residential"}]
    tree = STRtree([s["geom"] for s in roads])
    counts = Counter()
    for b in buildings:
        if b["kind"] == "apartment" and (b["name"].startswith("Apartments near") or re.fullmatch(r"\d+", b["name"])):
            street = roads[tree.nearest(shapely.Point(b["lon"], b["lat"]))]["name"]
            counts[street] += 1
            b["name"] = f"Apartments on {street} ({counts[street]})"
            b["id"] = slug(b["name"])


# --- parking ---------------------------------------------------------------
PUBLIC_GAMEDAY = {
    "Arena Parking Garage": "free", "Arena Surface Parking": "free", "Darden Parking Garage": "free",
    "Fontaine Research Park Garage": "free", "Central Grounds Garage": "paid", "South Garage": "paid",
    "Emmet / Ivy Parking Garage": "paid",
}
GAMEDAY_SOURCE = "https://virginiasports.com/football-gameday-parking"


def build_parking(infra: list[dict], stadium, campus_points: STRtree) -> list[dict]:
    lots, used = [], []
    for row in infra:
        if row["class"] != "parking" or row["geom"].geom_type not in {"Polygon", "MultiPolygon"}:
            continue
        area, c = to_m(row["geom"]).area, row["geom"].centroid
        name = row["name"]
        if not BOX.contains(c) or area < 900 or any(u.intersects(c) for u in used):
            continue
        near = campus_points.query(shapely.Point(c.x * MX, c.y * MY), predicate="dwithin", distance=170)
        private = not len(near) and name not in PUBLIC_GAMEDAY
        if private or (name and re.search("Patient|Marriott|Jefferson School|Handicapped", name)):
            continue
        garage = bool(name and re.search("Garage|Central Grounds Garage", name)) and name != "Arena Surface Parking"
        published = CURATED["published_spaces"].get(name)
        levels = 5 if name in {"Emmet / Ivy Parking Garage", "South Garage"} else 4 if garage else 1
        spaces = published["value"] if published else round(area * levels / (30 if garage else 28))
        dist = math.hypot((c.x - stadium.x) * MX, (c.y - stadium.y) * MY)
        gameday = PUBLIC_GAMEDAY.get(name)
        if not gameday and 38.0495 < c.y < 38.0552 and c.x < -78.508:
            gameday = "free"            # D3 and The Park lots on North Grounds
        if not gameday and dist < 950:
            gameday = "pass"            # donor and permit lots beside the stadium
        lots.append({"name": name, "lon": r5(c.x), "lat": r5(c.y), "spaces": spaces, "garage": garage,
                     "basis": "published" if published else "estimated",
                     "source": published["source"] if published else None,
                     "gameday": gameday or "closed", "rings": [coords(p.exterior) for p in shapely.get_parts(row["geom"])]})
        used.append(row["geom"])
    for x in JPJ["new_lots"]:
        w, h = x["size"][0] / 2 / MX, x["size"][1] / 2 / MY
        ring = shapely.box(x["lon"] - w, x["lat"] - h, x["lon"] + w, x["lat"] + h).exterior
        lots.append({"name": x["name"], "lon": x["lon"], "lat": x["lat"], "spaces": x["spaces"], "garage": True, "basis": "published",
                     "source": x["source"], "gameday": "unknown", "rings": [coords(ring)]})
    return lots


def build_jpj(lots: list[dict], edges: list[dict], nodes: list) -> dict:
    """What a JPJ game changes, with names turned into the ids the simulation uses."""
    ids = {l["name"]: l["id"] for l in lots}
    south = JPJ["closure"]["south_of"]
    closure = [i for i, e in enumerate(edges) if e["drive"] and e["name"] == JPJ["closure"]["road"] and max(nodes[e["a"]][1], nodes[e["b"]][1]) < south]
    assert closure, "Copeley Road closure not found on the map"
    games = [{"date": str(g["date"]), "opponent": g["opponent"], "start": g["start"], "expected": g["expected"], "weekend": g["date"].weekday() > 4,
              "day_type": g.get("day_type", "academic"), "copeley": g.get("copeley", "open"), "tentative": g.get("tentative", False)} for g in JPJ["games"]]
    shuttle = JPJ["shuttle"]
    return {"venue_id": JPJ["venue"], "source": JPJ["source"], "lots": {ids[n]: s for n, s in JPJ["lots"].items()},
            "lots_open": JPJ["lots_open_minutes_before"], "overflow": [ids[n] for n in JPJ["overflow"]], "copeley_edges": closure, "games": games,
            "shuttle": {"name": shuttle["name"], "lots": [ids[n] for n in shuttle["lots"]], "starts": shuttle["starts_minutes_before"], "buses": shuttle["buses"]}}


def main() -> None:
    segments = read("segment", ["id", "names", "subtype", "class", "subclass", "connectors", "access_restrictions"])
    connectors = {r["id"]: (r["geom"].x, r["geom"].y) for r in read("connector", ["id"])}
    raw_buildings = read("building", ["id", "names", "height", "num_floors", "subtype", "class"])
    infra = read("infrastructure", ["id", "names", "subtype", "class"])
    land = read("land_use", ["id", "names", "subtype", "class"])
    water = read("water", ["id", "names", "subtype", "class"])
    places = read("place", ["id", "names", "basic_category", "confidence", "operating_status"])

    nodes, edges = build_network(segments, connectors)
    buildings = build_buildings(raw_buildings)
    if not any(b["name"] == "Scott Stadium" for b in buildings):
        field = next(r for r in land if r["name"] == "Scott Stadium" and r["class"] == "stadium")
        c, pub = field["geom"].centroid, CURATED["published_capacity"]["Scott Stadium"]
        buildings.append({"id": "scott-stadium", "name": "Scott Stadium", "kind": "stadium", "lon": r5(c.x), "lat": r5(c.y),
                          "area": round(to_m(field["geom"]).area), "floors": 1, "capacity": pub["value"],
                          "capacity_basis": "published", "capacity_source": pub["source"],
                          "aliases": CURATED["aliases"]["Scott Stadium"], "bookable": None, "study": None,
                          "overture_id": field["id"]})
    name_apartments(buildings, segments)
    label_edges(edges, buildings)
    missing = set(KIND_OF) - {b["name"] for b in buildings}
    if missing:
        print("curated names not found on the map:", sorted(missing))

    stadium = next(b for b in buildings if b["id"] == "scott-stadium")
    uva = [shapely.Point(b["lon"] * MX, b["lat"] * MY) for b in buildings if b["kind"] != "apartment"]
    lots = build_parking(infra, shapely.Point(stadium["lon"], stadium["lat"]), STRtree(uva))
    named = [b for b in buildings if b["kind"] != "apartment"]
    taken = Counter()
    for lot in lots:
        near = min(named, key=lambda b: math.hypot((b["lon"] - lot["lon"]) * MX, (b["lat"] - lot["lat"]) * MY))
        label = lot["name"] if lot["name"] and "Permit" not in lot["name"] else f"Lot by {near['name']}"
        taken[label] += 1
        lot["name"] = label if taken[label] == 1 else f"{label} {taken[label]}"
        lot["id"] = slug(lot["name"])

    buses = json.loads((ROOT / "data/curated/buses.json").read_text())
    stops = [{"id": slug(s["id"]), "name": s["name"], "lon": s["lon"], "lat": s["lat"]} for s in buses["stops"].values()]
    routes = [{**r, "stops": [slug(buses["stops"][str(n)]["id"]) for n in b["stops"]], "seconds": b["seconds"], "path": pack(b["path"])}
              for r in CURATED["routes"] for b in [buses["routes"][r["id"]]]]

    food = {"restaurant", "casual_eatery", "coffee_shop", "cafe", "fast_food_restaurant"}
    eats, seen = [], set()
    for p in places:
        c = p["geom"]
        if p["basic_category"] in food and p["confidence"] >= 0.75 and BOX.contains(c) and p["operating_status"] in (None, "open"):
            key = (p["name"], round(c.x, 3), round(c.y, 3))
            if key not in seen:
                seen.add(key)
                eats.append({"name": p["name"], "kind": p["basic_category"], "lon": r5(c.x), "lat": r5(c.y)})

    out_edges = [{"a": e["a"], "b": e["b"], "len": round(e["len"], 1), "cls": e["cls"], "name": e["name"],
                  "walk": e["walk"], "drive": e["drive"], "oneway": e["oneway"], "crossing": e["crossing"],
                  "width": WIDTH.get(e["cls"], 2.0), "cap": ROAD_CAP.get(e["cls"], 0), "kmh": ROAD_KMH.get(e["cls"], 0),
                  "path": coords(e["line"])} for e in edges]
    jpj = build_jpj(lots, out_edges, nodes)
    for lot in lots:
        lot["name"] = JPJ["labels"].get(lot["name"], lot["name"])       # ids are already set, so saved links still work
    campus = {"source": "Overture Maps 2026-12-16.0 (includes OpenStreetMap data, ODbL)", "nodes": nodes, "edges": out_edges,
              "buildings": buildings, "parking": [{k: v for k, v in l.items() if k != "rings"} for l in lots],
              "stops": stops, "routes": routes, "food": eats, "gateways": CURATED["gateways"],
              "jpj": jpj}
    (ROOT / "data/campus/campus.json").write_text(json.dumps(campus, separators=(",", ":")))

    modelled = {b["overture_id"]: b["id"] for b in buildings}
    draw_buildings = []
    for row in raw_buildings:
        if BOX.contains(row["geom"].centroid):
            g = shapely.simplify(row["geom"], 0.000006)
            height = row["height"] or (row["num_floors"] or 0) * LEVEL_M or (12 if row["id"] in modelled else 5)
            for part in shapely.get_parts(g):
                draw_buildings.append([modelled.get(row["id"], 0), round(height, 1), *[pack(coords(r)) for r in (part.exterior, *part.interiors)]])
    # The stadium is mapped as grounds, not a building, so raise its stands ourselves.
    bowl = to_m(next(r for r in land if r["name"] == "Scott Stadium" and r["class"] == "stadium")["geom"])
    stands = shapely.transform(bowl.difference(bowl.buffer(-32)), lambda c: c / [MX, MY])
    for part in shapely.get_parts(stands):
        draw_buildings.append(["scott-stadium", 17, *[pack(coords(r)) for r in (part.exterior, *part.interiors)]])
    clip = lambda g: shapely.simplify(shapely.intersection(shapely.make_valid(g), BOX.buffer(0.004)), 0.00001)
    polys = lambda g: [[pack(coords(p.exterior)), *[pack(coords(i)) for i in p.interiors]] for p in shapely.get_parts(g) if p.geom_type == "Polygon" and not p.is_empty]
    green = {"park", "grass", "garden", "pitch", "golf_course", "recreation_ground", "cemetery", "grave_yard", "stadium", "forest", "track", "playground", "allotments", "fairway"}
    base = {
        "buildings": draw_buildings,
        "green": [p for r in land if r["class"] in green and r["class"] not in {"national_park"} for p in polys(clip(r["geom"]))],
        "water": [p for r in water for p in polys(clip(r["geom"]))],
        "streams": [pack(coords(l)) for r in water for l in shapely.get_parts(clip(r["geom"])) if l.geom_type == "LineString" and not l.is_empty],
        "roads": [[{"motorway": 4, "trunk": 4, "primary": 3, "secondary": 3, "tertiary": 2, "residential": 1, "unclassified": 1}.get(s["class"], 0), pack(coords(l))]
                  for s in segments if s["subtype"] == "road" and s["subclass"] not in {"driveway", "parking_aisle", "sidewalk", "crosswalk"}
                  for l in shapely.get_parts(clip(s["geom"])) if l.geom_type == "LineString" and not l.is_empty],
        "rail": [pack(coords(l)) for s in segments if s["subtype"] == "rail" for l in shapely.get_parts(clip(s["geom"])) if l.geom_type == "LineString" and not l.is_empty],
        "parking": [[l["id"], pack(ring)] for l in lots for ring in l["rings"]],
    }
    target = ROOT / "web/public"
    target.mkdir(parents=True, exist_ok=True)
    (target / "basemap.json").write_text(json.dumps(base, separators=(",", ":")))
    (target / "network.json").write_text(json.dumps([pack(e["path"]) for e in out_edges], separators=(",", ":")))
    kinds = Counter(b["kind"] for b in buildings)
    print(f"{len(nodes):,} nodes, {len(edges):,} edges, buildings {dict(kinds)}, {len(lots)} lots "
          f"({sum(l['spaces'] for l in lots):,} spaces), {len(stops)} stops, {len(eats)} places to eat")


if __name__ == "__main__":
    main()
