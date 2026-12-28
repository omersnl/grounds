"""The things an assistant may do. Every number in an answer has to come from one of these.

Tools return a short summary for the model to read, plus an action telling the map
what to show. The model never sees or invents raw simulation output.
"""
from __future__ import annotations

from typing import Literal

from pydantic import Field

from ..campus import get_campus
from ..places import busy_text, rank_venues, study_spots
from ..scenario import DayType, Scenario, Strict, clock
from ..service import Service


class FindPlace(Strict):
    """Look up a building's id by name or nickname. Use before any tool that needs a building id."""
    query: str = Field(max_length=80)


class StudySpots(Strict):
    """Rank places to study near the user right now, by quiet, free seats, distance and nearby food."""
    minute: int = Field(ge=0, le=1560, description="Minutes after midnight")
    quiet: bool = True
    max_walk_minutes: float = Field(10, ge=1, le=40)
    food_within_minutes: float | None = Field(None, description="Set only when they want food nearby")
    near_building_id: str | None = Field(None, description="Leave empty to use the user's position")
    day_type: DayType = "academic"
    weekend: bool = False


class RankVenues(Strict):
    """Rank bookable campus rooms for an event by size, access, transit, parking and clashes with other events."""
    attendees: int = Field(ge=5, le=20_000)
    minute: int = Field(1140, ge=420, le=1380)
    day_type: DayType = "academic"
    weekend: bool = False
    competing_building_ids: list[str] = Field(default_factory=list, max_length=5)


class HowBusy(Strict):
    """Estimate how full one building is at a time of day."""
    building_id: str
    minute: int = Field(ge=0, le=1560)
    day_type: DayType = "academic"
    weekend: bool = False


class WalkTime(Strict):
    """Walking minutes between two buildings, along real paths."""
    from_building_id: str
    to_building_id: str


class RunScenario(Scenario):
    """Simulate a what-if on campus: an event, closed buildings, suspended bus routes, bad weather, or a mix.
    Use for any question about congestion, parking, crowds or what would happen. Takes a few seconds."""


TOOLS = {"find_place": FindPlace, "study_spots": StudySpots, "rank_venues": RankVenues,
         "how_busy": HowBusy, "walk_time": WalkTime, "run_scenario": RunScenario}


class ToolError(Exception):
    pass


def _building(ref: str) -> dict:
    campus = get_campus()
    b = campus.building.get(ref) or campus.find(ref)
    if not b:
        raise ToolError(f"No building matches {ref!r}. Try find_place.")
    return b


def call(name: str, args: dict, service: Service, here: dict) -> tuple[dict, dict | None]:
    """Validate, run, and return (summary for the model, action for the map)."""
    if name not in TOOLS:
        raise ToolError(f"No tool called {name}")
    a, campus = TOOLS[name].model_validate(args), get_campus()
    if name == "find_place":
        b = _building(a.query)
        return {"id": b["id"], "name": b["name"], "kind": b["kind"], "capacity": b["capacity"], "capacity_is": b["capacity_basis"]}, {"type": "focus", "id": b["id"]}
    if name == "how_busy":
        b = _building(a.building_id)
        s = Scenario(day_type=a.day_type, weekend=a.weekend)
        return {"estimate": busy_text(b, a.minute, s)}, {"type": "focus", "id": b["id"], "minute": a.minute}
    if name == "walk_time":
        x, y = _building(a.from_building_id), _building(a.to_building_id)
        return {"from": x["name"], "to": y["name"], "minutes": round(campus.walk_minutes(x, y))}, {"type": "focus", "id": y["id"]}
    if name == "study_spots":
        spot = _building(a.near_building_id) if a.near_building_id else here
        found = study_spots(spot, a.minute, Scenario(day_type=a.day_type, weekend=a.weekend), a.quiet, a.max_walk_minutes, a.food_within_minutes)
        return {"at": clock(a.minute), "near": spot.get("name", "their position"), "spots": found}, {"type": "places", "places": found, "minute": a.minute}
    if name == "rank_venues":
        rivals = [_building(i) for i in a.competing_building_ids]
        found = rank_venues(a.attendees, a.minute, Scenario(day_type=a.day_type, weekend=a.weekend), rivals)
        return {"venues": found}, {"type": "places", "places": found, "minute": a.minute}
    s = Scenario(**a.model_dump())
    if s.event:
        s.event.venue_id = _building(s.event.venue_id)["id"]
    s.closed_buildings = [_building(x)["id"] for x in s.closed_buildings]
    try:
        r = service.run_dict(s)
    except ValueError as err:
        raise ToolError(str(err)) from err
    return digest(r), {"type": "scenario", "id": r["id"], "scenario": r["scenario"]}


def digest(r: dict) -> dict:
    """What matters in a result, small enough to read."""
    out = {"kind": "forecast, not observed", "headline_numbers": r["kpis"], "notes": r["notes"],
           "bus_lines": [{k: x[k] for k in ("name", "running", "peak_load", "peak_usual", "peak_at", "riders", "riders_usual")} for x in r["routes"]]}
    if r["event"]:
        out |= {"event": r["event"],
                "crowded_paths": [{k: h[k] for k in ("name", "level", "people_per_min", "time", "queue_minutes", "phase")} for h in r["hotspots"][:5]],
                "crowded_roads": r["roads"][:6],
                "parking": [{k: l[k] for k in ("id", "cars", "open", "full_at", "walk_minutes")} for l in r["lots"][:8]],
                "shuttles": [{"name": x["name"], "buses": x["buses"], "before": {k: v for k, v in x["before"].items() if k != "line"},
                              "after": {k: v for k, v in x["after"].items() if k != "line"}} for x in r["shuttles"]]}
    if r["shifts"]:
        out["where_people_move"] = r["shifts"]
    return out


