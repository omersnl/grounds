import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { DEMO, ask, explain, fingerprint, getAdvice, loadBase, loadBuses, loadCampus, loadNetwork, openScenario, runScenario } from "./api";
import CampusMap, { type Layers, type Target } from "./CampusMap";
import Editor from "./Editor";
import GameForm from "./GameForm";
import { startEngine } from "./engine";
import Inspector from "./Inspector";
import Plan from "./Plan";
import Results from "./Results";
import Timeline from "./Timeline";
import type { Advice, Base, Campus, EngineState, LiveBus, Place, Result, Scenario } from "./types";
import { JPJ, PLAIN, PRESETS, QUESTIONS, bare, fromGame, nextGame, sameScenario } from "./util";

const LAYERS: [keyof Layers, string][] = [["buildings", "Building fullness"], ["walking", "People walking"], ["traffic", "Traffic"], ["parking", "Parking"], ["buses", "Bus lines"],
  // The demo has no server to ask.
  ...(DEMO ? [] : [["live", "Buses right now"] as [keyof Layers, string]])];

/** Keep a readable name when a question changed the game on screen. */
const titled = (s: Scenario) => s.event?.venue_id !== JPJ ? s.title : s.event.name === "Event" ? "Your game at JPJ" : s.event.name;

export default function App() {
  const [data, setData] = useState<{ campus: Campus; base: Base; network: number[][] } | null>(null);
  const [result, setResult] = useState<Result | null>(null);
  const [advice, setAdvice] = useState<{ for: string; found: Advice | null; failed?: boolean } | null>(null);
  const [progress, setProgress] = useState<{ done: number; note: string } | null>(null);
  const [brief, setBrief] = useState<{ text: string; by: string } | null>(null);
  const [writing, setWriting] = useState(false);
  const [sim, setSim] = useState<EngineState>({ share: 0, ready: false, broken: false });
  const [minute, setMinute] = useState(840);
  const [playing, setPlaying] = useState(false);
  const [busy, setBusy] = useState<string | null>("Loading Grounds");
  const [error, setError] = useState<string | null>(null);
  const [reply, setReply] = useState<{ text: string; by: string } | null>(null);
  const [question, setQuestion] = useState("");
  const [places, setPlaces] = useState<Place[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [target, setTarget] = useState<Target | null>(null);
  const [editing, setEditing] = useState(false);
  const [layers, setLayers] = useState<Layers>({ buildings: true, walking: true, traffic: false, buses: false, parking: false, live: false });
  const [liveBuses, setLiveBuses] = useState<LiveBus[] | null>([]);      // null when the tracker is down
  const planned = useRef("");                              // which game the plan on screen is for
  const turn = useRef(0);                                  // ignore answers to questions we've moved on from

  const fly = useCallback((p: { lon: number; lat: number }, zoom?: number) => setTarget({ lon: p.lon, lat: p.lat, zoom, at: Date.now() }), []);

  const show = useCallback((r: Result, campus: Campus) => {
    setResult(r);
    setPlaces([]);
    const e = r.scenario.event;
    if (e) {
      const v = campus.buildings.find((b) => b.id === e.venue_id)!;
      setMinute(e.attendees >= 2500 && r.hotspots[0] ? r.hotspots[0].minute : e.start - 45);      // open on the worst moment
      setLayers((l) => ({ ...l, walking: true, parking: e.attendees >= 2500, traffic: e.attendees >= 2500 }));
      fly(v, e.attendees > 2500 ? 15.1 : 16);
      // The plan belongs to the game without any measures, so trying one out doesn't start the search again.
      const base = bare(r.scenario), key = fingerprint(base);
      if (e.attendees >= 2500 && planned.current !== key) {
        planned.current = key;
        setAdvice({ for: key, found: null }); setProgress(null); setBrief(null); setWriting(false);
        const mine = () => planned.current === key;
        getAdvice(base, (done, note) => mine() && setProgress({ done, note })).then((found) => mine() && setAdvice({ for: key, found }), () => mine() && setAdvice({ for: key, found: null, failed: true }));
      }
    } else if (r.scenario.closed_buildings.length) {
      fly(campus.buildings.find((b) => b.id === r.scenario.closed_buildings[0])!, 15.8);
      setMinute(1260);
    } else if (r.scenario.suspended_routes.length) setLayers((l) => ({ ...l, buses: true }));
    if (!DEMO) history.replaceState(null, "", sameScenario(r.scenario, PLAIN) ? location.pathname : `?s=${r.id}`);
  }, [fly]);

  const work = useCallback(async (label: string, job: () => Promise<void>) => {
    turn.current++;
    setBusy(label); setError(null); setPlaying(false);
    const mine = turn.current;
    try { await job(); } catch (e) { if (mine === turn.current) setError(e instanceof Error ? e.message : "That didn't work. Try again."); }
    if (mine === turn.current) setBusy(null);
  }, []);

  useEffect(() => {
    work("Loading Grounds", async () => {
      const [campus, base, network] = await Promise.all([loadCampus(), loadBase(), loadNetwork()]);
      const shared = DEMO ? null : new URLSearchParams(location.search).get("s");
      const first = shared ? await openScenario(shared).catch(() => runScenario(fromGame(nextGame(campus.games)))) : await runScenario(fromGame(nextGame(campus.games)));
      setData({ campus, base, network });
      show(first, campus);
      if (DEMO) startEngine(setSim);                       // after the first picture, so it never holds that up
    });
  }, [work, show]);

  const run = useCallback((s: Scenario) => work(s.event ? "Simulating the crowd" : "Working it out", async () => {
    const mine = turn.current;
    const r = await runScenario(s);
    if (mine === turn.current && data) { show(r, data.campus); setEditing(false); }
  }), [work, show, data]);

  const submit = (text: string) => {
    if (!text.trim() || !data || !result) return;
    setReply(null);
    work("Thinking it through", async () => {
      const mine = turn.current;
      const a = await ask(text, minute, result.scenario, selected);
      if (mine !== turn.current) return;
      const scenario = a.actions.filter((x) => x.type === "scenario").at(-1);
      if (scenario) show({ ...(DEMO ? await runScenario(scenario.scenario) : await openScenario(scenario.id)), scenario: { ...scenario.scenario, title: titled(scenario.scenario) } }, data.campus);
      setReply({ text: a.answer, by: a.by });
      const last = a.actions.at(-1);
      if (last?.type === "places" && last.places.length) { setPlaces(last.places); setMinute(last.minute); fly(last.places[0], 15.6); }
      if (last?.type === "focus") {
        setSelected(last.id);
        if (last.minute !== undefined) setMinute(Math.max(360, last.minute));
        const b = data.campus.buildings.find((x) => x.id === last.id);
        if (b) fly(b, 16.2);
      }
    });
  };

  const onExplain = () => {
    if (!advice?.found || !result) return;
    const key = planned.current, mine = () => planned.current === key;
    setWriting(true); setBrief(null);
    (async () => {
      const base = result.scenario.measures.length ? await runScenario(bare(result.scenario)) : result;
      const b = await explain(base, advice.found!);
      if (mine()) setBrief({ text: b.answer, by: b.by });
    })().catch((e) => mine() && setError(e instanceof Error ? e.message : "That didn't work. Try again.")).finally(() => mine() && setWriting(false));
  };

  useEffect(() => {
    if (!playing) return;
    let last = performance.now(), id = 0;
    const tick = (now: number) => {
      const dt = Math.min(100, now - last);
      last = now;
      setMinute((m) => { const next = m + (dt / 1000) * 5; if (next >= 1555) setPlaying(false); return Math.min(1555, next); });
      id = requestAnimationFrame(tick);
    };
    id = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(id);
  }, [playing]);

  useEffect(() => {
    if (!layers.live) return;
    let on = true;
    const poll = () => { if (!document.hidden) loadBuses().then((b) => on && setLiveBuses(b), () => on && setLiveBuses(null)); };
    poll();
    const id = setInterval(poll, 10_000);
    return () => { on = false; clearInterval(id); };
  }, [layers.live]);

  // On a phone the results sit below the fold, so bring them up when they change.
  const first = useRef(true);
  useEffect(() => {
    if (!result) return;
    if (!first.current && matchMedia("(max-width: 820px)").matches) document.querySelector(".results")?.scrollIntoView({ block: "start" });
    first.current = false;
  }, [result]);

  const building = useMemo(() => data?.campus.buildings.find((b) => b.id === selected) ?? null, [data, selected]);

  if (!data || !result) return <div className="splash"><h1>Grounds</h1><p role="status">{error ?? "Loading the campus…"}</p></div>;
  const askBox = <>
        <form className="ask" onSubmit={(e) => { e.preventDefault(); submit(question); }}>
          <label htmlFor="ask">Ask about this game, or anything on Grounds</label>
          <textarea id="ask" rows={2} maxLength={500} value={question} placeholder="What if 9,000 people come?" onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submit(question); } }} />
          <button className="primary" disabled={!!busy || !question.trim()}>Ask</button>
        </form>
        {reply ? (
          <div className="reply" aria-live="polite"><p>{reply.text}</p>{reply.by && <p className="note">{reply.by === "claude" ? "Answered by AI, using the simulator for every number." : "Answered by the app's built-in rules."}</p>}
            {places.length > 0 && <ol>{places.map((p) => <li key={p.id}><button className="link" onClick={() => { fly(p, 16.4); setSelected(p.id); }}>{p.name}</button> <span>{p.note}</span></li>)}</ol>}
            <button className="link" onClick={() => { setReply(null); setPlaces([]); }}>Clear answer</button></div>
        ) : (
          <ul className="tries">{QUESTIONS.map((q) => <li key={q}><button className="link" title={q} disabled={!!busy} onClick={() => { setQuestion(q); submit(q); }}>{q}</button></li>)}</ul>
        )}
  </>;
  return (
    <div className="app">
      <div className="map" aria-label="3D map of the University of Virginia">
        <CampusMap {...data} result={result} minute={minute} layers={layers} selected={selected} target={target} places={places} hotspots={result.hotspots} liveBuses={liveBuses ?? []} onPick={setSelected} />
      </div>
      <aside className="panel">
        <header>
          <h1>Grounds</h1>
          <p>Pick a UVA basketball game. See where parking, traffic and crowds jam up, and what would help.</p>
        </header>
        <GameForm games={data.campus.games} shown={result.scenario} busy={!!busy} onRun={(s) => { setReply(null); run(s); }} />
        {DEMO && !sim.ready && <p className="note" role="status">{sim.broken ? "The simulator isn't running here, so only the scheduled games work." : sim.share < 1 ? `Scheduled games are ready. Loading the simulator so you can change them: ${Math.round(sim.share * 100)}%` : "Scheduled games are ready. Starting the simulator…"}</p>}
        {error && <p className="error" role="alert">{error}</p>}
        {editing ? <Editor campus={data.campus} start={result.scenario} busy={!!busy} onRun={run} onCancel={() => setEditing(false)} />
          : <Results campus={data.campus} result={result} busy={!!busy} onTime={(m) => { setPlaying(false); setMinute(m); }}
              plan={<Plan result={result} advice={advice?.found ?? null} waiting={!!advice?.failed} progress={progress} busy={!!busy} brief={brief} writing={writing} onRun={run} onExplain={onExplain} />} askBox={askBox} onEdit={() => setEditing(true)} onRun={run}
              onSpot={(h) => { setMinute(h.minute); setPlaying(false); fly(h, 16.8); }} />}
        <details className="more"><summary>Other things to simulate</summary>
          <div className="presets" role="group" aria-label="Ready-made scenarios">
            {PRESETS.map((p) => <button key={p.label} disabled={!!busy} aria-pressed={sameScenario(p.scenario, result.scenario)} onClick={() => { setReply(null); run(p.scenario); }}>{p.label}</button>)}
          </div>
          <button disabled={!!busy} onClick={() => setEditing(true)}>Build your own scenario</button>
        </details>
        <footer>
          <p>An independent student project, not run by or affiliated with UVA. Crowd numbers are model estimates, never live counts.</p>
          <p>Map data © Overture Maps Foundation and OpenStreetMap contributors.</p>
        </footer>
      </aside>
      <div className="layers" role="group" aria-label="Map layers">
        {LAYERS.map(([k, label]) => <label key={k}><input type="checkbox" checked={layers[k]} disabled={k === "traffic" && !result.road_load} onChange={(e) => setLayers({ ...layers, [k]: e.target.checked })} />{label}{k !== "buses" && k !== "live" && <i className={`key ${k}`} title="Paler is less, stronger is more" />}</label>)}
        {layers.live && <p role="status">{liveBuses ? `${liveBuses.length} buses, live from UVA's bus tracker. They stay at the present moment while the rest of the map is a forecast.` : "UVA's bus tracker isn't answering right now."}</p>}
      </div>
      {building && <Inspector building={building} index={data.campus.buildings.indexOf(building)} result={result} minute={minute} onClose={() => setSelected(null)}
        onGo={(n) => { if (n.lon && n.lat) fly({ lon: n.lon, lat: n.lat }, 16.5); if (n.type === "Building") setSelected(n.id); }} />}
      <Timeline result={result} minute={minute} playing={playing} onMinute={(m) => { setPlaying(false); setMinute(m); }} onPlay={() => { if (minute >= 1550) setMinute(360); setPlaying(!playing); }} />
      {busy && <p className="busy" role="status">{busy}…</p>}
    </div>
  );
}
