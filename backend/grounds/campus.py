"""The campus itself: buildings, paths, roads, stops and lots, loaded once per process.

This data only changes when the pipeline runs, so it ships as a versioned file and
lives in memory. Things that change while the app runs live in the database
(see store.py).
"""
from __future__ import annotations

import json
import math
import os
from functools import cached_property, lru_cache
from pathlib import Path

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree

DATA = Path(os.environ.get("GROUNDS_DATA", Path(__file__).resolve().parents[2] / "data/campus/campus.json"))
MX = 111_320 * math.cos(math.radians(38.036))
MY = 110_990
WALK_M_PER_MIN = 80.0   # 1.33 m/s, a normal adult walking pace


class Network:
    """One travel mode's graph as flat arrays, so shortest paths run in milliseconds."""

    def __init__(self, n_nodes: int, tail, head, minutes, edge_ids):
        self.n = n_nodes
        # Where two edges join the same pair of nodes, keep the quicker one.
        order = np.lexsort((minutes, head, tail))
        tail, head, minutes, edge_ids = tail[order], head[order], minutes[order], edge_ids[order]
        first = np.r_[True, (tail[1:] != tail[:-1]) | (head[1:] != head[:-1])]
        self.tail, self.head = tail[first], head[first]
        self.minutes, self.edge_ids = minutes[first], edge_ids[first]
        self.keys = self.tail.astype(np.int64) * n_nodes + self.head

    def tree(self, sources, edge_cost=None, limit=np.inf, nearest=False, reverse=False):
        """Shortest-path tree. `edge_cost` overrides minutes, indexed by campus edge id."""
        cost = self.minutes if edge_cost is None else edge_cost[self.edge_ids]
        a, b = (self.head, self.tail) if reverse else (self.tail, self.head)
        graph = csr_matrix((np.maximum(cost, 1e-4), (a, b)), shape=(self.n, self.n))
        out = dijkstra(graph, indices=sources, return_predecessors=True, limit=limit, min_only=nearest)
        return out[0], out[1]

    def edges_between(self, a, b):
        """Campus edge id for each a->b hop."""
        return self.edge_ids[np.searchsorted(self.keys, np.asarray(a, dtype=np.int64) * self.n + b)]


def path_to_source(pred: np.ndarray, node: int) -> list[int]:
    """Nodes from `node` back to the root of a shortest-path tree."""
    out = [int(node)]
    while pred[out[-1]] >= 0:
        out.append(int(pred[out[-1]]))
    return out


