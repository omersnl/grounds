import { useMemo } from "react";
import type { Result } from "./types";
import { clock } from "./util";

type Props = { result: Result; minute: number; playing: boolean; onMinute: (m: number) => void; onPlay: () => void };

export default function Timeline({ result, minute, playing, onMinute, onPlay }: Props) {
  const shape = useMemo(() => {
    const total = Array.from({ length: result.grid.frames }, (_, f) => result.walk.values.reduce((a, row) => a + row[f], 0));
    const top = Math.max(1, ...total);
    return `M0 40${total.map((v, i) => `L${((i + 0.5) / total.length) * 1000} ${40 - (v / top) * 37}`).join("")}L1000 40Z`;
  }, [result]);
  const e = result.scenario.event;
  const pct = (m: number) => ((m - 360) / 1200) * 100;
  return (
    <div className="timeline">
      <button className="primary" onClick={onPlay}>{playing ? "Pause" : "Play"}</button>
      <output htmlFor="time">{clock(minute)}</output>
      <div className="track">
        <svg viewBox="0 0 1000 40" preserveAspectRatio="none" aria-hidden="true"><path d={shape} /></svg>
        {e && <span className="during" style={{ left: `${pct(e.start)}%`, width: `${pct(Math.min(1560, e.start + e.duration)) - pct(e.start)}%` }}>{e.duration >= 120 && "Event"}</span>}
        <input id="time" type="range" min={360} max={1555} step={5} value={Math.round(minute)} aria-label="Time of day" aria-valuetext={clock(minute)} onChange={(x) => onMinute(+x.target.value)} />
        <div className="hours" aria-hidden="true">{[6, 9, 12, 15, 18, 21, 24].map((h) => <span key={h} style={{ left: `${pct(h * 60)}%` }}>{h % 24 === 0 ? "12 AM" : `${h > 12 ? h - 12 : h} ${h < 12 ? "AM" : "PM"}`}</span>)}</div>
      </div>
      <p>People walking, forecast</p>
    </div>
  );
}
