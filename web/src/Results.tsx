import type { ReactNode } from "react";
import { DEMO } from "./api";
import type { Campus, Hotspot, Result, Scenario } from "./types";
import { JPJ } from "./util";

type Props = { campus: Campus; result: Result; plan: ReactNode; askBox: ReactNode; busy: boolean; onEdit: () => void; onRun: (s: Scenario) => void; onSpot: (h: Hotspot) => void; onTime: (m: number) => void };

function Bar({ label, value, max, text, tone, mark }: { label: string; value: number; max: number; text: string; tone: string; mark?: number }) {
  return (
    <li className="bar"><span>{label}</span><b>{text}</b>
      <i><em className={tone} style={{ width: `${Math.min(100, (value / max) * 100)}%` }} />{mark !== undefined && <u style={{ left: `${Math.min(100, (mark / max) * 100)}%` }} />}</i></li>
  );
}

const WHO: Record<string, string> = { pass: "Pass only", paid: "Paid", free: "Free" };

export default function Results({ campus, result: r, plan, askBox, busy, onEdit, onRun, onSpot, onTime }: Props) {
  const big = r.scenario.event && r.scenario.event.attendees >= 2500;
  const hoops = r.scenario.event?.venue_id === JPJ;
  const lots = r.lots.filter((l) => l.cars > 0).slice(0, hoops ? 10 : 6);
  const lost = Object.entries(r.lost ?? {}).filter(([, v]) => v >= 0.1).sort((a, b) => b[1] - a[1]);
  const lotName = (id: string) => campus.parking.find((p) => p.id === id)?.name ?? id;
  const buses = r.routes.filter((x) => x.running);
  const top = Math.max(1, ...buses.map((b) => b.peak_load));
  return (
    <section className="results">
      <h2>{r.scenario.title}</h2>
      <p className="tag">Forecast from a model, not observed</p>
      <dl className="kpis">{r.kpis.map((k) => <div key={k.label}><dt>{k.label}</dt><dd>{k.value}</dd><dd>{k.detail}</dd></div>)}</dl>
      {!hoops && <button onClick={onEdit} disabled={busy}>Change the scenario</button>}

      {r.scenario.measures.length > 0 && <p>Includes: {r.scenario.measures.map((m) => campus.measures[m].toLowerCase()).join(", ")}. <button className="link" onClick={() => onRun({ ...r.scenario, measures: [] })}>Undo</button></p>}
      {big && plan}
      {askBox}
      {big && r.timeline.length > 0 && <>
        <h3>How it unfolds</h3>
        <ol className="order">{r.timeline.map((x) => <li key={x.time + x.text}><button className="link" onClick={() => onTime(x.minute)}>{x.time}</button><span>{x.text}</span></li>)}</ol>
      </>}
      {lost.length > 0 && <>
        <h3>Where the lost minutes go, per person</h3>
        <ul className="bars">{lost.map(([k, v]) => <Bar key={k} label={k[0].toUpperCase() + k.slice(1)} value={v} max={lost[0][1]} text={`${v < 10 ? v.toFixed(1) : Math.round(v)} min`} tone="full" />)}</ul>
      </>}
      {r.hotspots.length > 0 && <>
        <h3>Most crowded paths</h3>
        <ol className="spots">{r.hotspots.slice(0, 5).map((h) => <li key={h.edge}><button className="link" onClick={() => onSpot(h)}>{h.name}</button><span>{h.level} at {h.time}. {h.people_per_min} people a minute on a path {h.width_m} m wide{h.crowded ? `, crowded ${h.crowded[0]} to ${h.crowded[1]}` : ""}.</span></li>)}</ol>
      </>}
      {r.roads.length > 0 && <>
        <h3>Busiest roads, as a share of what they can carry</h3>
        <ul className="bars">{r.roads.slice(0, 6).map((x) => { const v = Math.max(x.peak_in, x.peak_out); return <Bar key={x.name} label={x.name} value={v} max={3} text={`${Math.round(v * 100)}%`} tone="cars" mark={1} />; })}</ul>
        <p className="note">The line marks full capacity. Past it, queues form.</p>
      </>}
      {big && lots.length > 0 && <>
        <h3>Where people park</h3>
        <ul className="lots">{lots.map((l) => <li key={l.id}><b>{lotName(l.id)}</b><b>{WHO[l.rule] ?? "Opened as overflow"}</b>
          <span>{l.walk_minutes ? `${l.walk_minutes} min walk` : "At the door"}, {l.full_at ? `fills ${l.full_at}` : `${Math.round((100 * l.cars) / l.open)}% full`}, clear {l.out_minutes} min after the end</span></li>)}</ul>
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
