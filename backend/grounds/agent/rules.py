"""A keyless fallback: spot the question type, pull out the numbers, call the same tools.

It covers the questions the app is built around and says so when it can't help. It is
also the yardstick for the AI: both must turn a question into the same scenario.
"""
from __future__ import annotations

import re

from ..campus import get_campus
from ..service import Service
from .tools import call

HELP = ("I didn't catch that. Try one of these: a football game with 45,000 people in the rain, Shannon Library closing during finals, "
        "the Gold Line being suspended, a quiet place to study near food, or the best room for a 150-person event.")
TIME = re.compile(r"\b(?:at |by |from |around )?(\d{1,2})(?::(\d{2}))?\s*(a\.?m|p\.?m)\b", re.I)


def minutes(match: re.Match) -> int:
    h = int(match[1]) % 12 + (12 if match[3].lower().startswith("p") else 0)
    return h * 60 + int(match[2] or 0)


def number(text: str) -> int | None:
    m = re.search(r"\b(\d{1,3}(?:,\d{3})+|\d{2,6})(k?)\b(?!\s*(?::|-?\s*min|a\.?m|p\.?m))", text, re.I) or re.search(r"\b(\d{1,2})(k)\b", text, re.I)
    return int(m[1].replace(",", "")) * (1000 if m[2] else 1) if m else None


def buildings_in(text: str) -> list[dict]:
    campus, found = get_campus(), []
    low = text.lower()
    names = sorted(((n.lower(), b) for b in campus.buildings if b["kind"] != "apartment" for n in (b["name"], *b["aliases"])), key=lambda x: -len(x[0]))
    for n, b in names:
        if len(n) > 2 and re.search(rf"\b{re.escape(n)}\b", low):
            low = low.replace(n, " ")
            if b not in found:
                found.append(b)
    return found


def parse(question: str, minute: int, today: dict) -> tuple[str, dict] | None:
    """Question -> (tool name, arguments)."""
    q = question.lower()
    clocks = [(m.start(), minutes(m)) for m in TIME.finditer(question)]
    exam = bool(re.search(r"finals|exam", q))
    day = {"day_type": "exam" if exam else today["day_type"], "weekend": today["weekend"]}
    if re.search(r"saturday|sunday|weekend", q):
        day["weekend"] = True
    elif re.search(r"monday|tuesday|wednesday|thursday|friday|weekday", q):
        day["weekend"] = False
    places, n = buildings_in(question), number(question)

    if re.search(r"\bstud(y|ying)\b", q) and not re.search(r"clos|student", q):
        walk = re.search(r"(\d+)[ -]*min", q)
        at = clocks[0][1] if clocks else minute
        return "study_spots", {"minute": at, "quiet": not re.search(r"loud|social|group", q), "max_walk_minutes": int(walk[1]) if walk else 10,
                               "food_within_minutes": 5 if re.search(r"food|coffee|eat|snack", q) else None,
                               "near_building_id": places[0]["id"] if places else None, **day}
    if re.search(r"(best|optimal|good|right|which) (location|venue|place|room|spot)|where (should|can|could) (we|i) (host|hold)|find .*(location|venue|room)", q):
        return "rank_venues", {"attendees": n or 100, "minute": clocks[0][1] if clocks else 1140, **day}
    if re.search(r"how (busy|full|crowded|packed)", q) and places:
        return "how_busy", {"building_id": places[0]["id"], "minute": clocks[0][1] if clocks else minute, **day}
    if re.search(r"how (long|far)|walk", q) and len(places) >= 2 and not n:
        first = sorted(places, key=lambda b: min((q.find(x.lower()) for x in (b["name"], *b["aliases"]) if x.lower() in q), default=0))
        return "walk_time", {"from_building_id": first[0]["id"], "to_building_id": first[1]["id"]}

    s: dict = {**day}
    routes = [r["id"] for r in get_campus().routes if re.search(rf"\b{r['id']}\b", q)]
    if routes and re.search(r"suspend|cancel|stop|without|cut|down", q):
        s["suspended_routes"] = routes
    closing = re.search(r"clos(e|ed|es|ing|ure)|shut", q)
    if closing and places:
        s["closed_buildings"] = [b["id"] for b in places[:3]]
    storm = re.search(r"snow|blizzard|rain|storm|thunder", q)
    if storm:
        kind = "snow" if storm[0] in ("snow", "blizzard") or "snow" in q else "rain"
        near = [t for pos, t in clocks if 0 <= pos - storm.start() < 45]
        s["weather"] = {"kind": kind, "start": near[0] if near else 0}
    game = re.search(r"football|basketball|game|playing|concert|scott stadium|jpj|john paul jones", q)
    if game and not closing:
        hoops = bool(re.search(r"basketball|jpj|john paul jones", q))
        rain_at = s.get("weather", {}).get("start")
        kick = [t for pos, t in clocks if t != rain_at] or [1140 if hoops else 900]
        venue = "john-paul-jones-arena" if hoops else "scott-stadium"
        full = 14_000 if hoops or "arena" in q else 61_500
        s["event"] = {"venue_id": venue, "name": "Basketball at JPJ" if hoops else "Football at Scott Stadium",
                      "attendees": n or (full if "sold" in q else 14_000 if hoops else 45_000), "start": min(1380, max(420, kick[0])), "duration": 130 if hoops else 210}
        if not hoops and not re.search(r"monday|tuesday|wednesday|thursday|friday", q):
            s["weekend"] = True
    elif n and places and not closing and re.search(r"event|people|attend|meeting|party|gala", q):
        s["event"] = {"venue_id": places[0]["id"], "name": f"Event at {places[0]['name']}", "attendees": n, "start": min(1380, max(420, clocks[0][1] if clocks else 1140)), "duration": 120}
    if not set(s) - {"day_type", "weekend"} and not exam:
        return None
    s["title"] = question.strip()[:110]
    return "run_scenario", s


