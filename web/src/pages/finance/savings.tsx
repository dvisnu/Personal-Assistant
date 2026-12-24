import { useState } from "react";
import { Pencil, Plus } from "lucide-react";
import type { Goal } from "../../api/types";
import { cn } from "../../lib/format";
import { Button, IconButton } from "../../components/ui";
import { Box, Fold, Head, LinkButton, Meter } from "./parts";
import { monthName, monthOnly, ordinal, shiftMonth, shortDay, useFinance } from "./use";

/** The month a goal is reached with this much per month, counted like the notebook does (book.py, goals). */
function reach(g: Goal, monthly: number, now: string, extra = 0): string | null {
  const missing = Math.max(0, g.missing - extra);
  if (!missing || !monthly) return missing ? null : now;
  const rest = missing - Math.min(missing, Math.max(0, monthly - g.put));
  return shiftMonth(now, Math.ceil(rest / monthly));
}

export function Savings() {
  const { now, show, act, open } = useFinance();
  const o = now.overview, goals = o.goals, over = o.leftover;
  const total = goals.reduce((t, g) => t + g.saved, 0), put = goals.reduce((t, g) => t + g.put, 0), toPut = goals.reduce((t, g) => t + g.toPut, 0);
  const kept = over.months.filter((m) => m.kept > 0), needy = goals.filter((g) => g.missing > 0);
  const loose = o.pots.savings - Math.max(0, put) - toPut; // put aside in the plan, but for no goal
  const coming = o.pots.leftAtEnd === null ? null : o.pots.leftAtEnd + o.pots.spare + Math.max(0, loose);
  const next = shiftMonth(now.now, 1);
  return (
    <>
      <Box aria-label="Put aside so far" className="py-6!">
        <p className="text-[13px] text-muted">Put aside so far</p>
        <p className="text-[clamp(38px,8cqw,56px)] font-semibold leading-[1.05] tracking-[-0.035em] [overflow-wrap:anywhere]">{show(total)}</p>
        <p className="mt-1 text-[17px] text-body">{goals.length ? put > 0 ? `${show(put)} of it this month, in ${goals.length} goal${goals.length === 1 ? "" : "s"}.` : `In ${goals.length} goal${goals.length === 1 ? "" : "s"}. Nothing yet this month.` : "A goal shows you when you can afford something, and keeps the money out of what you spend."}</p>
        {toPut > 0 && <Button className="mt-3" onClick={() => void act("goals-put", {}, `${show(toPut)} put into your goals`)}>I put aside this month's {show(toPut)}</Button>}
        <p className="mt-3 text-[13px] text-muted">This only keeps count. Your money stays where it is, so move it to a savings account yourself.</p>
      </Box>

      {over.total > 0 && (
        <Box aria-label="Left over" className="bg-tint border-transparent!">
          <Head title={`${show(over.total)} left over from ${over.had || !kept.length ? "earlier months" : `${monthOnly(kept[0].month)}${kept.length > 1 ? ` to ${monthOnly(kept.at(-1)!.month)}` : ""}`}`} />
          <p className="mt-1">You didn't spend it, and it isn't in a goal. {needy.length ? "Give it a job:" : "Add a goal, and you can put it there."}</p>
          <div className="mt-3 flex flex-wrap gap-2">
            {needy.map((g) => {
              const amount = Math.min(over.total, g.missing), there = amount >= g.missing ? "done" : g.monthly ? monthName(reach(g, g.monthly, now.now, amount)!) : null;
              return <Button key={g.id} onClick={() => void act("leftover", { id: g.id }, `${show(amount)} put into ${g.name}`)}>{g.name}<span className="font-normal text-muted">{there === "done" ? `${show(amount)} finishes it` : there ? `there in ${there}` : `gets ${show(amount)}`}</span></Button>;
            })}
            <Button variant={needy.length ? "ghost" : "outline"} onClick={() => open({ kind: "goal" })}><Plus size={14} aria-hidden />New goal</Button>
            <Button variant="ghost" onClick={() => open({ kind: "leftover", way: "use" })}>Use some this month</Button>
          </div>
          <details className="mt-3 text-[13px]"><summary className="w-fit cursor-pointer text-body">Where it comes from</summary>
            <ul className="mt-1.5 grid max-w-md gap-1">
              {over.had > 0 && <li className="flex justify-between gap-4"><span>What you had before</span><span>{show(over.had)}</span></li>}
              {over.months.map((m) => <li key={m.month} className="flex justify-between gap-4"><span>{monthName(m.month)}{m.assumed && <span className="text-muted">, with the income from your plan. <LinkButton onClick={() => open({ kind: "income", month: m.month })}>It was different</LinkButton></span>}</span><span className="shrink-0">{m.kept < 0 ? `${show(-m.kept)} too much spent` : show(m.kept)}</span></li>)}
              {over.used > 0 && <li className="flex justify-between gap-4"><span>Taken into a month to spend</span><span>−{show(over.used)}</span></li>}
            </ul>
            <p className="mt-2">What came in, minus what you spent and put into goals. <LinkButton onClick={() => open({ kind: "leftover", way: "set" })}>I really have another amount</LinkButton></p>
          </details>
        </Box>
      )}

      <Box aria-label="Goals">
        <Head title="Goals" action={<Button size="sm" onClick={() => open({ kind: "goal" })}><Plus size={14} aria-hidden />Add a goal</Button>}>{!goals.length && "A laptop, a trip, money for emergencies: say how much, and see when you get there."}</Head>
        {goals.map((g) => <GoalRow key={g.id} g={g} />)}
        {loose > 0 && goals.length > 0 && <p className="mt-4 border-t border-line pt-3 text-[13px] text-muted">Your plan puts aside {show(loose)} a month more than your goals take. It shows up as left over at the end of the month.</p>}
      </Box>

      {o.finished.length > 0 && (
        <Fold id="finished" title="Goals you reached" closed short={`${o.finished.length}: ${o.finished.map((g) => g.name).join(", ")}`}>
          <ul className="pt-2">{o.finished.map((g) => <li key={g.id} className="flex justify-between gap-3 py-1"><span className="min-w-0 [overflow-wrap:anywhere]">{g.name} <span className="text-[13px] text-muted">{shortDay(g.done)} {g.done.slice(0, 4)}</span></span><span className="shrink-0">{show(g.target)}</span></li>)}</ul>
        </Fold>
      )}

      {coming !== null && (
        <Box aria-label="This month's left over"><Head title="This month's left over" />
          <p className="mt-1">{coming > 0 ? <>If you go on like this, about <b className="font-semibold">{show(coming)}</b> is left on the {ordinal(o.days)}. It shows up here on 1 {monthOnly(next)}, ready to get a job.</> : `If you go on like this, nothing is left on the ${ordinal(o.days)}.`}</p></Box>
      )}
    </>
  );
}

function GoalRow({ g }: { g: Goal }) {
  const { now, show, plain, act, open } = useFinance();
  const unit = 10 ** now.decimals, current = g.perMonth ?? 0;
  const [pick, setPick] = useState<number | null>(null);
  const most = Math.max(unit * 10, Math.min(g.missing + g.put, Math.max(current * 2, Math.floor(now.overview.pots.comesIn / 2), Math.floor(g.target / 12))));
  const step = Math.max(1, 10 ** Math.floor(Math.log10(most / unit / 20 || 1))) * unit;
  const value = pick ?? current, then = reach(g, value, now.now), gap = value - current;
  const months = (a: string, b: string) => (Number(b.slice(0, 4)) - Number(a.slice(0, 4))) * 12 + Number(b.slice(5)) - Number(a.slice(5));
  const moved = g.reached && then ? months(then, g.reached) : 0;
  return (
    <div className="reveal mt-4 grid gap-2 border-t border-line pt-4">
      <div className="flex items-center gap-2">
        <h3 className="min-w-0 flex-1 truncate font-semibold" title={g.name}>{g.name}</h3>
        <IconButton small className="row-actions" label={`Change ${g.name}`} onClick={() => open({ kind: "goal", id: g.id })}><Pencil size={14} /></IconButton>
        <Button size="sm" aria-label={`Put money into ${g.name}, or take it out`} variant={g.missing ? "outline" : "ghost"} onClick={() => open({ kind: "save", id: g.id })}>{g.missing ? "Put money in" : "Change amount"}</Button>
        {(!g.missing || g.percent >= 50) && <Button size="sm" variant={g.missing ? "ghost" : "primary"} aria-label={`I bought ${g.name}`} onClick={() => open({ kind: "buy", id: g.id })}>I bought it</Button>}
      </div>
      <Meter label={g.name} percent={g.percent} tone="goal" />
      <div className="flex flex-wrap justify-between gap-x-4 gap-y-0.5"><span><b className="font-semibold">{show(g.saved)}</b> <span className="text-muted">of {show(g.target)}</span></span>
        <span>{!g.missing ? "You're there." : g.late && pick === null ? <span className="text-danger">It was planned for {shortDay(g.by!)}</span> : then ? <>There in <b className="font-semibold">{monthName(pick === null && g.reached ? g.reached : then)}</b></> : <span className="text-muted">No date yet</span>}</span></div>
      {g.missing > 0 && <>
        <label htmlFor={`w-${g.id}`} className="text-[13px] text-muted">What if you put aside <b className="font-semibold text-ink">{show(value)}</b> a month?</label>
        <input id={`w-${g.id}`} type="range" min={0} max={most} step={step} value={value} aria-valuetext={`${show(value)} a month`} onChange={(e) => setPick(Number(e.target.value))} className="h-7 w-full accent-(--c)" />
        <div className="flex min-h-8 items-center justify-between gap-3 text-[13px] text-muted">
          <span>{!gap ? "Move it to see the date change." : `${moved ? `${Math.abs(moved)} month${Math.abs(moved) === 1 ? "" : "s"} ${moved > 0 ? "sooner" : "later"}, with` : "That's"} ${show(Math.abs(gap))} ${gap > 0 ? "less" : "more"} to spend each month.`}</span>
          <span className={cn("flex gap-1.5", !gap && "invisible")}><Button size="sm" variant="ghost" onClick={() => setPick(null)}>Reset</Button>
            <Button size="sm" variant="primary" disabled={!value} onClick={async () => { if (await act("goal-change", { id: g.id, monthly: plain(value) }, `${g.name}: ${show(value)} a month`)) setPick(null); }}>Use it</Button></span>
        </div>
      </>}
    </div>
  );
}
