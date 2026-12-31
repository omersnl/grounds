import type { Advice, Result, Role, Scenario } from "./types";
import { bare, low } from "./util";

type Props = { role: Role; locked: boolean; briefing: string | null; onBrief: () => void; result: Result; before: Result | null; advice: Advice | null; progress: { done: number; note: string } | null; partial: Advice["options"]; onRetry: () => void; failed: boolean; busy: boolean; onRun: (s: Scenario) => void };
/** Plain names, and why each change moves the number. */
const CHANGES: Record<string, { name: string; why: string }> = {
  stagger_exit: { name: "Hold a program after the game", why: "Some fans stay 30 minutes, so cars and walkers leave in waves instead of all at once." },
  open_lots: { name: "Open lots that are normally closed", why: "Cars spread over more lots, so fewer pile up at the same exits and roads." },
  early_doors: { name: "Open lots and doors 30 minutes sooner", why: "Some fans come earlier, so the rush before the game is spread out." },
  extra_shuttles: { name: "Double the shuttles", why: "Lines for the shuttle get shorter, but only for the few people who ride it." },
  open_streets: { name: "Close nearby streets to cars", why: "Walkers get more room, but cars lose those streets and crowd onto the others." },
  copeley_one_way: { name: "Reopen one lane of Copeley Road", why: "Cars get one more way in and out." },
};
const CAUSES: Record<string, string> = { traffic: "Sitting in traffic", "leaving lots": "Getting out of the lot", walking: "Slow, crowded walking", shuttles: "Waiting for shuttles", "finding a space": "Looking for a space" };
const mins = (v: number) => v.toFixed(1).replace("-", "−").replace("−0.0", "0.0");

/** Where the saved minutes come from: the same game twice, cause by cause. */
function Why({ before, after, measures, needs }: { before: Record<string, number>; after: Record<string, number>; measures: string[]; needs?: string }) {
  const rows = Object.keys(CAUSES).filter((k) => (before[k] ?? 0) >= 0.05 || (after[k] ?? 0) >= 0.05);
  const sum = (x: Record<string, number>) => Object.values(x).reduce((a, v) => a + v, 0);
  const cells = (a: number, b: number) => <><td>{mins(a)}</td><td>{mins(b)}</td><td className={b < a - 0.05 ? "better" : b > a + 0.05 ? "worse" : ""}>{b > a + 0.05 ? "+" : ""}{mins(b - a)}</td></>;
  return (
    <div className="why">
      {measures.length === 1 && <p>{CHANGES[measures[0]]?.why}</p>}
      <table><caption className="hide">Minutes lost per person, before and after</caption>
        <thead><tr><th scope="col">Minutes per person</th><th scope="col">Before</th><th scope="col">After</th><th scope="col">Change</th></tr></thead>
        <tbody>{rows.map((k) => <tr key={k}><th scope="row">{CAUSES[k]}</th>{cells(before[k] ?? 0, after[k] ?? 0)}</tr>)}</tbody>
        <tfoot><tr><th scope="row">Total</th>{cells(sum(before), sum(after))}</tr></tfoot></table>
      <p className="note">We simulate the same game twice, with the same crowd, and change only this. The table averages everyone at the game.{needs && ` It needs ${low(needs)}.`}</p>
    </div>
  );
}

/** The one thing to take away: how bad it is, and how much each change would help. */
export default function Answer({ role, locked, briefing, onBrief, result: r, before, advice, progress, partial, onRetry, failed, busy, onRun }: Props) {
  const base = bare(r.scenario), plan = advice?.plan, on = r.scenario.measures;
  const options = advice?.options ?? partial;
  const bestSingle = partial.length ? Math.min(...partial.map(o => o.lost)) : null;
  const planned = !!plan && plan.measures.join() === on.join();
  const start = before?.metrics?.lost ?? plan?.before.lost ?? (on.length ? null : r.metrics?.lost ?? null);
  const why = on.length > 0 && before?.lost && r.lost && <Why before={before.lost} after={r.lost} measures={on} needs={on.length === 1 ? options.find((o) => o.measure === on[0])?.needs : undefined} />;
  if (role === "fan") return (
    <section className="answer">
      <h2>{r.scenario.title}</h2>
      <p>Expect to lose about <b>{Math.round((before ?? r).metrics?.lost ?? 0)} minutes</b> to traffic, lines and crowds.</p>
      <dl className="tips">{((before ?? r).tips ?? []).map((t) => <div key={t.do}><dt>{t.do}</dt><dd>{t.text}</dd></div>)}</dl>
      <p className="note">Estimates from a model, not real counts.</p>
    </section>
  );
  return (
      <section className="answer staff">
        <h2>{r.scenario.title}</h2>
        <p>Minutes the average fan loses to traffic, lines and crowds:</p>
        <div className="versus" role="group" aria-label="Compare with and without the changes">
          <button aria-pressed={!on.length} disabled={busy || !on.length} onClick={() => onRun(base)}><b>{start === null ? "–" : mins(start)} min</b>If nothing changes</button>
          <button className="good" aria-pressed={planned} disabled={busy || !plan || planned} onClick={() => plan && onRun({ ...base, measures: plan.measures })}>
            {plan ? <><b>{mins(plan.after.lost)} min</b>With the best {plan.steps.length > 1 ? `${plan.steps.length} changes` : "change"}</>
              : advice ? <><b>–</b>Nothing helps much</>
              : bestSingle !== null ? <><b>{mins(bestSingle)} min</b>Best single change so far</>
              : failed ? <><b>–</b>Comparison paused</>
              : <><b>…</b>Testing changes</>}</button>
        </div>
        <div aria-live="polite" className="comparison-status">
          {failed ? <><p>Comparison interrupted.{partial.length > 0 && " Completed estimates are shown below."}</p>
            <button onClick={onRetry} disabled={busy}>Retry comparison</button></>
          : plan ? <strong className="better">{mins(plan.before.lost - plan.after.lost)} min saved per fan with the recommended plan</strong>
          : advice ? <p>No plan met the savings threshold.</p>
          : <p>{progress ? `Run ${progress.done} · ${progress.note}` : "Preparing comparison…"}{partial.length > 0 && ` · ${partial.length} individual changes tested`}</p>}
        </div>
        {planned && why}
        {planned && plan?.note && <p className="note">{plan.note}</p>}
        {options.length > 0 && <>
          <h3>Try one change at a time</h3>
          <ul className="changes">{options.map((o) => {
            const picked = on.length === 1 && on[0] === o.measure && !planned, by = o.lost - (start ?? o.lost);
            return <li key={o.measure}><button aria-pressed={picked} disabled={busy || picked} onClick={() => onRun({ ...base, measures: [o.measure] })}>
              <span>{CHANGES[o.measure]?.name ?? o.title}{plan?.measures.includes(o.measure) && plan.steps.length > 1 && <small> (in the best {plan.steps.length})</small>}</span>
              <b className={by < -0.05 ? "better" : by > 0.05 ? "worse" : ""}>{Math.abs(by) < 0.05 ? "No difference" : `${mins(Math.abs(by))} min ${by < 0 ? "saved" : "lost"}`}</b></button>{picked && why}</li>;
          })}</ul></>}
        {plan && !locked && (briefing ? <div className="reply" aria-live="polite"><p>{briefing}</p></div> : <button disabled={busy} onClick={onBrief}>Write a short briefing</button>)}
        <p className="note">Estimates from a model, not real counts.</p>
      </section>
  );
}