def answer(question: str, here: dict, minute: int, today: dict, service: Service) -> dict:
    parsed = parse(question, minute, today)
    if not parsed:
        return {"answer": HELP, "actions": [], "tools": []}
    name, args = parsed
    summary, action = call(name, args, service, here)
    return {"answer": WORDS[name](summary), "actions": [action] if action else [], "tools": [name]}


def _study(r):
    if not r["spots"]:
        return "Nothing fits within that walk. Try a longer walk or drop the food filter."
    a, rest = r["spots"][0], r["spots"][1:3]
    text = f"Try {a['name']}. It is about {a['walk_minutes']} minutes away, probably {a['estimated_full']}% full at {r['at']}, and {a['food']} is {a['food_minutes']} minute{'' if a['food_minutes'] == 1 else 's'} from the door."
    if rest:
        text += " Next best: " + " and ".join(f"{x['name']} ({x['walk_minutes']} min, {x['estimated_full']}% full)" for x in rest) + "."
    return text + " Fullness is estimated, not counted, and I don't know opening hours."


def _venues(r):
    if not r["venues"]:
        return "No room on my list holds that many people."
    a = r["venues"][0]
    lines = f"{', '.join(a['bus_lines'])} stop{'s' if len(a['bus_lines']) == 1 else ''} nearby" if a["bus_lines"] else "no bus runs nearby at that time"
    text = f"{a['name']} looks best: room for about {a['capacity']}, an average {a['average_walk']} minute walk from where students live, and {lines}."
    if len(r["venues"]) > 1:
        text += " Also consider " + " or ".join(v["name"] for v in r["venues"][1:3]) + "."
    return text + " Room sizes are my estimates, so confirm with Events Planning."


def _scenario(r):
    out = []
    the = lambda name: f"the {name[0].lower()}{name[1:]}" if name.startswith(("Sidewalk", "Path", "Steps", "Crossing", "Drive")) else name
    if r.get("event"):
        if r["crowded_paths"]:
            h = r["crowded_paths"][0]
            out.append(f"The worst squeeze is {the(h['name'])} around {h['time']}, with about {h['people_per_min']} people a minute{' leaving' if h['phase'] == 'leaving' else ''}.")
        else:
            out.append("Paths cope fine with this one.")
        roads = [x["name"] for x in r["crowded_roads"][:3]]
        if roads:
            out.append(f"The slowest roads are {', '.join(roads[:-1]) + ' and ' + roads[-1] if len(roads) > 1 else roads[0]}.")
        k = {x["label"]: x for x in r["headline_numbers"]}
        no_space = k["Cars with no space"]
        if no_space["value"] != "0":
            out.append(f"About {no_space['value']} cars find no space on Grounds.")
        for x in r["shuttles"]:
            if x["after"]["wait_p90"] >= 10:
                out.append(f"After the event, one in ten people wait over {round(x['after']['wait_p90'])} minutes for the {x['name']}.")
        out.append(f"Most cars are gone by {k['95% of cars gone by']['value']}.")
    else:
        moves = [x for x in r.get("where_people_move", []) if x["now"] > x["usual"] and x["kind"] != "residence"][:3]
        lost = next((x for x in r.get("where_people_move", []) if x["now"] == 0), None)
        if lost and moves:
            out.append(f"At {lost['hour']}, about {lost['usual']:,} people would have to go elsewhere. Most head to " + ", ".join(f"{m['name']} ({m['usual']:,} to {m['now']:,})" for m in moves) + ".")
        for x in r["bus_lines"]:
            if not x["running"] and x["riders_usual"] > 200:
                out.append(f"The {x['name']} normally carries about {x['riders_usual']:,} trips a day, which would shift to walking and other lines.")
        b = max((x for x in r["bus_lines"] if x["running"]), key=lambda x: x["peak_load"], default=None)
        if b:
            out.append(f"The fullest bus is the {b['name']} at {round(b['peak_load'] * 100)}% of capacity around {b['peak_at']}, against {round(b['peak_usual'] * 100)}% on a normal day.")
    return " ".join(out) + " This is a forecast from the model, not observed data."


WORDS = {"study_spots": _study, "rank_venues": _venues, "how_busy": lambda r: r["estimate"],
         "walk_time": lambda r: f"{r['from']} to {r['to']} is about a {r['minutes']} minute walk.", "run_scenario": _scenario}
