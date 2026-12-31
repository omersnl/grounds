"""Bake scheduled JPJ forecasts into the server image, away from visitor requests."""
import gzip
import json
import sys
from pathlib import Path

from grounds.baseline import save_day
from grounds.campus import get_campus
from grounds.scenario import JPJ, Scenario, Weather
from grounds.service import Service
from grounds.store import MemoryStore


def scheduled():
    for game in get_campus().jpj["games"]:
        name = game["opponent"] + " at JPJ"
        yield Scenario(title=name, day_type=game["day_type"], weekend=game["weekend"],
                       copeley=game["copeley"], event=dict(name=name, venue_id=JPJ,
                       attendees=game["expected"], start=game["start"], duration=130))


def build(directory, games):
    directory.mkdir(parents=True, exist_ok=True)
    service = Service(MemoryStore(limit=8))
    days = set()
    for game in games:
        # The form defaults to rain/snow beginning two hours before tipoff.
        for kind in ("clear", "rain", "snow"):
            start = 0 if kind == "clear" else ((game.event.start - 120) // 60) * 60
            day = Scenario(day_type=game.day_type, weekend=game.weekend, weather=Weather(kind=kind, start=start))
            if day.key() not in days:
                save_day(directory, day)
                days.add(day.key())
        print("Preparing", game.title, flush=True)
        (directory / service.key(game)).write_bytes(service.run(game))
        advice = service.advice(game)
        (directory / service.key(game, "advice")).write_bytes(advice)
        plan = json.loads(gzip.decompress(advice))["plan"]
        if plan:
            changed = game.model_copy(update={"measures": plan["measures"]})
            (directory / service.key(changed)).write_bytes(service.run(changed))


if __name__ == "__main__":
    build(Path(sys.argv[1]), scheduled())
