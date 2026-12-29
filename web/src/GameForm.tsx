import { useEffect, useState } from "react";
import type { Copeley, Game, Scenario } from "./types";
import { JPJ, clock, fromGame, gameDate } from "./util";

type Props = { games: Game[]; shown: Scenario; busy: boolean; locked: boolean; onRun: (s: Scenario) => void };
const TIPS = Array.from({ length: 23 }, (_, i) => 660 + i * 30);           // 11 AM to 10 PM
const SEATS = 14623;

/** The front door: pick a game, adjust what you like, run it. */
export default function GameForm({ games, shown, busy, locked, onRun }: Props) {
  const mine = shown.event?.venue_id === JPJ;
  const [s, set] = useState<Scenario>(mine ? shown : fromGame(games[0]));
  // Questions can change the game too, so follow whatever is on the map.
  useEffect(() => { if (mine) set(shown); }, [shown, mine]);
  const e = s.event!;
  const game = games.find((g) => e.name === `${g.opponent} at JPJ`);
  const patch = (p: Partial<Scenario>) => set({ ...s, ...p, measures: [] });
  const event = (p: Partial<typeof e>) => patch({ event: { ...e, ...p } });
  const wet = s.weather.kind !== "clear";
  return (
    <form className="game" onSubmit={(x) => { x.preventDefault(); onRun({ ...s, title: e.name, measures: [] }); }}>
      <label className="pick">Pick a UVA basketball game
        <select id="game" value={game?.date ?? ""} disabled={busy} onChange={(x) => { const g = games.find((v) => v.date === x.target.value); if (g) { const next = fromGame(g); set(next); onRun(next); } }}>
          {!game && <option value="">Your own game</option>}
          {games.map((g) => <option key={g.date} value={g.date}>{gameDate(g)}: {g.opponent}, {clock(g.start)}{g.tentative ? " (time not final)" : ""}</option>)}
        </select></label>
      {!locked && <details><summary>Change the crowd, tipoff or weather</summary><div className="tweaks">
      <label>Crowd: {e.attendees.toLocaleString()}{e.attendees >= SEATS ? ", sold out" : ""}
        <input id="fans" type="range" min={4000} max={SEATS} step={1} value={e.attendees} onChange={(x) => { const v = +x.target.value; event({ attendees: v > SEATS - 100 ? SEATS : Math.round(v / 250) * 250 }); }} /></label>
      <div className="row">
        <label>Tipoff<select id="tip" value={e.start} onChange={(x) => event({ start: +x.target.value })}>{TIPS.map((t) => <option key={t} value={t}>{clock(t)}</option>)}</select></label>
        <label>Weather<select id="sky" value={s.weather.kind} onChange={(x) => patch({ weather: { kind: x.target.value as Scenario["weather"]["kind"], start: x.target.value === "clear" ? 0 : e.start - 120, end: 1560 } })}>
          <option value="clear">Clear</option><option value="rain">Heavy rain</option><option value="snow">Snowstorm</option></select></label>
      </div>
      <div className="row">
        <label>Copeley Road<select id="copeley" value={s.copeley} onChange={(x) => patch({ copeley: x.target.value as Copeley })}>
          <option value="open">Open</option><option value="one_way">One way (road works)</option><option value="closed">Closed (road works)</option></select></label>
        {wet && <label>Begins<select id="wet" value={s.weather.start} onChange={(x) => patch({ weather: { ...s.weather, start: +x.target.value } })}>
          {[...new Set([0, s.weather.start, e.start - 120, e.start - 60, e.start, e.start + 120])].sort((a, b) => a - b).map((t) => <option key={t} value={t}>{t ? clock(t) : "All day"}</option>)}</select></label>}
      </div>
      <button className="primary" disabled={busy}>Simulate this game</button>
      </div></details>}
    </form>
  );
}
