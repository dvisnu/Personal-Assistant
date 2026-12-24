import { useState } from "react";
import { cn } from "../../lib/format";
import { Button } from "../../components/ui";
import { Mark } from "./overview";
import { Box, dueIn, Fold, LinkButton, MonthSwitch, Row } from "./parts";
import { monthName, monthOnly, shortDay, useFinance, weekday } from "./use";

const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

export function LookBack() {
  const { state, now, show, whole, go } = useFinance();
  const o = state.overview;
  const normal = o.categories.filter((c) => c.usual !== null).map((c) => ({ name: c.category, gap: c.spent + dueIn(state, c.category) - whole(c.usual!) })).filter((c) => c.gap).sort((a, b) => b.gap - a.gap);
  const widest = Math.max(1, ...normal.map((c) => Math.abs(c.gap)));
  const loose = state.entries.filter((e) => e.kind === "expense" && !e.billId);
  const days = [1, 2, 3, 4, 5, 6, 0].map((d) => ({ name: DAYS[d], spent: loose.filter((e) => weekday(e.date) === d).reduce((t, e) => t + e.amount, 0) }));
  const most = Math.max(1, ...days.map((d) => d.spent));
  const back = [...now.bills.bills.filter((b) => b.kind === "expense" && b.every !== "once").map((b) => ({ name: b.name, year: b.perYear, listed: true })), ...now.bills.maybe.map((m) => ({ name: m.name, year: m.perYear, listed: false }))].sort((a, b) => b.year - a.year);
  return (
    <>
      <MonthSwitch />
      <Box aria-label="In short" className="flex gap-2.5"><Mark className="mt-px" />
        <div className="min-w-0"><h2 className="text-[16px] font-semibold">{o.current ? `${monthOnly(o.month)} so far` : monthName(o.month)}</h2>
          <p className="mt-1 text-body">{state.ai.story || "Nothing written down in this month."}</p></div></Box>
      <Months />
      {normal.length > 0 && (
        <Fold id="normal" title={o.current ? "This month against a normal one" : "Against a normal month"} note={`Normal is your average of the full months before it, 3 at most.${o.current ? " Bills still to come are included." : ""}`} short={`Most different: ${[...normal].sort((a, b) => Math.abs(b.gap) - Math.abs(a.gap))[0].name}`}>
          <ul className="mt-2">
            {normal.map(({ name, gap }) => (
              <li key={name} className="grid min-h-8 grid-cols-[minmax(76px,130px)_minmax(0,1fr)_auto] items-center gap-2.5">
                <button className="truncate text-left hover:underline" title={`Show ${name}`} onClick={() => go("activity", { month: o.month, filter: name })}>{name}</button>
                <span className="relative h-3.5 bg-[linear-gradient(var(--color-control),var(--color-control))] bg-[length:1px_100%] bg-center bg-no-repeat" aria-hidden>
                  <i className={cn("absolute top-0 h-3.5", gap > 0 ? "left-1/2 rounded-r-[4px] bg-accent" : "right-1/2 rounded-l-[4px] bg-spent")} style={{ width: `${(Math.abs(gap) / widest) * 48}%` }} />
                </span>
                <span className="min-w-[4.5rem] text-right">{show(Math.abs(gap))} {gap > 0 ? "more" : "less"}</span>
              </li>
            ))}
          </ul>
        </Fold>
      )}
      <div className="grid items-start gap-4.5 @min-[640px]:grid-cols-2">
        <Fold id="days" title="Which days cost most" note={`${monthOnly(o.month)}, without bills`}>
          {loose.length ? <ul className="mt-2">{days.map((d) => <li key={d.name} className="flex min-h-[30px] items-center gap-2.5"><span className="w-9">{d.name}</span><span className="min-w-0 flex-1" aria-hidden><i className={cn("block h-3.5 rounded-r-[4px]", d.spent === most ? "bg-accent" : "bg-spent")} style={{ width: `${(d.spent / most) * 100}%` }} /></span><span className="min-w-[4.5rem] text-right">{show(d.spent)}</span></li>)}</ul> : <p className="mt-2 text-muted">Nothing yet.</p>}
          {o.biggest.length > 0 && <><h3 className="mt-4 text-[13px] font-medium text-muted">The biggest payments</h3><ul>{o.biggest.map((b) => <li key={b.id} className="flex justify-between gap-3 py-0.5"><span className="min-w-0 truncate">{b.what} <span className="text-[13px] text-muted">{shortDay(b.date)}</span></span><span className="shrink-0">{show(b.amount)}</span></li>)}</ul></>}
        </Fold>
        <Fold id="back" title="What keeps coming back" action={<LinkButton onClick={() => go("plan")}>Your bills</LinkButton>} note="Per year, at today's prices">
          {back.length ? <ul className="pt-1">{back.map((b) => <Row key={b.name} className="justify-between"><span className="min-w-0 truncate">{b.name}{!b.listed && <span className="text-[13px] text-muted">, not on your list of bills</span>}</span><b className="shrink-0 font-semibold">{show(b.year)}</b></Row>)}</ul> : <p className="mt-2 text-muted">Nothing found yet. It takes three months of entries, or add your bills on the Plan tab.</p>}
        </Fold>
      </div>
    </>
  );
}