class Campus:
    def __init__(self, raw: dict):
        self.source = raw["source"]
        self.buildings, self.parking = raw["buildings"], raw["parking"]
        self.stops, self.routes, self.food = raw["stops"], raw["routes"], raw["food"]
        self.gateways, self.edges = raw["gateways"], raw["edges"]
        self.nodes = np.array(raw["nodes"])
        self.xy = self.nodes * [MX, MY]
        self.building = {b["id"]: b for b in self.buildings}
        self.stop = {s["id"]: s for s in self.stops}
        self.route = {r["id"]: r for r in self.routes}
        self.lot = {p["id"]: p for p in self.parking}
        self.width = np.array([e["width"] for e in self.edges])
        self.road_cap = np.array([e["cap"] for e in self.edges], dtype=float)
        length = np.array([e["len"] for e in self.edges])
        a = np.array([e["a"] for e in self.edges])
        b = np.array([e["b"] for e in self.edges])
        walk = np.array([e["walk"] for e in self.edges])
        drive = np.array([e["drive"] for e in self.edges])
        two_way = drive & ~np.array([e["oneway"] for e in self.edges])
        ids = np.arange(len(self.edges))
        slow = np.where([e["cls"] == "steps" for e in self.edges], 1.5, 1.0)
        self.walk_min = length / WALK_M_PER_MIN * slow
        self.drive_min = length / (np.maximum([e["kmh"] for e in self.edges], 1) * 1000 / 60) * 1.25
        both = lambda m: (np.r_[a[m], b[m]], np.r_[b[m], a[m]])
        t, h = both(walk)
        self.walk = Network(len(self.nodes), t, h, np.tile(self.walk_min[walk], 2), np.tile(ids[walk], 2))
        self.drive = Network(
            len(self.nodes), np.r_[a[drive], b[two_way]], np.r_[b[drive], a[two_way]],
            np.r_[self.drive_min[drive], self.drive_min[two_way]], np.r_[ids[drive], ids[two_way]])
        # Snap only to nodes that are well connected for that mode.
        self._walk_nodes = np.unique(t)
        root = self.nearest_raw(self.gateways[0], np.unique(self.drive.tail))
        reach = np.isfinite(self.drive.tree(root)[0]) & np.isfinite(self.drive.tree(root, reverse=True)[0])
        self._drive_nodes = np.flatnonzero(reach)
        self._walk_tree = cKDTree(self.xy[self._walk_nodes])
        self._drive_tree = cKDTree(self.xy[self._drive_nodes])

    def nearest_raw(self, place: dict, nodes: np.ndarray) -> int:
        d = np.hypot(*(self.xy[nodes] - [place["lon"] * MX, place["lat"] * MY]).T)
        return int(nodes[d.argmin()])

    def walk_node(self, place: dict) -> int:
        return int(self._walk_nodes[self._walk_tree.query([place["lon"] * MX, place["lat"] * MY])[1]])

    def drive_node(self, place: dict) -> int:
        return int(self._drive_nodes[self._drive_tree.query([place["lon"] * MX, place["lat"] * MY])[1]])

    def gates(self, venue: dict) -> list[int]:
        """Entrances: the nearest path node on each side of a building."""
        r = max(15.0, math.sqrt(venue["area"]) * 0.6)
        pts = [{"lon": venue["lon"] + dx * r / MX, "lat": venue["lat"] + dy * r / MY}
               for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))]
        return sorted({self.walk_node(p) for p in pts})

    @cached_property
    def zone_nodes(self) -> np.ndarray:
        return np.array([self.walk_node(b) for b in self.buildings])

    @cached_property
    def zone_trees(self):
        """Walking minutes and predecessors from every building."""
        return self.walk.tree(self.zone_nodes)

    @cached_property
    def stop_minutes(self) -> np.ndarray:
        """Walking minutes from every stop to every building."""
        return self.walk.tree([self.walk_node(s) for s in self.stops])[0][:, self.zone_nodes]

    @cached_property
    def route_shapes(self) -> dict[str, dict]:
        """Bus paths along real roads between consecutive stops, with cumulative minutes."""
        shapes = {}
        for r in self.routes:
            nodes = [self.drive_node(self.stop[s]) for s in r["stops"]]
            edges, minutes = [], [0.0]
            for u, v in zip(nodes, nodes[1:]):
                dist, pred = self.drive.tree(u)
                hop = path_to_source(pred, v)[::-1]
                edges += [int(e) for e in self.drive.edges_between(hop[:-1], hop[1:])] if len(hop) > 1 else []
                minutes.append(minutes[-1] + float(dist[v]) * 1.3 + 0.5)   # slower than a car, plus dwell
            shapes[r["id"]] = {"edges": edges, "minutes": np.array(minutes)}
        return shapes

    def walk_minutes(self, a: dict, b: dict) -> float:
        return float(self.walk.tree(self.walk_node(a))[0][self.walk_node(b)])

    def find(self, text: str) -> dict | None:
        """Look a building up by id, name or nickname."""
        q = text.strip().lower().removeprefix("the ")
        best = None
        for b in self.buildings:
            for name in (b["id"], b["name"], *b["aliases"]):
                n = name.lower().removeprefix("the ")
                score = 3 if n == q else 2 if n.startswith(q) else 1 if q in n else 0
                if len(q) < 3 and score < 3:
                    score = 0
                key = (score, b["kind"] != "apartment", -len(n))
                if score and (best is None or key > best[0]):
                    best = (key, b)
        return best[1] if best else None


@lru_cache(maxsize=1)
def get_campus() -> Campus:
    return Campus(json.loads(DATA.read_text()))
