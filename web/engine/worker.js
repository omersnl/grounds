// Runs the project's own Python simulation in the visitor's browser, off the main thread, so the page stays smooth.
import { shortestPaths } from "./paths.js";
import { loadPyodide } from "./pyodide.mjs";

const say = (m) => postMessage(m);
let got = 0, total = 1;
/** Download with real progress. The browser cache makes the second visit quick. */
async function grab(name) {
  const res = await fetch(`./${name}`);
  if (!res.ok) throw new Error(`${name}: ${res.status}`);
  const parts = [], reader = res.body.getReader();
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    parts.push(value); got += value.length;
    say({ type: "loading", share: Math.min(1, got / total) });
  }
  return new Uint8Array(await new Blob(parts).arrayBuffer());
}

let handle;
const ready = (async () => {
  self.shortestPaths = shortestPaths;
  const files = await (await fetch("./manifest.json")).json();
  total = files.reduce((a, f) => a + f.bytes, 0);
  const bodies = new Map(await Promise.all(files.map(async (f) => [f.name, await grab(f.name)])));
  say({ type: "loading", share: 1 });
  // Pyodide fetches its own files, so hand it the copies we already have.
  const web = self.fetch.bind(self);
  self.fetch = (url, opts) => {
    const name = String(url.url ?? url).split("/").at(-1);
    return bodies.has(name) ? Promise.resolve(new Response(bodies.get(name), { headers: { "Content-Type": name.endsWith(".wasm") ? "application/wasm" : "application/octet-stream" } })) : web(url, opts);
  };
  const py = await loadPyodide({ indexURL: new URL("./", self.location.href).href });
  for (const [name, bytes] of bodies) {
    if (name.endsWith(".whl")) py.unpackArchive(bytes, "wheel");
  }
  const sources = JSON.parse(new TextDecoder().decode(bodies.get("model.json")));
  const root = "/home/pyodide/";
  for (const [path, text] of Object.entries(sources)) {
    py.FS.mkdirTree(root + path.split("/").slice(0, -1).join("/"));
    py.FS.writeFile(root + path, text);
  }
  py.FS.writeFile(root + "campus.json", bodies.get("campus.json"));
  py.runPython(`import os, sys; os.environ["GROUNDS_DATA"] = "${root}campus.json"; sys.path.insert(0, "${root}")`);
  handle = py.runPython("import browser; browser.handle");
  say({ type: "ready" });
})();
ready.catch((err) => say({ type: "broken", error: String(err) }));

onmessage = async ({ data: { id, name, body } }) => {
  try {
    await ready;
    const out = handle(name, JSON.stringify(body), (done, note) => say({ type: "progress", id, done, note }));
    say({ type: "answer", id, body: out });
  } catch (err) {
    say({ type: "answer", id, error: String(err).trim().split("\n").at(-1).replace(/^[\w.]+: /, "") });
  }
};
