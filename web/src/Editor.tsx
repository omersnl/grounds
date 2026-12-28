import { useState } from "react";
import type { Campus, Scenario } from "./types";
import { clock } from "./util";

type Props = { campus: Campus; start: Scenario; busy: boolean; onRun: (s: Scenario) => void; onCancel: () => void };
const TIMES = Array.from({ length: 33 }, (_, i) => 420 + i * 30);

export default function Editor({ campus, start, busy, onRun, onCancel }: Props) {
  const [s, set] = useState(start);
  const patch = (p: Partial<Scenario>) => set({ ...s, ...p, title: "Your scenario" });
  const toggle = (key: "suspended_routes" | "measures", id: string) => patch({ [key]: s[key].includes(id) ? s[key].filter((x) => x !== id) : [...s[key], id] });
  const named = campus.buildings.filter((b) => b.kind !== "apartment").sort((a, b) => a.name.localeCompare(b.name));
  const venues = named.filter((b) => b.bookable || b.kind === "stadium" || b.kind === "arena");
  const e = s.event;
  const venue = venues.find((v) => v.id === e?.venue_id);
  const most = Math.min(70000, Math.max(100, Math.round((venue?.capacity ?? 1000) * 1.1)));
  const pickVenue = (id: string) => {
    if (!id) return patch({ event: null });
    const v = venues.find((x) => x.id === id)!;
    patch({ event: { venue_id: id, name: `Event at ${v.name}`, start: e?.start ?? 1140, duration: v.kind === "stadium" ? 210 : 120, attendees: v.kind === "stadium" ? 45000 : v.kind === "arena" ? 12000 : 150 } });
  };
  return (
    <form className="editor" onSubmit={(ev) => { ev.preventDefault(); onRun(s); }}>
      <h2>Change the scenario</h2>
      <div className="row">
        <label>Time of year<select id="day" value={s.day_type} onChange={(x) => patch({ day_type: x.target.value as Scenario["day_type"] })}><option value="academic">Classes in session</option><option value="exam">Finals</option><option value="recess">Break</option></select></label>
        <label>Day<select id="week" value={s.weekend ? "1" : ""} onChange={(x) => patch({ weekend: !!x.target.value })}><option value="">Weekday</option><option value="1">Weekend</option></select></label>
      </div>
      <label>Event<select id="venue" value={e?.venue_id ?? ""} onChange={(x) => pickVenue(x.target.value)}><option value="">No event</option>{venues.map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}</select></label>
      {e && <>
        <label>People attending: {e.attendees.toLocaleString()}<input id="crowd" type="range" min={50} max={most} step={most > 5000 ? 500 : 10} value={e.attendees} onChange={(x) => patch({ event: { ...e, attendees: +x.target.value } })} /></label>
        <div className="row">
          <label>Starts<select id="starts" value={e.start} onChange={(x) => patch({ event: { ...e, start: +x.target.value } })}>{TIMES.map((t) => <option key={t} value={t}>{clock(t)}</option>)}</select></label>
          <label>Lasts<select id="lasts" value={e.duration} onChange={(x) => patch({ event: { ...e, duration: +x.target.value } })}>{[60, 90, 120, 130, 180, 210, 240].map((d) => <option key={d} value={d}>{Math.floor(d / 60)} h{d % 60 ? ` ${d % 60} min` : ""}</option>)}</select></label>
        </div>
      </>}
      <div className="row">
        <label>Weather<select id="weather" value={s.weather.kind} onChange={(x) => patch({ weather: { ...s.weather, kind: x.target.value as Scenario["weather"]["kind"] } })}><option value="clear">Clear</option><option value="rain">Heavy rain</option><option value="snow">Snowstorm</option></select></label>
        {s.weather.kind !== "clear" && <label>Begins<select id="begins" value={s.weather.start} onChange={(x) => patch({ weather: { ...s.weather, start: +x.target.value } })}><option value={0}>All day</option>{TIMES.map((t) => <option key={t} value={t}>{clock(t)}</option>)}</select></label>}
      </div>
      <label>Close a building<select id="close" value="" onChange={(x) => x.target.value && patch({ closed_buildings: [...new Set([...s.closed_buildings, x.target.value])] })}><option value="">Choose one</option>{named.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select></label>
      {s.closed_buildings.length > 0 && <p className="chips">{s.closed_buildings.map((id) => <button type="button" key={id} onClick={() => patch({ closed_buildings: s.closed_buildings.filter((x) => x !== id) })}>Reopen {campus.buildings.find((b) => b.id === id)?.name}</button>)}</p>}
      <fieldset><legend>Suspend bus lines</legend>{campus.routes.map((r) => <label key={r.id}><input type="checkbox" checked={s.suspended_routes.includes(r.id)} onChange={() => toggle("suspended_routes", r.id)} />{r.name}</label>)}</fieldset>
      {e && e.attendees >= 2500 && <fieldset><legend>Try to help</legend>{Object.entries(campus.measures).map(([id, label]) => <label key={id}><input type="checkbox" checked={s.measures.includes(id)} onChange={() => toggle("measures", id)} />{label}</label>)}</fieldset>}
      <div className="row"><button className="primary" disabled={busy}>Run scenario</button><button type="button" onClick={onCancel}>Cancel</button></div>
    </form>
  );
}
