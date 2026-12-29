"""Shortest paths. SciPy on a server; in the browser demo, the same search written in JavaScript.

SciPy adds about 15 MB to the browser download and this is the only part of it the model
needs, so web/public/engine/paths.js stands in for it there.
"""
from __future__ import annotations

import sys

import numpy as np

if sys.platform == "emscripten":
    from js import shortestPaths
    from pyodide.ffi import to_js

    def tree(n, tail, head, cost, sources, limit, nearest):
        """Distance to every node and the node before it, from each source (or the nearest one)."""
        order = np.lexsort((head, tail))
        start = np.r_[0, np.cumsum(np.bincount(tail, minlength=n))].astype(np.int32)
        many = np.atleast_1d(sources).astype(np.int32)
        out = shortestPaths(n, to_js(start), to_js(head[order].astype(np.int32)), to_js(cost[order].astype(np.float64)), to_js(many), float(limit), bool(nearest))
        dist, pred = np.asarray(out[0].to_py(), dtype=float), np.asarray(out[1].to_py(), dtype=np.int32)
        if nearest or np.ndim(sources) == 0:
            return dist, pred
        return dist.reshape(len(many), n), pred.reshape(len(many), n)
else:
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import dijkstra

    def tree(n, tail, head, cost, sources, limit, nearest):
        """Distance to every node and the node before it, from each source (or the nearest one)."""
        out = dijkstra(csr_matrix((cost, (tail, head)), shape=(n, n)), indices=sources, return_predecessors=True, limit=limit, min_only=nearest)
        return out[0], out[1]
