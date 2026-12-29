// Dijkstra over a road or path network. Stands in for scipy.sparse.csgraph.dijkstra, see backend/grounds/paths.py.
// `start` and `to` are the usual compressed rows: the edges leaving node i are start[i] to start[i + 1].
export function shortestPaths(n, start, to, cost, sources, limit, nearest) {
  const trees = nearest ? 1 : sources.length;
  const dist = new Float64Array(trees * n).fill(Infinity), pred = new Int32Array(trees * n).fill(-9999);
  const heap = new Int32Array(to.length + sources.length + 1), key = new Float64Array(heap.length);
  let size = 0;
  const push = (k, v) => {
    let i = size++;
    while (i > 0) {
      const up = (i - 1) >> 1;
      if (key[up] <= k) break;
      key[i] = key[up]; heap[i] = heap[up]; i = up;
    }
    key[i] = k; heap[i] = v;
  };
  const pop = () => {                                        // drops the smallest, which the caller has already read
    const k = key[--size], v = heap[size];
    let i = 0;
    for (;;) {
      let c = 2 * i + 1;
      if (c >= size) break;
      if (c + 1 < size && key[c + 1] < key[c]) c++;
      if (key[c] >= k) break;
      key[i] = key[c]; heap[i] = heap[c]; i = c;
    }
    key[i] = k; heap[i] = v;
  };
  for (let t = 0; t < trees; t++) {
    const base = t * n;
    size = 0;
    for (const s of nearest ? sources : [sources[t]]) { dist[base + s] = 0; push(0, s); }
    while (size) {
      const d = key[0], v = heap[0];
      pop();
      if (d > dist[base + v]) continue;                      // a shorter way here was already found
      for (let e = start[v]; e < start[v + 1]; e++) {
        const next = d + cost[e], w = base + to[e];
        if (next < dist[w] && next <= limit) { dist[w] = next; pred[w] = v; push(next, to[e]); }
      }
    }
  }
  return [dist, pred];
}
