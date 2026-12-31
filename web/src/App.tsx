import Planning from "./Planning";
import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { DEMO, ask, explain, fingerprint, getAdvice, loadBase, loadBuses, loadCampus, loadNetwork, openScenario, runScenario } from "./api";
import Answer from "./Answer";
import MapView, { type Target, type View } from "./CampusMap";
import Editor from "./Editor";
import GameForm from "./GameForm";
import { startEngine } from "./engine";
import Inspector from "./Inspector";
import { findClaude, hasClaude } from "./sampler";
import Results from "./Results";
import Timeline, { span } from "./Timeline";
import type { Advice, Base, Campus, EngineState, LiveBus, Place, Result, Role, Scenario } from "./types";
import { JPJ, PLAIN, PRESETS, QUESTIONS, bare, clock, fromGame, modelName, nextGame, sameScenario, the } from "./util";

const CampusMap = memo(MapView);
const NO_BUSES: LiveBus[] = [];

const VIEWS: Record<View, { label: string; key?: string[] }> = {
  change: { label: "Changes", key: ["Better", "Worse"] },
  walking: { label: "Walking", key: ["Easy", "Busy", "Packed"] }, driving: { label: "Driving", key: ["Moving", "Slow", "Backed up"] },
  parking: { label: "Parking", key: ["Space left", "Filling up", "Full"] }, buildings: { label: "Buildings" }, buses: { label: "Buses" },
};
const viewsFor = (r: Result): View[] => r.scenario.event && r.scenario.event.attendees >= 2500 ? [...(r.scenario.measures.length ? ["change" as View] : []), "driving", "walking", "parking"] : ["buildings", "walking", "buses"];
/** The moment worth looking at in each view. */
function peak(r: Result, v: View): number | undefined {
  if (v === "walking") return r.hotspots[0]?.minute;
  if (v === "driving") return r.roads[0]?.minute;
  if (v === "parking" && r.scenario.event) return r.scenario.event.start - 30;
}
/** What the map is showing, in one sentence. */
function caption(r: Result, v: View): string {
  if (v === "change") return "Compared with changing nothing. Green gets better, red gets worse.";
  const spot = r.hotspots[0], road = r.roads[0], full = r.lots.filter((l) => l.full_at);
  if (v === "walking") return spot ? `Worst at ${spot.time} on ${the(spot.name)}: about ${spot.people_per_min} people a minute.` : "Paths stay easy to walk all day.";
  if (v === "driving") { const load = road ? Math.max(road.peak_in, road.peak_out) : 0; return load > 1 ? `Worst at ${road.time} on ${road.name}, with ${load >= 1.95 ? `${load.toFixed(1)} times the` : `${Math.round((load - 1) * 100)}% more`} cars ${load >= 1.95 ? "" : "than "}it can handle.` : "Roads keep moving."; }
  if (v === "parking") return full.length ? `${full.length} lots fill up. At ${clock(r.scenario.event!.start - 30)}, 30 minutes before the start, most fans have parked.` : "No lot fills up.";
  return v === "buildings" ? "Darker blue means fuller. Click a building for details." : DEMO ? "The bus lines running at this hour." : "Bus lines, with dots for where UVA's buses are right now.";
}

/** Keep a readable name when a question changed the game on screen. */
const titled = (s: Scenario) => s.event?.venue_id !== JPJ ? s.title : s.event.name === "Event" ? "Your game at JPJ" : s.event.name;

