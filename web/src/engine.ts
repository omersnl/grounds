import type { EngineState } from "./types";

/** Talks to web/engine/worker.js, which runs the Python simulation in this browser. Only the no-server demo uses it. */
type Wait = { resolve: (v: unknown) => void; reject: (e: Error) => void; progress?: (done: number, note: string) => void };
const waiting = new Map<number, Wait>();
let worker: Worker | undefined, next = 0;
let state: EngineState = { share: 0, ready: false, broken: false };
let tell: (s: EngineState) => void = () => {};
const set = (s: Partial<EngineState>) => { state = { ...state, ...s }; tell(state); };

export function startEngine(onState: (s: EngineState) => void): void {
  tell = onState;
  tell(state);
  if (worker) return;
  worker = new Worker(new URL("./engine/worker.js", document.baseURI), { type: "module" });
  const fail = () => { set({ broken: true }); waiting.forEach((w) => w.reject(new Error("The simulator couldn't start in this browser. The recorded games still work."))); waiting.clear(); };
  worker.onerror = fail;
  worker.onmessage = ({ data: m }) => {
    if (m.type === "loading") return set({ share: m.share });
    if (m.type === "ready") return set({ share: 1, ready: true });
    if (m.type === "broken") { console.error(m.error); return fail(); }
    const w = waiting.get(m.id);
    if (!w) return;
    if (m.type === "progress") return w.progress?.(m.done, m.note);
    waiting.delete(m.id);
    if (m.error) w.reject(new Error(m.error)); else w.resolve(JSON.parse(m.body));
  };
}

export const engineBroken = () => state.broken;

export function engine<T>(name: string, body: unknown, progress?: Wait["progress"]): Promise<T> {
  if (!worker || state.broken) return Promise.reject(new Error("The simulator couldn't start in this browser. The recorded games still work."));
  return new Promise<T>((resolve, reject) => {
    const id = ++next;
    waiting.set(id, { resolve: resolve as Wait["resolve"], reject, progress });
    worker!.postMessage({ id, name, body });
  });
}
