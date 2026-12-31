"""Run each distinct scenario once, however many people ask for it."""
from __future__ import annotations

import gzip
import hashlib
import json
import os
from threading import BoundedSemaphore, Lock

from .campus import DATA, get_campus
from .planning import Analysis, analyze
from .scenario import Scenario
from .simulate import recommend, simulate
from .store import Store, make_store

MODEL = "5"                                   # bump when simulation results should change
_data_tag = hashlib.sha256(DATA.read_bytes()).hexdigest()[:6]


class Busy(Exception):
    """Every simulation slot is taken and the wait was too long."""


class UnknownPlace(ValueError):
    pass


class Service:
    def __init__(self, store: Store | None = None):
        self.store = store or make_store()
        self.slots = BoundedSemaphore(int(os.environ.get("SIM_SLOTS", "2")))
        self.running: dict[str, Lock] = {}
        self.guard = Lock()

    @staticmethod
    def key(s: Scenario, kind: str = "run") -> str:
        return f"{MODEL}{_data_tag}-{s.key()}" + ("" if kind == "run" else f"-{kind}")

    def check(self, s: Scenario) -> None:
        campus = get_campus()
        for b in [*s.closed_buildings, *([s.event.venue_id] if s.event else [])]:
            if b not in campus.building:
                raise UnknownPlace(f"No building called {b!r}")
        for r in s.suspended_routes:
            if r not in campus.route:
                raise UnknownPlace(f"No bus route called {r!r}")
        if s.event and s.event.venue_id in s.closed_buildings:
            raise UnknownPlace("The event is in a building you closed")

    def _once(self, key: str, s: Scenario, work) -> bytes:
        found = self.store.get(key)
        if found:
            return found
        with self.guard:
            lock = self.running.setdefault(key, Lock())
        with lock:                             # a second identical request waits here, then hits the store
            try:
                found = self.store.get(key)
                if found:
                    return found
                if not self.slots.acquire(timeout=20):
                    raise Busy
                try:
                    body = gzip.compress(json.dumps(work(), separators=(",", ":")).encode(), 5)
                finally:
                    self.slots.release()
                self.store.put(key, s.model_dump(), body)
                return body
            finally:
                with self.guard:
                    self.running.pop(key, None)

    def run(self, s: Scenario) -> bytes:
        self.check(s)
        key = self.key(s)
        return self._once(key, s, lambda: simulate(s) | {"id": key})

    def run_dict(self, s: Scenario) -> dict:
        return json.loads(gzip.decompress(self.run(s)))

    def advice(self, s: Scenario) -> bytes:
        self.check(s)
        return self._once(self.key(s, "advice"), s, lambda: recommend(s, simulate(s, detail=False)))

    def analysis(self, req: Analysis, progress=lambda done, note: None) -> bytes:
        self.check(req.scenario)
        return self._once(self.key(req.scenario, req.tag()), req.scenario, lambda: analyze(req, progress))
