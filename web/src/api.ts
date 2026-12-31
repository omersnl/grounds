import { engine, engineBroken } from "./engine";
import { askClaude, briefClaude, hasClaude } from "./sampler";
import { bare } from "./util";
import type { Advice, Answer, Base, Campus, GraphNode, LiveBus, Result, Role, Scenario } from "./types";

/** The demo build has no server. It opens with recorded runs and simulates anything else in the browser. */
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

type Tape = { runs: Record<string, string>; advice: Record<string, Advice>; graph: Record<string, GraphNode>; answers: Record<string, Answer> };
let tape: Promise<Tape> | undefined;
export const recorded = () => (tape ??= send<Tape>("./demo/tape.json"));
type Progress = (done: number, note: string) => void;

export const loadCampus = () => send<Campus>(DEMO ? "./demo/campus.json" : "/api/campus");
export const loadBase = () => send<Base>("./basemap.json");
export const loadNetwork = () => send<number[][]>("./network.json");

export const loadBuses = () => send<{ buses: LiveBus[] }>("/api/buses").then((r) => r.buses);

// Keep recent map frames for toggling a plan and its baseline without a round trip.
const maps = new Map<string, Result>();
export async function runScenario(s: Scenario): Promise<Result> {
  const key = fingerprint(s);
  const hit = maps.get(key);
  if (hit) return { ...hit, scenario: s };
  const result = await loadScenario(s);
  if (maps.size >= 6) maps.delete(maps.keys().next().value!);
  maps.set(key, result);
  return result;
}

async function loadScenario(s: Scenario): Promise<Result> {
  // Results are cached by content, so put this visitor's own title back on.
  if (!DEMO) return { ...(await send<Result>("/api/scenarios", s)), scenario: s };
  const file = (await recorded()).runs[fingerprint(s)];
  return { ...(file ? await send<Result>(`./demo/${file}`) : await engine<Result>("run", { scenario: s })), scenario: s };
}
export async function openScenario(id: string): Promise<Result> {
  const r = await send<Result>(`/api/scenarios/${encodeURIComponent(id)}`);
  return r.timeline ? r : runScenario({ ...r.scenario, copeley: r.scenario.copeley ?? "open" });      // saved by an older version
}
type Option = Advice["options"][number];
type Update = { run: number; note: string } | { option: Option } | { advice: Advice } | { error: string };

export async function getAdvice(s: Scenario, progress?: Progress, onOption?: (o: Option) => void, signal?: AbortSignal): Promise<Advice> {
  if (DEMO) return (await recorded()).advice[fingerprint(s)] ?? engine<Advice>("advice", { scenario: s }, progress);
  if (!signal) return send("/api/advice", s);
  const res = await fetch("/api/advice/stream", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(s), signal,
  });
  if (!res.ok || !res.body) throw new Error("Comparison unavailable");
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let pending = "";
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) throw new Error("Incomplete comparison");
      const lines = (pending + value).split("\n");
      pending = lines.pop()!;
      for (const line of lines) {
        if (!line.startsWith("data: ")) continue;
        const update: Update = JSON.parse(line.slice(6));
        if ("error" in update) throw new Error(update.error);
        if ("advice" in update) return update.advice;
        if ("option" in update) onOption?.(update.option);
        else progress?.(update.run, update.note);
      }
    }
  } finally {
    await reader.cancel().catch(() => {});
  }
}
export async function ask(text: string, minute: number, s: Scenario, near: string | null, role: Role, live: { campus: Campus; signal: AbortSignal; onText: (text: string) => void }): Promise<Answer> {
  const today = { day_type: s.day_type, weekend: s.weekend };
  if (!DEMO) return send("/api/ask", { text, minute: Math.round(minute), ...today, near, role, scenario: s });
  const known = (await recorded()).answers[`${role}|${text}|${fingerprint(bare(s))}`];
  if (hasClaude()) {
    try { return await askClaude({ text, minute, scenario: s, near, role, ...live }); }
    catch (e) { if (!known || live.signal.aborted) throw e; }       // a recorded answer beats an error
  }
  if (known && engineBroken()) return known;
  if (engineBroken()) throw new Error("This preview can only answer the questions suggested below. The public demo answers any question.");
  return engine<Answer>("ask", { text, minute: Math.round(minute), today, near, role, scenario: s });
}
/** Put the plan into words. The simulator supplies every number. */
export async function explain(result: Result, advice: Advice, campus: Campus): Promise<{ answer: string; by: string; model?: string }> {
  if (!DEMO) return send("/api/brief", result.scenario);
  if (hasClaude()) return briefClaude(result, advice, campus);
  const { walk: _w, road_load: _r, agents: _a, occupancy: _o, ...light } = result;
  return engine("brief", { result: light, advice });
}
export async function getGraph(id: string): Promise<GraphNode | null> {
  return DEMO ? ((await recorded()).graph[id] ?? null) : send(`/api/graph/${encodeURIComponent(id)}`);
}

export function analyze<T>(scenario: Scenario, limits?: { budget: number; staff: number; buses: number }, progress?: Progress): Promise<T> {
  const body = { scenario, limits };
  return DEMO ? engine<T>("analysis", body, progress) : send<T>("/api/analysis", body);
}
