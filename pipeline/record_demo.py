"""Record the scheduled games so the server-free demo opens at once. It simulates anything else itself.

Start the API, then:
    python pipeline/record_demo.py && python pipeline/build_engine.py
    cd web && VITE_DEMO=1 npx vite build --outDir dist-demo && cp -r ../data/demo dist-demo/demo && cp -r ../data/engine dist-demo/engine
"""
from __future__ import annotations

import json
import shutil
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from grounds.campus import get_campus                                    # noqa: E402
from grounds.places import crow_minutes                                 # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "demo"
PLAIN = {"day_type": "academic", "weekend": False, "weather": {"kind": "clear", "start": 0, "end": 1560}, "event": None,
         "closed_buildings": [], "suspended_routes": [], "measures": [], "copeley": "open"}
FOOTBALL = PLAIN | {"weekend": True, "weather": {"kind": "rain", "start": 1020, "end": 1560},
                    "event": {"venue_id": "scott-stadium", "attendees": 55000, "start": 1140, "duration": 210}}
# The ones the page suggests that need no new simulation. See web/src/util.ts.
QUESTIONS = [("fan", "Where should I park without a pass?"), ("fan", "When should I leave to beat the crowd?"), ("fan", "Find a quiet place to study near food"),
             ("staff", "What would help the most?"), ("staff", "How busy is Clemons at 9 PM?")]
OTHERS = [PLAIN, PLAIN | {"day_type": "exam", "closed_buildings": ["shannon-library"]},
          PLAIN | {"weather": {"kind": "snow", "start": 0, "end": 1560}}, PLAIN | {"suspended_routes": ["gold"]}]


def places() -> dict:
    """Walking times and study places, for the preview where Claude answers but nothing can be simulated."""
    campus = get_campus()
    main = [b for b in campus.buildings if b["kind"] != "apartment"]
    nodes = [campus.walk_node(b) for b in main]
    study = {}
    for b in main:
        if b["study"]:
            away, name = min((crow_minutes(b, f), f["name"]) for f in campus.food)
            study[b["id"]] = {"quiet": b["study"]["quiet"], "note": b["study"]["note"], "food": name, "food_minutes": max(1, round(away))}
    return {"ids": [b["id"] for b in main], "walk": [[min(999, round(float(m))) for m in campus.walk.tree(n)[0][nodes]] for n in nodes], "study": study}


def main() -> None:
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir(parents=True)
    api = httpx.Client(base_url="http://127.0.0.1:8000", timeout=300)
    tape: dict = {"runs": {}, "advice": {}, "graph": {}, "answers": {}}
    # Must match fingerprint() in web/src/api.ts.
    key = lambda s: json.dumps(s, sort_keys=True, separators=(",", ":"))

    def post(path: str, s: dict) -> dict:
        while (r := api.post(path, json=s)).status_code == 429:         # the API limits everyone, this script included
            time.sleep(3)
        return r.raise_for_status().json()

    def record(s: dict) -> None:
        r = post("/api/scenarios", s)
        (OUT / f"{r['id']}.json").write_text(json.dumps(r, separators=(",", ":")))
        tape["runs"][key(s)] = f"{r['id']}.json"

    campus = api.get("/api/campus").json()
    games = [PLAIN | {"day_type": g["day_type"], "weekend": g["weekend"], "copeley": g["copeley"],
                      "event": {"venue_id": "john-paul-jones-arena", "attendees": g["expected"], "start": g["start"], "duration": 130}} for g in campus["games"]]
    for s in OTHERS:
        record(s)
    for s in [*games, FOOTBALL]:
        record(s)
        advice = tape["advice"][key(s)] = post("/api/advice", s)
        if advice["plan"]:
            record(s | {"measures": advice["plan"]["measures"]})
        for role, q in QUESTIONS:
            tape["answers"][f"{role}|{q}|{key(s)}"] = post("/api/ask", {"text": q, "role": role, "minute": 1080, "day_type": s["day_type"], "weekend": s["weekend"], "near": None, "scenario": s})
        for o in advice["options"]:                                     # so trying one change is instant
            record(s | {"measures": [o["measure"]]})
    (OUT / "campus.json").write_text(json.dumps(campus, separators=(",", ":")))
    for b in campus["buildings"]:
        if b["kind"] != "apartment":
            tape["graph"][b["id"]] = api.get(f"/api/graph/{b['id']}").json()
    (OUT / "places.json").write_text(json.dumps(places(), separators=(",", ":")))
    (OUT / "tape.json").write_text(json.dumps(tape, separators=(",", ":")))
    print(len(tape["runs"]), "runs,", len(tape["advice"]), "plans")


if __name__ == "__main__":
    main()
