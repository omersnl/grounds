import type { Advice, Campus, Hotspot, Result, Scenario } from "./types";
import { DEMO } from "./api";

type Props = { campus: Campus; result: Result; advice: Advice[] | null; busy: boolean; onEdit: () => void; onRun: (s: Scenario) => void; onSpot: (h: Hotspot) => void };

function Bar({ label, value, max, text, tone, mark }: { label: string; value: number; max: number; text: string; tone: string; mark?: number }) {
  return (
    <li className="bar"><span>{label}</span><b>{text}</b>
      <i><em className={tone} style={{ width: `${Math.min(100, (value / max) * 100)}%` }} />{mark !== undefined && <u style={{ left: `${Math.min(100, (mark / max) * 100)}%` }} />}</i></li>
  );
}

export default function Results({ campus, result: r, advice, busy, onEdit, onRun, onSpot }: Props) {
  const big = r.scenario.event && r.scenario.event.attendees >= 2500;
  const lots = r.lots.filter((l) => l.cars > 0).slice(0, 6);
  const lotName = (id: string) => campus.parking.find((p) => p.id === id)?.name ?? id;
  const buses = r.routes.filter((x) => x.running);
  const top = Math.max(1, ...buses.map((b) => b.peak_load));
  return (
    <section className="results">
      <h2>{r.scenario.title}</h2>
      <p className="tag">Forecast from a model, not observed</p>
      <dl className="kpis">{r.kpis.map((k) => <div key={k.label}><dt>{k.label}</dt><dd>{k.value}</dd><dd>{k.detail}</dd></div>)}</dl>
      <button onClick={onEdit} disabled={busy}>Change the scenario</button>

      {r.scenario.measures.length > 0 && <p>Includes: {r.scenario.measures.map((m) => campus.measures[m].toLowerCase()).join(", ")}. <button className="link" onClick={() => onRun({ ...r.scenario, measures: [] })}>Undo</button></p>}
      {big && <>
        <h3>What would help</h3>
        {advice === null ? <p role="status">Testing each option in the simulator…</p> : advice.length === 0 ? <p>None of the options I can test makes a clear difference here.</p>
          : <ul className="advice">{advice.map((a) => <li key={a.measure}><p>{a.title}</p>
              <ul>{a.effects.map((e) => <li key={e.what} className={e.better ? "better" : "worse"}>{e.better ? "Better" : "Worse"}: {e.what} {e.change > 0 ? "+" : "−"}{Math.abs(e.change).toLocaleString()}{e.unit}</li>)}</ul>
              <button disabled={busy} onClick={() => onRun({ ...r.scenario, measures: [...r.scenario.measures, a.measure].sort() })}>Try it</button></li>)}</ul>}
      </>}
      {r.hotspots.length > 0 && <>
        <h3>Most crowded paths</h3>
        <ol className="spots">{r.hotspots.slice(0, 5).map((h) => <li key={h.edge}><button className="link" onClick={() => onSpot(h)}>{h.name}</button><span>{h.level}, {h.time}. {h.people_per_min} people a minute on a path {h.width_m} m wide.</span></li>)}</ol>
      </>}
      {r.roads.length > 0 && <>
        <h3>Busiest roads, as a share of what they can carry</h3>
        <ul className="bars">{r.roads.slice(0, 6).map((x) => { const v = Math.max(x.peak_in, x.peak_out); return <Bar key={x.name} label={x.name} value={v} max={3} text={`${Math.round(v * 100)}%`} tone="cars" mark={1} />; })}</ul>
        <p className="note">The line marks full capacity. Past it, queues form.</p>
      </>}
      {big && lots.length > 0 && <>
        <h3>Where people park</h3>
        <ul className="bars">{lots.map((l) => <Bar key={l.id} label={lotName(l.id)} value={l.cars} max={lots[0].cars} text={l.full_at ? `Full ${l.full_at}` : `${l.cars.toLocaleString()} cars`} tone="cars" />)}</ul>
      </>}
      {r.shuttles.length > 0 && <>
        <h3>Park-and-ride after the event</h3>
        <ul className="plain">{r.shuttles.map((x) => <li key={x.name}><b>{x.name}</b>: {x.after.riders.toLocaleString()} riders, {Math.round(x.after.wait_avg)} min average wait, line of up to {x.after.longest_line.toLocaleString()}.</li>)}</ul>
      </>}
      {r.shifts.length > 0 && !r.scenario.event && <>
        <h3>Where people go instead, {r.shifts[0].hour}</h3>
        <ul className="plain">{r.shifts.slice(0, 6).map((x) => <li key={x.id}>{x.name}: {x.usual.toLocaleString()} usually, {x.now.toLocaleString()} now</li>)}</ul>
      </>}
      {!big && buses.length > 0 && <>
        <h3>How full buses get</h3>
        <ul className="bars">{buses.map((b) => <Bar key={b.id} label={b.name} value={b.peak_load} max={top} text={`${Math.round(b.peak_load * 100)}%`} tone="full" mark={b.peak_usual} />)}</ul>
        <p className="note">The line marks an ordinary day.</p>
      </>}
      <details><summary>What this assumes</summary><ul className="plain">{r.notes.map((n) => <li key={n}>{n}</li>)}</ul></details>
      {!DEMO && <p className="note">The address bar now links to this exact scenario.</p>}
    </section>
  );
}
