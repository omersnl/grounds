import type { Advice, Answer, Base, Campus, GraphNode, LiveBus, Result, Scenario } from "./types";

/** The preview build has no server. It replays responses recorded from the real one. */
export const DEMO = import.meta.env.VITE_DEMO === "1";

async function send<T>(path: string, body?: unknown): Promise<T> {
  const res = await fetch(path, body === undefined ? undefined : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  if (!res.ok) {
    const detail = await res.json().then((d) => d.detail, () => null);
    throw new Error(typeof detail === "string" ? detail : "Something in that request isn't valid. Check the numbers and try again.");
  }
  return res.json();
}

const sorted = (x: unknown): unknown => Array.isArray(x) ? x.map(sorted)
  : x && typeof x === "object" ? Object.fromEntries(Object.entries(x).sort(([a], [b]) => (a < b ? -1 : 1)).map(([k, v]) => [k, sorted(v)])) : x;
/** What makes two scenarios the same run. Names and titles don't count. */
export function fingerprint(s: Scenario): string {
  const { title: _t, event, ...rest } = s;
  const { name: _n, ...bare } = event ?? { name: "" };
  return JSON.stringify(sorted({ ...rest, event: event ? bare : null }));
}

type Tape = { runs: Record<string, string>; advice: Record<string, Advice[]>; asks: Record<string, Answer>; graph: Record<string, GraphNode> };
let tape: Promise<Tape> | undefined;
const recorded = () => (tape ??= send<Tape>("./demo/tape.json"));
const NOT_RECORDED = "This preview only replays recorded runs. Start the full app to simulate your own.";

export const loadCampus = () => send<Campus>(DEMO ? "./demo/campus.json" : "/api/campus");
export const loadBase = () => send<Base>("./basemap.json");
export const loadNetwork = () => send<number[][]>("./network.json");

export const loadBuses = () => send<{ buses: LiveBus[] }>("/api/buses").then((r) => r.buses);

export async function runScenario(s: Scenario): Promise<Result> {
  // Results are cached by content, so put this visitor's own title back on.
  if (!DEMO) return { ...(await send<Result>("/api/scenarios", s)), scenario: s };
  const file = (await recorded()).runs[fingerprint(s)];
  if (!file) throw new Error(NOT_RECORDED);
  return { ...(await send<Result>(`./demo/${file}`)), scenario: s };
}
export async function openScenario(id: string): Promise<Result> {
  return send(DEMO ? `./demo/${id}.json` : `/api/scenarios/${encodeURIComponent(id)}`);
}
export async function getAdvice(s: Scenario): Promise<Advice[]> {
  return DEMO ? ((await recorded()).advice[fingerprint(s)] ?? []) : send("/api/advice", s);
}
export async function ask(text: string, minute: number, s: Scenario, near: string | null): Promise<Answer> {
  if (!DEMO) return send("/api/ask", { text, minute: Math.round(minute), day_type: s.day_type, weekend: s.weekend, near });
  const hit = (await recorded()).asks[text.trim()];
  if (!hit) throw new Error("This preview only has answers to the suggested questions. Start the full app to ask your own.");
  return hit;
}
export async function getGraph(id: string): Promise<GraphNode | null> {
  return DEMO ? ((await recorded()).graph[id] ?? null) : send(`/api/graph/${encodeURIComponent(id)}`);
}
