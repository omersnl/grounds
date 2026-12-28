"""Save UVA's bus routes from the public feed behind its bus tracker (uva.transloc.com).

The saved file is committed, so a build gives the same result even after UVA changes
a route. Run this again when it does, then rebuild the campus:

    python pipeline/fetch_buses.py && python pipeline/build_campus.py
"""
from __future__ import annotations

import datetime
import json
from collections import Counter
from pathlib import Path

import httpx
import yaml

ROOT = Path(__file__).resolve().parents[1]
FEED = "https://uva.transloc.com/Services/JSONPRelay.svc/GetRoutesForMapWithScheduleWithEncodedLine"


def decode(line: str) -> list[list[float]]:
    """Unpack Google's encoded polyline format into [lon, lat] points."""
    out, at, values, value, bits = [], [0, 0], [], 0, 0
    for ch in line:
        n = ord(ch) - 63
        value |= (n & 31) << bits
        bits += 5
        if n < 32:
            values.append(~(value >> 1) if value & 1 else value >> 1)
            value = bits = 0
    for dlat, dlon in zip(values[::2], values[1::2]):
        at = [at[0] + dlat, at[1] + dlon]
        out.append([at[1] / 1e5, at[0] / 1e5])
    return out


def main() -> None:
    feed = {r["RouteID"]: r for r in httpx.get(FEED, timeout=30).raise_for_status().json()}
    wanted = {r["id"]: r["transloc"][0] for r in yaml.safe_load((ROOT / "data/curated/campus.yaml").read_text())["routes"]}
    stops, routes = {}, {}
    for name, number in wanted.items():
        order = sorted(feed[number]["Stops"], key=lambda s: s["Order"])
        for s in order:
            stops[s["AddressID"]] = {"name": s["Description"], "lon": round(s["Longitude"], 5), "lat": round(s["Latitude"], 5)}
        routes[name] = {"note": feed[number]["InfoText"], "stops": [s["AddressID"] for s in order],
                        "seconds": [s["SecondsToNextStop"] + s["SecondsAtStop"] for s in order], "path": decode(feed[number]["EncodedPolyline"])}
    names = Counter(s["name"] for s in stops.values())
    for number, s in stops.items():                    # opposite sides of a street can share a name
        s["id"] = f"{s['name']} {number}" if names[s["name"]] > 1 else s["name"]
    out = {"source": FEED, "fetched": datetime.date.today().isoformat(), "stops": stops, "routes": routes}
    (ROOT / "data/curated/buses.json").write_text(json.dumps(out, separators=(",", ":")))
    print(len(stops), "stops;", ", ".join(f"{k} {sum(r['seconds']) / 60:.0f} min" for k, r in routes.items()))


if __name__ == "__main__":
    main()
