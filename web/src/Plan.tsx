import type { Advice, Result, Scenario } from "./types";
import { bare, low } from "./util";

type Props = {
  result: Result; advice: Advice | null; progress: { done: number; note: string } | null; busy: boolean; waiting: boolean;
  brief: { text: string; by: string } | null; writing: boolean; onRun: (s: Scenario) => void; onExplain: () => void;
};
const num = (v: number) => v < 10 ? v.toFixed(1).replace(/\.0$/, "") : Math.round(v).toString();
const effect = (e: { what: string; change: number; unit: string }) => `${e.what} ${e.change > 0 ? "+" : "−"}${Math.abs(e.change).toLocaleString()}${e.unit}`;

export default function Plan({ result: r, advice, progress, busy, waiting, brief, writing, onRun, onExplain }: Props) {
  if (!advice) return (
    <div className="plan"><h3>Recommended plan</h3>
      <p role="status">{waiting ? "Couldn't test the options for this one." : progress ? `Testing run ${progress.done}: ${low(progress.note)}` : "Testing ways to help in the simulator…"}</p></div>
  );
  const { plan, options } = advice;
  const on = plan && plan.measures.join() === r.scenario.measures.join();
  const base = bare(r.scenario);
  return (
    <div className="plan">
      <h3>Recommended plan</h3>
      {plan ? <>
        <p className="swing"><b>{num(plan.before.lost)}</b> to <b>{num(plan.after.lost)}</b> minutes lost per person</p>
        <ol className="steps">{plan.steps.map((x) => <li key={x.measure}><p>{x.title}</p><b>−{num(x.saves)} min</b><span>Needs: {low(x.needs)}.</span></li>)}</ol>
        {plan.note && <p className="note">{plan.note}</p>}
        <div className="row">
          <button className="primary" disabled={busy} onClick={() => onRun(on ? base : { ...base, measures: plan.measures })}>{on ? "Show it without the plan" : "Show the plan on the map"}</button>
          {!brief && <button disabled={busy || writing} onClick={onExplain}>{writing ? "Writing…" : "Explain this plan"}</button>}
        </div>
      </> : <p>None of the {options.length} measures I tested saves enough time to be worth it here.</p>}
      {brief && <div className="reply" aria-live="polite"><p>{brief.text}</p>{!writing && <p className="note">{brief.by === "claude" ? "Written by AI from the simulator's numbers." : "Written by the app's built-in rules."}</p>}</div>}
      <details><summary>All {options.length} measures, tested one at a time</summary>
        <ul className="advice">{options.map((o) => <li key={o.measure}><p>{o.title}</p>
          <ul>{o.effects.length ? o.effects.map((e) => <li key={e.what} className={e.better ? "better" : "worse"}>{e.better ? "Better" : "Worse"}: {effect(e)}</li>) : <li>No clear difference</li>}</ul>
          <button disabled={busy} onClick={() => onRun({ ...base, measures: [o.measure] })}>Try it</button></li>)}</ul>
      </details>
    </div>
  );
}
