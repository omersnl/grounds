"""Where UVA's buses are right now. The only observed, live data in Grounds.

It comes from the public feed behind UVA's own bus tracker. However many people are
watching, we ask that feed at most once every ten seconds.
"""
from __future__ import annotations

import logging
import time
from threading import Lock

import httpx

from .campus import get_campus

FEED = "https://uva.transloc.com/Services/JSONPRelay.svc/GetMapVehiclePoints"
FRESH = 10                                  # seconds
log = logging.getLogger("grounds")


class Offline(Exception):
    """The bus tracker did not answer."""


class LiveBuses:
    def __init__(self, fetch=None):
        self.fetch = fetch or (lambda: httpx.get(FEED, timeout=6).raise_for_status().json())
        self.lock, self.at, self.buses = Lock(), -1e9, None

    def get(self) -> list[dict]:
        with self.lock:
            if time.monotonic() - self.at > FRESH:
                self.at = time.monotonic()  # also spaces out retries while the feed is down
                try:
                    self.buses = tidy(self.fetch())
                except (httpx.HTTPError, ValueError, KeyError, TypeError) as err:
                    log.warning("bus tracker: %s", type(err).__name__)
                    self.buses = None
            if self.buses is None:
                raise Offline
            return self.buses


def tidy(rows: list[dict]) -> list[dict]:
    line = {n: r["id"] for r in get_campus().routes for n in r["transloc"]}
    return [{"id": v["VehicleID"], "route": line.get(v["RouteID"]), "lon": round(v["Longitude"], 5), "lat": round(v["Latitude"], 5),
             "mph": round(v["GroundSpeed"]), "seconds_old": v["Seconds"]} for v in rows if v["Seconds"] < 300]