export default function App() {
  const [data, setData] = useState<{ campus: Campus; base: Base; network: number[][] } | null>(null);
  const [result, setResult] = useState<Result | null>(null);
  const [before, setBefore] = useState<Result | null>(null);      // the same game with nothing changed
  const [advice, setAdvice] = useState<{ for: string; found: Advice | null; failed?: boolean } | null>(null);
  const [briefing, setBriefing] = useState<string | null>(null);
  const [progress, setProgress] = useState<{ done: number; note: string } | null>(null);
  const [sim, setSim] = useState<EngineState>({ share: 0, ready: false, broken: false });
  const [minute, setMinute] = useState(840);
  const [playing, setPlaying] = useState(false);
  const [busy, setBusy] = useState<string | null>("Loading Grounds");
  const [error, setError] = useState<string | null>(null);
  const [reply, setReply] = useState<{ text: string; by: string; model?: string } | null>(null);
  const [ai, setAi] = useState(false);                     // the viewer's own Claude can answer, see sampler.ts
  const [draft, setDraft] = useState<string | null>(null); // that answer while it is being written
  const stop = useRef<AbortController | null>(null);
  const [role, setRole] = useState<Role>("fan");
  const [question, setQuestion] = useState("");
  const [places, setPlaces] = useState<Place[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [target, setTarget] = useState<Target | null>(null);
  const [editing, setEditing] = useState(false);
  const [view, setView] = useState<View>("driving");
  const [liveBuses, setLiveBuses] = useState<LiveBus[] | null>([]);      // null when the tracker is down
  const shown = useRef("");                                // the game on the map, so comparing plans keeps your place
  const [retry, setRetry] = useState(0);
  const [partial, setPartial] = useState<Advice["options"]>([]);
  const strayed = useRef(false);                           // an answer moved the map away from the game
  const turn = useRef(0);                                  // ignore answers to questions we've moved on from

  const fly = useCallback((p: { lon: number; lat: number }, zoom?: number) => setTarget({ lon: p.lon, lat: p.lat, zoom, at: Date.now() }), []);

  const show = useCallback((r: Result, campus: Campus) => {
    setResult(r);
    setPlaces([]);
    const e = r.scenario.event;
    if (e) {
      const venue = campus.buildings.find((b) => b.id === e.venue_id)!;
      const same = shown.current === fingerprint(bare(r.scenario));
      shown.current = fingerprint(bare(r.scenario));
      if (!same) {
        const v = viewsFor(r)[0], big = e.attendees >= 2500;
        setView(v);
        setMinute((big && peak(r, v)) || e.start - 45);
      }
      const phone = matchMedia("(max-width: 820px)").matches;                                    // the legend covers the top of a small map
      if (!same || strayed.current) fly(phone ? { lon: venue.lon, lat: venue.lat + 0.002 } : venue, (e.attendees >= 2500 ? 15 : 16) - (phone ? 0.7 : 0));
      strayed.current = false;
      if (e.attendees >= 2500) {
        if (!r.scenario.measures.length) { setBefore(r); setView((v) => (v === "change" ? "driving" : v)); }
        else {
          setView("change");
          if (!same) setBefore(null);
          const now = shown.current;
          runScenario(bare(r.scenario)).then((b) => shown.current === now && setBefore(b), () => {});
        }
      }
    } else if (r.scenario.closed_buildings.length) {
      fly(campus.buildings.find((b) => b.id === r.scenario.closed_buildings[0])!, 15.8);
      setMinute(1260);
    }
    if (!e) { shown.current = ""; setView(r.scenario.suspended_routes.length ? "buses" : "buildings"); }
    if (!DEMO) history.replaceState(null, "", sameScenario(r.scenario, PLAIN) ? location.pathname : `?s=${r.id}`);
  }, [fly]);

  const work = useCallback(async (label: string, job: () => Promise<void>) => {
    turn.current++;
    setBusy(label); setError(null); setPlaying(false);
    const mine = turn.current;
    try { await job(); } catch (e) { if (mine === turn.current && !stop.current?.signal.aborted) setError(e instanceof Error ? e.message : "That didn't work. Try again."); }
    if (mine === turn.current) setBusy(null);
  }, []);

  useEffect(() => {
    work("Loading Grounds", async () => {
      if (DEMO) startEngine(setSim); // A missing or expired recording can fall back to the worker.
      const [campus, base, network] = await Promise.all([loadCampus(), loadBase(), loadNetwork()]);
      const shared = DEMO ? null : new URLSearchParams(location.search).get("s");
      const first = shared ? await openScenario(shared).catch(() => runScenario(fromGame(nextGame(campus.games)))) : await runScenario(fromGame(nextGame(campus.games)));
      setData({ campus, base, network });
      show(first, campus);
    });
  }, [work, show]);

  useEffect(() => { if (DEMO) findClaude().then(setAi); }, []);

  const run = useCallback((s: Scenario) => work(s.event ? "Simulating the crowd" : "Working it out", async () => {
    const mine = turn.current;
    const r = await runScenario(s);
    if (mine === turn.current && data) { show(r, data.campus); setEditing(false); }
  }), [work, show, data]);

  const look = (v: View, r: Result | null) => { setView(v); const m = r && peak(r, v); if (m) setMinute(m); };

  const submit = (text: string) => {
    if (!text.trim() || !data || !result) return;
    setReply(null);
    work("Thinking it through", async () => {
      const mine = turn.current;
      const ctl = (stop.current = new AbortController());
      if (hasClaude()) setDraft("");
      const a = await ask(text, minute, result.scenario, selected, role, { campus: data.campus, signal: ctl.signal, onText: (t) => mine === turn.current && setDraft(t) }).finally(() => { setDraft(null); setAi(hasClaude()); });
      if (mine !== turn.current) return;
      const scenario = a.actions.filter((x) => x.type === "scenario").at(-1);
      const game = scenario && fingerprint(scenario.scenario) === fingerprint(result.scenario);
      const kin = scenario && fingerprint(bare(scenario.scenario)) === fingerprint(bare(result.scenario));
      if (game) show(result, data.campus);
      else if (scenario) show({ ...(DEMO ? await runScenario(scenario.scenario) : await openScenario(scenario.id)), scenario: { ...scenario.scenario, title: titled(scenario.scenario), ...(kin && { title: result.scenario.title, event: result.scenario.event }) } }, data.campus);
      setReply({ text: a.answer, by: a.by, model: a.model });
      if (a.tools.includes("where_to_park")) { look("parking", game ? result : null); const v = data.campus.buildings.find((b) => b.id === result.scenario.event?.venue_id); if (v) { strayed.current = true; const phone = matchMedia("(max-width: 820px)").matches; fly({ lon: v.lon, lat: v.lat - (phone ? 0.001 : 0.002) }, phone ? 13.2 : 14.2); } }
      const last = a.actions.at(-1);
      if (last?.type === "places" && last.places.length) { strayed.current = true; setPlaces(last.places); setMinute(last.minute); fly(last.places[0], 15.6); }
      if (last?.type === "focus") {
        strayed.current = true;
        setSelected(last.id);
        if (last.minute !== undefined) setMinute(Math.max(360, last.minute));
        const b = data.campus.buildings.find((x) => x.id === last.id);
        if (b) fly(b, 16.2);
      }
    });
  };

  // Applying a measure keeps the same comparison. A new game cancels the old one.
  const game = result && fingerprint(bare(result.scenario));
  const current = advice?.for === game ? advice : null;
  useEffect(() => {
    if (role !== "staff" || !game || !result?.scenario.event || result.scenario.event.attendees < 2500) return;
    const ctl = new AbortController(), { signal } = ctl;
    const base = bare(result.scenario);
    setAdvice({ for: game, found: null });
    setProgress(null); setPartial([]); setBriefing(null);
    const timeout = window.setTimeout(() => {
      ctl.abort();
      setAdvice({ for: game, found: null, failed: true });
    }, 180_000);
    getAdvice(base,
      (done, note) => { if (!signal.aborted) setProgress({ done, note }); },
      option => { if (!signal.aborted) setPartial(previous => [...previous, option]); },
      signal,
    ).then(found => {
      if (!signal.aborted) setAdvice({ for: game, found });
    }, () => {
      if (!signal.aborted) setAdvice({ for: game, found: null, failed: true });
    }).finally(() => clearTimeout(timeout));
    return () => { clearTimeout(timeout); ctl.abort(); };
  }, [role, game, retry]);

  const become = (next: Role) => {
    setRole(next); setReply(null); setQuestion("");
    if (next === "fan" && result?.scenario.measures.length) run(bare(result.scenario));       // fans see the night as it stands
  };

  const onBrief = () => work("Writing the briefing", async () => {
    const mine = turn.current;
    const base = result!.scenario.measures.length ? await runScenario(bare(result!.scenario)) : result!;
    const b = await explain(base, advice!.found!, data!.campus);
    if (mine === turn.current) setBriefing(b.answer);
  });

  useEffect(() => {
    if (!playing || !result) return;
    const until = span(result)[1];
    let last = performance.now(), id = 0;
    const tick = (now: number) => {
      const dt = Math.min(100, now - last);
      last = now;
      setMinute((m) => { const next = m + (dt / 1000) * 5; if (next >= until) setPlaying(false); return Math.min(until, next); });
      id = requestAnimationFrame(tick);
    };
    id = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(id);
  }, [playing, result]);

  useEffect(() => {
    if (DEMO || view !== "buses") return;
    let on = true;
    const poll = () => { if (!document.hidden) loadBuses().then((b) => on && setLiveBuses(b), () => on && setLiveBuses(null)); };
    poll();
    const id = setInterval(poll, 10_000);
    return () => { on = false; clearInterval(id); };
  }, [view]);

  // On a phone the results sit below the fold, so bring a newly picked game up. Scroll the panel only, never the page.
  const last = useRef(game);
  useEffect(() => {
    const panel = document.querySelector(".panel"), form = document.querySelector<HTMLElement>(".game");
    if (last.current && game !== last.current && !reply && panel && form && matchMedia("(max-width: 820px)").matches) panel.scrollTop += form.getBoundingClientRect().top - panel.getBoundingClientRect().top;
    last.current = game;
  }, [game, reply]);

  const building = useMemo(() => data?.campus.buildings.find((b) => b.id === selected) ?? null, [data, selected]);

  if (!data || !result) return <div className="splash"><h1>Grounds</h1><p role="status">{error ?? "Loading the campus…"}</p></div>;
  const big = !!result.scenario.event && result.scenario.event.attendees >= 2500;
  const locked = DEMO && sim.broken;                       // nothing to run or ask without the simulator
  return (
    <div className="app">
      <div className="map" aria-label="3D map of the University of Virginia">
        <CampusMap {...data} result={result} before={before} minute={minute} view={view} playing={playing} selected={selected} target={target} places={places} hotspots={result.hotspots} liveBuses={liveBuses ?? NO_BUSES} onPick={setSelected} />
      </div>
      <aside className="panel">
        <header>
          <h1>Grounds</h1>
          <div className="tabs" role="group" aria-label="Who you are">{([["fan", "I'm a fan"], ["staff", "I'm UVA staff"]] as [Role, string][]).map(([k, label]) => <button key={k} aria-pressed={role === k} disabled={!!busy} onClick={() => become(k)}>{label}</button>)}</div>
        </header>
        {error && <p className="error" role="alert">{error}</p>}
        <section className="asking">
          <form className="ask" onSubmit={(e) => { e.preventDefault(); submit(question); }}>
            <label htmlFor="ask">Ask about anything on Grounds</label>
            <input id="ask" maxLength={500} value={question} placeholder="Parking, studying, crowds…" autoComplete="off" onChange={(e) => setQuestion(e.target.value)} />
            <button className="primary" disabled={!!busy || !question.trim()}>Ask</button>
          </form>
          {draft !== null ? (
            <div className="reply" aria-live="polite"><p>{draft || "Claude is reading the simulator's results. This can take up to a minute, and the first time it asks for your permission."}</p><button className="link" onClick={() => stop.current?.abort()}>Stop</button></div>
          ) : reply ? (
            <div className="reply" aria-live="polite"><p>{reply.text}</p><p className="note">{reply.by === "viewer" ? "Written by Claude on your own Claude account, from the simulator's saved results." : reply.by === "claude" ? `Answered by ${modelName(reply.model)}, using the simulator for every number.` : "Answered by the app's built-in rules."}</p>
              {places.length > 0 && <ol>{places.map((p) => <li key={p.id}><button className="link" onClick={() => { fly(p, 16.4); setSelected(p.id); }}>{p.name}</button> <span>{p.note}</span></li>)}</ol>}
              <button className="link" onClick={() => { setReply(null); setSelected(null); show(result, data.campus); }}>Clear answer</button></div>
          ) : (
            <ul className="tries">
              {[...QUESTIONS[role].recorded, ...(ai ? QUESTIONS[role].claude : []), ...(locked ? [] : QUESTIONS[role].live)].map((q) => <li key={q}><button className="link" disabled={!!busy} onClick={() => { setQuestion(q); submit(q); }}>{q}</button></li>)}
            </ul>
          )}
          {DEMO && !sim.ready && !sim.broken && <p className="note" role="status">Getting the simulator ready{sim.share < 1 ? `: ${Math.round(sim.share * 100)}%` : ""}</p>}
        </section>
        <GameForm games={data.campus.games} shown={result.scenario} busy={!!busy} locked={locked} onRun={(s) => { setReply(null); run(s); }} />
        {editing ? <Editor campus={data.campus} start={result.scenario} busy={!!busy} onRun={run} onCancel={() => setEditing(false)} />
          : big ? <Answer role={role} locked={locked && !ai} briefing={briefing} onBrief={onBrief} result={result} before={before} advice={current?.found ?? null}
              partial={current ? partial : []} failed={!!current?.failed} onRetry={() => setRetry(x => x + 1)}
              progress={current ? progress : null} busy={!!busy} onRun={run} />
          : <section className="answer"><h2>{result.scenario.title}</h2>
              <dl className="kpis">{result.kpis.map((k) => <div key={k.label}><dt>{k.label}</dt><dd>{k.value}</dd><dd>{k.detail}</dd></div>)}</dl>
              <p className="note">Estimates from a model, not real counts.</p></section>}
        {big && !editing && role === "staff" && !locked && <Planning key={fingerprint(bare(result.scenario))} result={result} names={data.campus.measures} busy={!!busy} onRun={run} />}
        <details className="more"><summary>See all the numbers</summary>
          <Results campus={data.campus} result={result} busy={!!busy} onTime={(m) => { setPlaying(false); setMinute(m); }} onEdit={() => setEditing(true)}
            onSpot={(h) => { setView("walking"); setMinute(h.minute); setPlaying(false); fly(h, 16.8); }} />
        </details>
        {!locked && <details className="more"><summary>Simulate something else</summary>
          <div className="presets" role="group" aria-label="Ready-made scenarios">
            {PRESETS.map((p) => <button key={p.label} disabled={!!busy} aria-pressed={sameScenario(p.scenario, result.scenario)} onClick={() => { setReply(null); run(p.scenario); }}>{p.label}</button>)}
          </div>
          <button disabled={!!busy} onClick={() => setEditing(true)}>Build your own</button>
        </details>}
        <footer>
          <p>A student project, not affiliated with UVA. Map data © Overture Maps Foundation and OpenStreetMap contributors.</p>
        </footer>
      </aside>
      <div className="lens">
        <div className="tabs" role="group" aria-label="What the map shows">{viewsFor(result).map((v) => <button key={v} aria-pressed={view === v} onClick={() => { setPlaying(false); look(v, result); }}>{VIEWS[v].label}</button>)}</div>
        <p>{caption(result, view)}</p>
        {VIEWS[view].key && <ul className={`key ${view}`}>{VIEWS[view].key!.map((k) => <li key={k}><i />{k}</li>)}</ul>}
        {view === "buses" && !liveBuses && <p role="status">UVA's bus tracker isn't answering right now.</p>}
      </div>
      {building && <Inspector building={building} index={data.campus.buildings.indexOf(building)} result={result} minute={minute} onClose={() => setSelected(null)}
        onGo={(n) => { if (n.lon && n.lat) fly({ lon: n.lon, lat: n.lat }, 16.5); if (n.type === "Building") setSelected(n.id); }} />}
      <Timeline result={result} minute={minute} playing={playing} onMinute={(m) => { setPlaying(false); setMinute(m); }} onPlay={() => { const [from, to] = span(result); if (minute < from || minute >= to - 5) setMinute(from); setPlaying(!playing); }} />
      {busy && <p className="busy" role="status">{busy}…</p>}
    </div>
  );
}
