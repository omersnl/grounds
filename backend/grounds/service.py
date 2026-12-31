"""Run each distinct scenario once, however many people ask for it."""
from __future__ import annotations

import gzip
import hashlib
import json
import os
from collections import deque
from contextlib import contextmanager
from pathlib import Path
from threading import Condition, Lock

from .campus import DATA, get_campus
from .planning import Analysis, analyze
from .scenario import Scenario
from .simulate import recommend, recommendation_steps, simulate
from .store import MemoryStore, Store, make_store

MODEL = "5"                                   # bump when simulation results should change
_data_tag = hashlib.sha256(DATA.read_bytes()).hexdigest()[:6]


class Busy(Exception):
    """Every simulation slot is taken and the wait was too long."""


class UnknownPlace(ValueError):
    pass


class Service:
    def __init__(self, store: Store | None = None):
        self.store = store or make_store()
        self.slots = max(1, int(os.environ.get("SIM_SLOTS", "2")))
        self.queue = deque()
        self.available = Condition()
        self.summaries = MemoryStore(limit=128)
        directory = os.environ.get("GROUNDS_FORECASTS")
        self.baked = {p.name: p for p in Path(directory).iterdir() if p.is_file() and not p.suffix} if directory else {}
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

    def saved(self, key: str) -> bytes | None:
        # Only read filenames indexed at startup, including for user-supplied share IDs.
        path = self.baked.get(key)
        return path.read_bytes() if path else self.store.get(key)

    @contextmanager
    def _slot(self):
        """FIFO per simulation, so a comparison yields to waiting games between trials."""
        ticket = object()
        with self.available:
            self.queue.append(ticket)
            self.available.notify_all()
            if not self.available.wait_for(lambda: self.slots and self.queue[0] is ticket, timeout=20):
                self.queue.remove(ticket)
                self.available.notify_all()
                raise Busy
            self.queue.popleft()
            self.slots -= 1
            self.available.notify_all()
        try:
            yield
        finally:
            with self.available:
                self.slots += 1
                self.available.notify_all()

    def _once(self, key: str, s: Scenario, work, *, summary=False, batch=False) -> bytes:
        lookup = self.summaries.get if summary else self.saved
        target = self.summaries if summary else self.store
        if found := lookup(key):
            return found
        with self.guard:
            lock = self.running.setdefault(key, Lock())
        with lock:
            try:
                if found := lookup(key):
                    return found

                def encode():
                    return gzip.compress(json.dumps(work(), separators=(",", ":")).encode(), 5)

                if batch:  # individual trials acquire their own slots
                    body = encode()
                else:
                    with self._slot():
                        body = encode()
                target.put(key, s.model_dump(), body)
                return body
            finally:
                with self.guard:
                    self.running.pop(key, None)

    def _trial(self, s: Scenario, *, detail=False) -> dict:
        """Reuse small metrics across advice, budget searches and attendance sweeps."""
        assert not detail
        body = self.saved(self.key(s))
        if body:
            r = json.loads(gzip.decompress(body))
            return {"metrics": r["metrics"], "kpis": r["kpis"]}

        def compute():
            r = simulate(s, detail=False)
            return {"metrics": r["metrics"], "kpis": r["kpis"]}
        key = self.key(s, "summary")
        return json.loads(gzip.decompress(self._once(key, s, compute, summary=True)))

    def run(self, s: Scenario) -> bytes:
        self.check(s)
        key = self.key(s)
        return self._once(key, s, lambda: simulate(s) | {"id": key})

    def run_dict(self, s: Scenario) -> dict:
        return json.loads(gzip.decompress(self.run(s)))

    def advice(self, s: Scenario, progress=lambda done, note: None) -> bytes:
        self.check(s)
        return self._once(self.key(s, "advice"), s, lambda: recommend(
            s, self._trial(s), progress, trial=self._trial), batch=True)

    def analysis(self, req: Analysis, progress=lambda done, note: None) -> bytes:
        self.check(req.scenario)
        return self._once(self.key(req.scenario, req.tag()), req.scenario, lambda: analyze(
            req, progress, trial=self._trial), batch=True)

    def advice_updates(self, s: Scenario):
        """Stream completed trials. Identical requests share the per-trial cache."""
        key = self.key(s, "advice")
        if cached := self.saved(key):
            yield {"advice": json.loads(gzip.decompress(cached))}
            return
        for update in recommendation_steps(s, self._trial(s), trial=self._trial):
            if "advice" in update:
                body = gzip.compress(json.dumps(update["advice"], separators=(",", ":")).encode(), 5)
                self.store.put(key, s.model_dump(), body)
            yield update
