import type { Result } from "./types";
import { JPJ, clock } from "./util";

type Props = { result: Result; minute: number; playing: boolean; onMinute: (m: number) => void; onPlay: () => void };

/** The part of the day worth watching. */
export function span(r: Result): [number, number] {
  const e = r.scenario.event;
  return e ? [Math.max(360, e.start - 120), Math.min(1555, e.start + e.duration + 120)] : [360, 1555];
}

export default function Timeline({ result, minute, playing, onMinute, onPlay }: Props) {
  const e = result.scenario.event, [from, to] = span(result);
  const end = e ? e.start + e.duration : 0;
  const phase = !e ? "" : minute < e.start ? "People arriving" : minute < end ? "Event on" : "People leaving";
  const marks: [number, string][] = e ? [[e.start, e.venue_id === JPJ ? "Tipoff" : "Start"], [end, e.venue_id === JPJ ? "Final buzzer" : "End"]] : [540, 720, 900, 1080, 1260].map((m) => [m, clock(m).replace(":00", "")]);
  return (
    <div className="timeline">
      <button className="primary" onClick={onPlay}>{playing ? "Pause" : "Play"}</button>
      <p><output htmlFor="time">{clock(minute)}</output>{phase && <span>{phase}</span>}</p>
      <div className="track">
        <input id="time" type="range" min={from} max={to} step={5} value={Math.min(to, Math.max(from, Math.round(minute)))} aria-label="Time of day" aria-valuetext={clock(minute)} onChange={(x) => onMinute(+x.target.value)} />
        <div className="marks" aria-hidden="true">{marks.map(([m, t]) => <span key={m} style={{ left: `${((m - from) / (to - from)) * 100}%` }}>{t}</span>)}</div>
      </div>
    </div>
  );
}
