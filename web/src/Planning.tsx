import { useState } from "react";
import { analyze } from "./api";
import type { Result, Scenario } from "./types";
import { bare } from "./util";

type Plan = {
  before: number; after: number; cost: number; staff: number; buses: number;
  measures: string[]; runs: number; rates: Record<string, [number, number, number]>;
};
type Sample = { attendance: number; delay: number; clear: number };
type Props = { result: Result; names: Record<string, string>; busy: boolean; onRun: (s: Scenario) => void };

export default function Planning({ result, names, busy, onRun }: Props) {
  const s = result.scenario;
  const [limits, setLimits] = useState({ budget: "5000", staff: "13", buses: "3" });
  const [plan, setPlan] = useState<Plan>();
  const [sweep, setSweep] = useState<{ measures: string; rows: Sample[] }>();
  const samples = sweep?.measures === s.measures.join() ? sweep.rows : undefined;
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const disabled = busy || !!status;
  const progress = (n: number, label: string) => setStatus(label + " · run " + n);
  async function compare(budgeted: boolean) {
    setStatus(budgeted ? "Testing plans within limits…" : "Testing attendance…");
    setError("");
    try {
      if (budgeted) {
        setPlan(await analyze<Plan>(bare(s), { budget: +limits.budget, staff: +limits.staff, buses: +limits.buses }, progress));
      } else {
        const { samples } = await analyze<{ samples: Sample[] }>(s, undefined, progress);
        setSweep({ measures: s.measures.join(), rows: samples });
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not finish the comparison. Try again.");
    } finally { setStatus(""); }
  }
  function download() {
    const snapshot = { id: result.id, scenario: s, metrics: result.metrics, lots: result.lots,
      shuttles: result.shuttles, exported: new Date().toISOString() };
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([JSON.stringify(snapshot)], { type: "application/json" }));
    link.download = "forecast-" + result.id + ".json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 10000);
  }
  const delays = samples?.map(x => x.delay) ?? [];
  return <details className="more planning">
    <summary>Budget and attendance scenarios</summary>
    <form onSubmit={e => { e.preventDefault(); compare(true); }}>
      <h3>Plan within limits</h3>
      <p className="note">Compare the original game with every affordable combination of up to three changes. Costs and staffing are illustrative. Drivers count as staff.</p>
      <div className="limits">
        {(["budget", "staff", "buses"] as const).map(k => <label key={k}>
          {{ budget: "Budget ($)", staff: "Extra staff", buses: "Extra buses" }[k]}
          <input required type="number" min="0" max={k === "budget" ? 1000000 : 1000} disabled={disabled}
            value={limits[k]} onChange={e => { setPlan(undefined); setLimits({ ...limits, [k]: e.target.value }); }} />
        </label>)}
      </div>
      <button className="primary" disabled={disabled}>Compare plans</button>
    </form>
    {plan && <div className="estimate">
      <strong>{plan.before} → {plan.after} min per fan</strong>
      <p>{plan.runs} options including the original · ${plan.cost.toLocaleString()} · {plan.staff} staff · {plan.buses} extra buses</p>
      {plan.measures.length ? <>
        <ul>{plan.measures.map(m => <li key={m}>{names[m]}</li>)}</ul>
        <p className="note">Voluntary extra time at the venue is excluded from delay.</p>
        <button disabled={disabled || s.measures.join() === plan.measures.join()} onClick={() => onRun({ ...s, measures: plan.measures })}>Show this plan on the map</button>
      </> : <p>No feasible change improves the original delay.</p>}
      <details><summary>Assumptions per change</summary>
        {Object.entries(plan.rates).map(([m, [cost, staff, buses]]) => <p key={m}>{names[m]} · ${cost} · {staff} staff · {buses} buses</p>)}
      </details>
    </div>}
    <h3>How sensitive is this forecast?</h3>
    <p className="note">Vary the crowd by up to 10% with the changes currently on the map. The range shows modeled outcomes, not a confidence interval.</p>
    <button disabled={disabled} onClick={() => compare(false)}>Test attendance</button>
    {samples && <div className="estimate">
      <strong>Delay range · {Math.min(...delays)}–{Math.max(...delays)} min</strong>
      <table><thead><tr><th>Fans</th><th>Delay</th><th>95% gone*</th></tr></thead>
        <tbody>{samples.map(x => <tr key={x.attendance} className={x.attendance === s.event?.attendees ? "current" : ""}>
          <td>{x.attendance.toLocaleString()}</td><td>{x.delay} min</td><td>{x.clear} min</td></tr>)}</tbody></table>
      <p className="note">* Minutes after the event for 95% of cars to leave.</p>
    </div>}
    {status && <p role="status">{status}</p>}
    {error && <p role="alert">{error}</p>}
    <button className="link" onClick={download}>Download forecast for field validation</button>
  </details>;
}