/** Every month as one column: what came in, split into spent, put aside and left over. */
function Months() {
  const { state, now, show, go } = useFinance();
  const [at, setAt] = useState<string | null>(null), [table, setTable] = useState(false);
  const p = now.overview.pots;
  const rows = now.trends.map((m) => m.month === now.now && p.from ? { month: m.month, spent: p.spent + p.bills, aside: p.savings, left: Math.max(0, p.left + p.spare), income: p.comesIn }
    : { month: m.month, spent: m.spent, aside: Math.max(0, m.setAside), left: Math.max(0, m.income - m.spent - m.setAside), income: m.income });
  if (rows.length < 2) return null;
  const top = Math.max(1, ...rows.map((r) => r.spent + r.aside + r.left)), chosen = rows.find((r) => r.month === (at ?? state.overview.month));
  return (
    <Fold id="months" title="Where each month's money went" action={<Button size="sm" variant="ghost" aria-pressed={table} onClick={() => setTable(!table)}>{table ? "Show chart" : "Show table"}</Button>}>
      {table ? (
        <div className="mt-2 overflow-x-auto"><table className="w-full min-w-[26rem] text-[13px]">
          <thead><tr className="text-left text-muted"><th className="py-1 font-medium">Month</th><th className="text-right font-medium">Came in</th><th className="text-right font-medium">Spent</th><th className="text-right font-medium">Put aside</th><th className="text-right font-medium">Left over</th></tr></thead>
          <tbody>{rows.map((r) => <tr key={r.month} className="border-t border-line"><td className="py-1.5">{monthName(r.month)}</td>{[r.income, r.spent, r.aside, r.left].map((v, i) => <td key={i} className="text-right">{show(v)}</td>)}</tr>)}</tbody>
        </table></div>
      ) : (
        <>
          <p className="mt-1.5 flex flex-wrap gap-x-4 text-[13px] text-muted">{[["bg-accent", "Left over"], ["bg-finance", "Put aside"], ["bg-spent", "Spent"]].map(([c, n]) => <span key={n} className="flex items-center gap-1.5"><i className={cn("h-[11px] w-[11px] rounded-[3px]", c)} aria-hidden />{n}</span>)}</p>
          <div className="mt-3 flex h-[205px] gap-[clamp(6px,2%,22px)]" onMouseLeave={() => setAt(null)}>
            {rows.map((r) => (
              <button key={r.month} onClick={() => go("lookback", { month: r.month })} onMouseEnter={() => setAt(r.month)} onFocus={() => setAt(r.month)} onBlur={() => setAt(null)} aria-current={r.month === state.overview.month || undefined}
                aria-label={`${monthName(r.month)}: ${show(r.spent)} spent, ${show(r.aside)} put aside, ${show(r.left)} left over`} className="flex h-full min-w-0 flex-1 flex-col items-center justify-end gap-0.5 rounded-lg hover:bg-subtle">
                {([["bg-accent", r.left], ["bg-finance", r.aside], ["bg-spent", r.spent]] as const).filter(([, v]) => v > 0).map(([c, v], i) => <i key={c} className={cn("block w-full max-w-10", c, i === 0 && "rounded-t-[4px]")} style={{ height: Math.max(2, (v / top) * 170) }} />)}
                <span className={cn("h-6 pt-1 text-[13px]", r.month === state.overview.month ? "font-semibold" : "text-muted")}>{monthName(r.month, "short")}</span>
              </button>
            ))}
          </div>
          <p className="mt-2 text-[13px] text-muted" aria-live="polite">{chosen && <><b className="font-semibold text-ink">{monthName(chosen.month)}:</b> {show(chosen.spent)} spent, {show(chosen.aside)} put aside, {show(chosen.left)} left over</>}{chosen?.month === now.now && ". Bills to come count as spent."}</p>
        </>
      )}
    </Fold>
  );
}
