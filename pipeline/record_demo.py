"""Record real API responses so the map can run as a static page with no server.

Start the API, then:
    python pipeline/record_demo.py
    cd web && VITE_DEMO=1 npx vite build --outDir dist-demo && cp -r ../data/demo dist-demo/demo
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "demo"
PLAIN = {"day_type": "academic", "weekend": False, "weather": {"kind": "clear", "start": 0, "end": 1560}, "event": None,
         "closed_buildings": [], "suspended_routes": [], "measures": []}
GAME = PLAIN | {"weekend": True, "weather": {"kind": "rain", "start": 1020, "end": 1560},
                "event": {"venue_id": "scott-stadium", "attendees": 55000, "start": 1140, "duration": 210}}
HOOPS = PLAIN | {"event": {"venue_id": "john-paul-jones-arena", "attendees": 14000, "start": 1140, "duration": 130}}
MEASURES = ["extra_shuttles", "open_lots", "open_streets", "stagger_exit"]
RUNS = [PLAIN, GAME, *[GAME | {"measures": [m]} for m in MEASURES], HOOPS,
        PLAIN | {"day_type": "exam", "closed_buildings": ["shannon-library"]},
        PLAIN | {"weather": {"kind": "snow", "start": 0, "end": 1560}}, PLAIN | {"suspended_routes": ["gold"]}]


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    api = httpx.Client(base_url="http://127.0.0.1:8000", timeout=120)
    questions = re.findall(r'^  "(.*)",$', (ROOT / "web/src/util.ts").read_text().split("QUESTIONS = [")[1], re.M)
    tape: dict = {"runs": {}, "advice": {}, "asks": {}, "graph": {}}
    # Must match fingerprint() in web/src/api.ts.
    key = lambda s: json.dumps(s, sort_keys=True, separators=(",", ":"))

    def record(s: dict) -> None:
        if key(s) in tape["runs"]:
            return
        r = api.post("/api/scenarios", json=s).raise_for_status().json()
        (OUT / f"{r['id']}.json").write_text(json.dumps(r, separators=(",", ":")))
        tape["runs"][key(s)] = f"{r['id']}.json"
        if s["event"] and s["event"]["attendees"] >= 2500:
            tape["advice"][key(s)] = api.post("/api/advice", json=s).raise_for_status().json()

    for s in RUNS:
        record(s)
    for q in questions:
        a = api.post("/api/ask", json={"text": q, "minute": 840}).raise_for_status().json()
        tape["asks"][q] = a
        for x in a["actions"]:
            if x["type"] == "scenario":
                bare = {k: v for k, v in x["scenario"].items() if k != "title"}
                if bare["event"]:
                    bare["event"] = {k: v for k, v in bare["event"].items() if k != "name"}
                record(bare)
    campus = api.get("/api/campus").json()
    (OUT / "campus.json").write_text(json.dumps(campus, separators=(",", ":")))
    for b in campus["buildings"]:
        if b["kind"] != "apartment":
            tape["graph"][b["id"]] = api.get(f"/api/graph/{b['id']}").json()
    (OUT / "tape.json").write_text(json.dumps(tape, separators=(",", ":")))
    print(len(tape["runs"]), "runs,", len(tape["asks"]), "answers")


if __name__ == "__main__":
    main()
