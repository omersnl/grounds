import { useEffect, useState } from "react";
import { getGraph } from "./api";
import type { Building, GraphNode, Neighbour, Result } from "./types";
import { clock } from "./util";

type Props = { building: Building; index: number; result: Result; minute: number; onClose: () => void; onGo: (n: Neighbour) => void };
const KIND: Record<string, string> = { academic: "Classrooms and offices", library: "Library", dining: "Dining", gym: "Gym", residence: "Student housing", apartment: "Apartments", hospital: "Health", office: "Offices", venue: "Event space", stadium: "Stadium", arena: "Arena" };

export default function Inspector({ building: b, index, result, minute, onClose, onGo }: Props) {
  const [node, setNode] = useState<GraphNode | null>(null);
  const [over, setOver] = useState<number | null>(null);
  useEffect(() => {
    let live = true;
    setNode(null);
    if (b.kind !== "apartment") getGraph(b.id).then((n) => live && setNode(n), () => {});
    return () => { live = false; };
  }, [b]);

  const usual = result.occupancy.usual[index], now = result.occupancy.scenario[index];
  const changed = usual.some((v, h) => Math.abs(v - now[h]) > 0.01 * b.capacity);
  const W = 260, H = 84, top = Math.max(b.capacity * 0.25, ...usual, ...now);
  const x = (h: number) => ((h - 6) / 19) * W, y = (v: number) => H - (v / top) * (H - 6);
  const line = (row: number[]) => row.slice(6, 26).map((v, i) => `${i ? "L" : "M"}${x(i + 6).toFixed(1)} ${y(v).toFixed(1)}`).join("");
  const at = over ?? Math.min(25, minute / 60), h = Math.floor(at), v = now[h] + (now[Math.min(25, h + 1)] - now[h]) * (at - h);
  const groups = node ? Object.entries(Object.groupBy(node.links, (l) => l.rel)) as [string, Neighbour[]][] : [];
  return (
    <section className="inspector" aria-label={b.name}>
      <button className="close" onClick={onClose} aria-label="Close building details">Close</button>
      <h2>{b.name}</h2>
      <p>{KIND[b.kind]}{b.aliases.length > 0 && `, also called ${b.aliases[0]}`}</p>
      <p className="big">{Math.round((v / b.capacity) * 100)}% full</p>
      <p>About {Math.round(v).toLocaleString()} people at {clock(at * 60)}. Estimated.</p>
      <svg viewBox={`0 0 ${W} ${H + 18}`} role="img" aria-label={`Estimated people inside ${b.name} from 6 AM to 1 AM`} onPointerMove={(e) => { const r = e.currentTarget.getBoundingClientRect(); setOver(Math.max(6, Math.min(25, 6 + ((e.clientX - r.left) / r.width) * 19))); }} onPointerLeave={() => setOver(null)}>
        <path d={`${line(now)}L${W} ${H}L0 ${H}Z`} className="area" />
        {changed && <path d={line(usual)} className="usual" />}
        <path d={line(now)} className="now" />
        <line x1={x(Math.max(6, at))} x2={x(Math.max(6, at))} y1={0} y2={H} className="cursor" />
        <circle cx={x(Math.max(6, at))} cy={y(v)} r={4} className="dot" />
        {[6, 12, 18, 24].map((t) => <text key={t} x={x(t)} y={H + 14} textAnchor={t === 6 ? "start" : "middle"}>{t === 24 ? "12 AM" : `${t > 12 ? t - 12 : t} ${t < 12 ? "AM" : "PM"}`}</text>)}
      </svg>
      {changed && <p className="note">Dashed: an ordinary day.</p>}
      <p>Holds about {b.capacity.toLocaleString()}, {b.capacity_source ? <a href={b.capacity_source}>published figure</a> : "estimated from floor area"}.</p>
      {node && <>
        <h3>Connected to</h3>
        {node.lines.length > 0 && <p>{node.lines.join(", ")}</p>}
        {groups.map(([rel, links]) => <div key={rel} className="links"><h4>{rel[0].toUpperCase() + rel.slice(1)}</h4><ul>{links.map((l) => <li key={l.id}><button className="link" onClick={() => onGo(l)}>{l.name}</button> {l.minutes && <span>{l.minutes} min</span>}</li>)}</ul></div>)}
      </>}
    </section>
  );
}
