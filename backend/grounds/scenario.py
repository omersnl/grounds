"""What a person can ask the simulator. One schema shared by the UI, the API and the AI."""
from __future__ import annotations

import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

DayType = Literal["academic", "exam", "recess"]
Measure = Literal["extra_shuttles", "open_streets", "open_lots", "stagger_exit"]

MEASURES: dict[str, str] = {
    "extra_shuttles": "Double the park-and-ride shuttles",
    "open_streets": "Close the streets beside the venue to cars and give them to walkers",
    "open_lots": "Open the campus lots that normally stay closed on event days",
    "stagger_exit": "Hold part of the crowd with a 30 minute post-event program",
}


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Weather(Strict):
    kind: Literal["clear", "rain", "snow"] = "clear"
    start: int = Field(0, ge=0, le=1560, description="Minutes after midnight when it begins")
    end: int = Field(1560, ge=0, le=1560)


class Event(Strict):
    venue_id: str = Field(max_length=80, description="Building id where the event happens")
    name: str = Field("Event", max_length=80)
    attendees: int = Field(ge=10, le=70_000)
    start: int = Field(ge=420, le=1380, description="Start time in minutes after midnight")
    duration: int = Field(120, ge=30, le=360, description="Length in minutes")


class Scenario(Strict):
    title: str = Field("Untitled scenario", max_length=120)
    day_type: DayType = "academic"
    weekend: bool = False
    weather: Weather = Weather()
    event: Event | None = None
    closed_buildings: list[str] = Field(default_factory=list, max_length=10)
    suspended_routes: list[str] = Field(default_factory=list, max_length=6)
    measures: list[Measure] = Field(default_factory=list, max_length=4)

    @model_validator(mode="after")
    def tidy(self):
        self.closed_buildings = sorted(set(self.closed_buildings))
        self.suspended_routes = sorted(set(self.suspended_routes))
        self.measures = sorted(set(self.measures))
        return self

    def key(self) -> str:
        """Same inputs, same key, whatever the title. This is what makes caching safe."""
        body = self.model_dump(exclude={"title"})
        if body["event"]:
            body["event"].pop("name")
        return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:16]


def clock(minute: float) -> str:
    m = int(round(minute)) % 1440
    return f"{(m // 60 + 11) % 12 + 1}:{m % 60:02d} {'AM' if m < 720 else 'PM'}"
