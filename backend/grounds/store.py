"""Saved scenario results and questions. Postgres when DATABASE_URL is set, memory otherwise.

Postgres is what lets several API servers share results: whichever one computes a
scenario first saves everyone else the work.
"""
from __future__ import annotations

import json
import os
from collections import OrderedDict
from importlib.resources import files
from threading import Lock
from typing import Protocol


class Store(Protocol):
    def get(self, key: str) -> bytes | None: ...
    def put(self, key: str, scenario: dict, result: bytes) -> None: ...
    def log_question(self, text: str, answered_by: str, tools: list[str], ms: int) -> None: ...
    def ping(self) -> bool: ...


class MemoryStore:
    def __init__(self, limit: int = 200):
        self.items: OrderedDict[str, bytes] = OrderedDict()
        self.questions: list[tuple] = []
        self.limit, self.lock = limit, Lock()

    def get(self, key):
        with self.lock:
            if key in self.items:
                self.items.move_to_end(key)
            return self.items.get(key)

    def put(self, key, scenario, result):
        with self.lock:
            self.items[key] = result
            while len(self.items) > self.limit:
                self.items.popitem(last=False)

    def log_question(self, text, answered_by, tools, ms):
        self.questions = [*self.questions[-499:], (text, answered_by, tools, ms)]

    def ping(self):
        return True


class PostgresStore:
    def __init__(self, url: str):
        from psycopg_pool import ConnectionPool
        self.pool = ConnectionPool(url, min_size=1, max_size=8, timeout=5, open=True)
        with self.pool.connection() as db:
            db.execute("select pg_advisory_xact_lock(7201)")      # several servers may start at once
            db.execute(files("grounds").joinpath("schema.sql").read_text())
            db.execute("delete from scenario_run where last_used < now() - interval '30 days'")

    def get(self, key):
        with self.pool.connection() as db:
            row = db.execute("update scenario_run set hits = hits + 1, last_used = now() where key = %s returning result", (key,)).fetchone()
        return bytes(row[0]) if row else None

    def put(self, key, scenario, result):
        with self.pool.connection() as db:
            db.execute("insert into scenario_run (key, scenario, result) values (%s, %s, %s) on conflict (key) do nothing",
                       (key, json.dumps(scenario), result))

    def log_question(self, text, answered_by, tools, ms):
        with self.pool.connection() as db:
            db.execute("insert into question (text, answered_by, tools, ms) values (%s, %s, %s, %s)", (text, answered_by, tools, ms))

    def ping(self):
        with self.pool.connection() as db:
            return db.execute("select 1").fetchone() == (1,)


def make_store() -> Store:
    url = os.environ.get("DATABASE_URL")
    return PostgresStore(url) if url else MemoryStore(limit=int(os.environ.get("CACHE_ITEMS", "200")))
