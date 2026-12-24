import { useEffect, useMemo, useState, type ReactNode } from "react";
import { AlertTriangle, Check, Pencil, Plus, Search, Trash2, X } from "lucide-react";
import type { MoneyEntry } from "../../api/types";
import { useApi } from "../../lib/context";
import { cn } from "../../lib/format";
import { useKept, useQuery } from "../../lib/query";
import { Button, Card, CardTitle, IconButton, inputClass, Spinner } from "../../components/ui";
import { dayName, monthName, shortDay, today, useFinance } from "./use";

const FILTER = "finance.category"; // the category you clicked in the budget

function Head({ title, action, children }: { title: string; action?: ReactNode; children?: ReactNode }) {
  return <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 px-5 pt-4"><div className="min-w-0"><CardTitle>{title}</CardTitle>{children && <p className="text-[13px] text-muted">{children}</p>}</div>{action}</div>;
}
const Hint = ({ children }: { children: ReactNode }) => <p className="px-5 pb-5 pt-2 text-[13px] text-muted">{children}</p>;

/** A thin bar: how much of `limit` is used. The words next to it say the same. */
function Bar({ label, percent, tone }: { label: string; percent: number; tone: "plain" | "warn" | "over" | "goal" }) {
  const fill = { plain: "bg-accent", warn: "bg-gold", over: "bg-danger", goal: "bg-ok" }[tone];
  return (
    <div className="h-2 overflow-hidden rounded-full bg-line" role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.min(100, percent)} aria-valuetext={`${percent}%`}>
      <div className={cn("h-full rounded-full transition-[width] duration-500", fill)} style={{ width: `${percent > 0 ? Math.max(2, Math.min(100, percent)) : 0}%` }} />
    </div>
  );
}

// ---------------------------------------------------------------- budget

export function Budget() {
  const { state: { overview: o }, show, open } = useFinance();
  const [filter, setFilter] = useKept(FILTER, "");
  const limited = o.categories.filter((c) => c.limit !== null);
  const rest = o.categories.filter((c) => c.limit === null);
  return (
    <Card aria-label="Budget">
      <Head title="Where it went" action={<Button size="sm" onClick={() => open({ kind: "budget" })}><Pencil size={14} aria-hidden />{limited.length || o.budget ? "Edit budget" : "Make a budget"}</Button>} />
      {!o.categories.length ? <Hint>Nothing spent yet this month.</Hint> : (
        <ul className="flex flex-col px-3 pb-3 pt-2">
          {[...limited, ...rest].map((c) => {
            const over = c.left !== null && c.left < 0, warn = !over && (c.percent ?? 0) >= 80;
            return (
              <li key={c.category}>
                <button aria-pressed={filter === c.category} onClick={() => setFilter(filter === c.category ? "" : c.category)} title="Show only these entries"
                  className={cn("flex w-full flex-col gap-1.5 rounded-lg px-2 py-2 text-left hover:bg-ink/5", filter === c.category && "bg-accent-tint hover:bg-accent-tint")}>
                  <span className="flex w-full items-baseline justify-between gap-3">
                    <span className="min-w-0 truncate font-medium">{c.category}</span>
                    <span className="shrink-0"><span className="font-semibold">{show(c.spent)}</span>{c.limit !== null && <span className="text-muted"> of {show(c.limit)}</span>}</span>
                  </span>
                  {c.limit !== null && <Bar label={`${c.category} budget`} percent={c.percent ?? 0} tone={over ? "over" : warn ? "warn" : "plain"} />}
                  <span className="flex w-full justify-between gap-3 text-[13px] text-muted">
                    <span className={cn("flex items-center gap-1", over && "text-danger")}>
                      {(over || warn) && <AlertTriangle size={13} className={warn ? "text-gold" : undefined} aria-hidden />}
                      {c.limit === null ? "No limit" : over ? `${show(-c.left!)} over` : `${show(c.left!)} left`}
                    </span>
                    {c.usual !== null && <span>Usually {show(c.usual)}</span>}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </Card>
  );
}

// ---------------------------------------------------------------- the last months

/** One hue: the month you are looking at stands out, the others are context. Click a bar to go there. */
export function Months({ onGo }: { onGo: (m: string) => void }) {
  const { state, show } = useFinance();
  const [at, setAt] = useState<string | null>(null);
  const [table, setTable] = useState(false);
  const months = state.trends;
  if (months.length < 2) return null;
  const chosen = state.overview.month;
  const top = Math.max(1, ...months.map((m) => m.spent));
  const tip = months.find((m) => m.month === at);
  return (
    <Card aria-label="Spent per month">
      <Head title="Spent per month" action={<Button size="sm" variant="ghost" aria-pressed={table} onClick={() => setTable(!table)}>{table ? "Show chart" : "Show table"}</Button>} />
      {table ? (
        <table className="mx-5 mb-4 mt-2 w-[calc(100%-2.5rem)] text-[13px]">
          <thead><tr className="text-left text-muted"><th className="py-1 font-medium">Month</th><th className="text-right font-medium">Spent</th><th className="text-right font-medium">Came in</th></tr></thead>
          <tbody>{months.map((m) => <tr key={m.month} className="border-t border-line"><td className="py-1.5">{monthName(m.month)}</td><td className="text-right">{show(m.spent)}</td><td className="text-right">{show(m.income)}</td></tr>)}</tbody>
        </table>
      ) : (
        <div className="px-5 pb-4 pt-1">
          <p className="h-5 text-[13px] text-muted" aria-hidden>{tip ? <><span className="font-semibold text-ink">{show(tip.spent)}</span> spent, {show(tip.income)} came in</> : null}</p>
          <div className="flex h-40 items-stretch" onMouseLeave={() => setAt(null)}>
            {months.map((m) => (
              <button key={m.month} onClick={() => onGo(m.month)} disabled={m.month < state.first} onMouseEnter={() => setAt(m.month)} onFocus={() => setAt(m.month)} onBlur={() => setAt(null)}
                aria-current={m.month === chosen || undefined} aria-label={`${monthName(m.month)}: ${show(m.spent)} spent, ${show(m.income)} came in`} className="group flex min-w-0 flex-1 flex-col items-center rounded-md">
                <span className="flex w-full flex-1 items-end justify-center border-b border-line">
                  <span className={cn("w-6 max-w-full rounded-t-[4px] transition-colors", m.month === chosen ? "bg-accent" : "bg-control group-hover:bg-muted")} style={{ height: `${m.spent ? Math.max(2, (m.spent / top) * 100) : 0}%` }} />
                </span>
                <span className={cn("pt-1 text-[13px]", m.month === chosen ? "font-semibold" : "text-muted")}>{monthName(m.month, "short")}</span>
              </button>
            ))}
          </div>
        </div>
      )}
    </Card>
  );
}

// ---------------------------------------------------------------- bills

const every = (e: string) => ({ once: "once", week: "every week", "2 weeks": "every 2 weeks", month: "every month", year: "every year" })[e] ?? `every ${e}`;
const when = (days: number) => (days < -1 ? `${-days} days late` : days === -1 ? "1 day late" : days === 0 ? "today" : days === 1 ? "tomorrow" : `in ${days} days`);

export function Bills() {
  const { state, show, open } = useFinance();
  const { bills, perYear, maybe } = state.bills;
  const days = (due: string) => Math.round((Date.parse(due) - Date.parse(today())) / 86_400_000);
  return (
    <Card aria-label="Bills">
      <Head title="Bills" action={<Button size="sm" onClick={() => open({ kind: "bill" })}><Plus size={14} aria-hidden />Add</Button>}>{perYear > 0 && `${show(perYear)} a year in all`}</Head>
      {!bills.length ? <Hint>Rent, phone, subscriptions: add them once, and their amount is kept aside until they are paid.</Hint> : (
        <ul className="px-5 pb-3 pt-1">
          {bills.map((b) => {
            const d = days(b.due);
            return (
              <li key={b.id} className="reveal flex items-center gap-2 border-b border-line py-2.5 last:border-0">
                <div className="min-w-0 flex-1">
                  <div className="flex justify-between gap-2"><span className="min-w-0 truncate font-medium" title={b.name}>{b.name}</span><span className="shrink-0">{b.kind === "income" && "+"}{show(b.amount)}</span></div>
                  <div className="text-[13px] text-muted"><span className={cn(d < 0 && "font-medium text-danger")}>{shortDay(b.due)}, {when(d)}</span> · {every(b.every)}</div>
                </div>
                <IconButton small className="row-actions" label={`Change ${b.name}`} onClick={() => open({ kind: "bill", id: b.id })}><Pencil size={14} /></IconButton>
                <Button size="sm" className="min-w-[92px]" aria-label={b.kind === "income" ? `${b.name} came in` : `Mark ${b.name} as paid`} onClick={() => open({ kind: "pay", id: b.id })}><Check size={14} aria-hidden />{b.kind === "income" ? "Came in" : "Paid"}</Button>
              </li>
            );
          })}
        </ul>
      )}
      {maybe.length > 0 && (
        <div className="rounded-b-[13px] border-t border-line bg-subtle px-5 py-3 text-[13px]">
          <p className="text-muted">You seem to pay these every month:</p>
          <ul className="mt-1 flex flex-col gap-1">
            {maybe.map((m) => (
              <li key={m.name} className="flex items-center justify-between gap-2"><span className="min-w-0 truncate" title={m.name}>{m.name}, {show(m.perYear)} a year</span>
                <Button size="sm" variant="ghost" aria-label={`Add ${m.name} to your bills`} onClick={() => open({ kind: "bill", start: { name: m.name, amount: m.amount, category: m.category } })}>Add as bill</Button></li>
            ))}
          </ul>
        </div>
      )}
    </Card>
  );
}

// ---------------------------------------------------------------- goals and people

export function Goals() {
  const { state: { overview: { goals } }, show, open } = useFinance();
  return (
    <Card aria-label="Savings goals">
      <Head title="Savings goals" action={<Button size="sm" onClick={() => open({ kind: "goal" })}><Plus size={14} aria-hidden />Add</Button>} />
      {!goals.length ? <Hint>A laptop, a trip, money for emergencies: see how much to put aside each month.</Hint> : (
        <ul className="px-5 pb-4 pt-1">
          {goals.map((g) => (
            <li key={g.id} className="reveal flex flex-col gap-1.5 border-b border-line py-3 last:border-0 last:pb-0">
              <div className="flex items-center gap-2">
                <span className="min-w-0 flex-1 truncate font-medium" title={g.name}>{g.name}</span>
                <IconButton small className="row-actions" label={`Change ${g.name}`} onClick={() => open({ kind: "goal", id: g.id })}><Pencil size={14} /></IconButton>
                <Button size="sm" aria-label={`Put money into ${g.name}, or take it out`} onClick={() => open({ kind: "save", id: g.id })}>Put in</Button>
              </div>
              <Bar label={g.name} percent={g.percent} tone="goal" />
              <div className="text-[13px] text-muted">
                {show(g.saved)} of {show(g.target)}. {!g.missing ? "You're there." : g.late ? <span className="text-danger">The day has passed, {show(g.missing)} missing.</span> : g.perMonth ? `${show(g.perMonth)} a month until ${shortDay(g.by!)} ${g.by!.slice(0, 4)}.` : `${show(g.missing)} to go.`}
              </div>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

export function People() {
  const { state: { overview: { people } }, show, open } = useFinance();
  return (
    <Card aria-label="Who owes whom">
      <Head title="Who owes whom" action={<Button size="sm" onClick={() => open({ kind: "lend" })}><Plus size={14} aria-hidden />Add</Button>} />
      {!people.length ? <Hint>Nobody owes anybody. Split a cost when you add it, and it shows up here.</Hint> : (
        <ul className="px-5 pb-3 pt-1">
          {people.map((p) => (
            <li key={p.person} className="flex items-center gap-2 border-b border-line py-2.5 last:border-0">
              <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">{p.balance > 0 ? <><b className="font-medium">{p.person}</b> owes you {show(p.balance)}</> : <>You owe <b className="font-medium">{p.person}</b> {show(-p.balance)}</>}</span>
              <Button size="sm" aria-label={`Settle with ${p.person}`} onClick={() => open({ kind: "settle", person: p.person })}>Settle</Button>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

// ---------------------------------------------------------------- entries

export function Entries() {
  const { api } = useApi();
  const { state, open } = useFinance();
  const [filter, setFilter] = useKept(FILTER, "");
  const [text, setText] = useState("");
  const [asked, setAsked] = useState("");
  useEffect(() => { const t = setTimeout(() => setAsked(text.trim()), 250); return () => clearTimeout(t); }, [text]);
  const searching = asked.length > 1;
  // The month's entries are part of the key: after a change here the search runs again.
  const found = useQuery(`finance.find:${asked}`, () => api.finance.find(asked), { on: searching, version: state.entries, keep: true });
  const all = searching ? found.data?.entries : state.entries;
  const shown = useMemo(() => (all ?? []).filter((e) => !filter || e.category === filter), [all, filter]);
  const [limit, setLimit] = useState(60);
  const byDay = useMemo(() => {
    const out: [string, MoneyEntry[]][] = [];
    for (const e of shown.slice(0, limit)) (out.at(-1)?.[0] === e.date ? out.at(-1)![1] : (out.push([e.date, []]), out.at(-1)![1])).push(e);
    return out;
  }, [shown, limit]);
  return (
    <Card aria-label="Entries">
      <div className="flex flex-wrap items-center gap-2 px-5 pt-4">
        <CardTitle className="mr-auto">Entries</CardTitle>
        {filter && <Button size="sm" onClick={() => setFilter("")} aria-label={`Show every category, not only ${filter}`}>{filter}<X size={14} aria-hidden /></Button>}
        <div className="relative w-full min-[480px]:w-56">
          <Search size={15} className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-muted" aria-hidden />
          <input type="search" aria-label="Search the entries of every month" placeholder="Search every month" value={text} onChange={(e) => setText(e.target.value)} className={cn(inputClass, "h-9 pl-8")} />
        </div>
      </div>
      {searching && !found.data ? <Hint>{found.error ?? <Spinner />}</Hint>
        : !shown.length ? <Hint>{searching ? `Nothing found for "${asked}".` : filter ? `Nothing in ${filter} this month.` : <>Nothing written down this month. <button className="underline underline-offset-3" onClick={() => open({ kind: "entry" })}>Add the first one</button>, or import a bank statement.</>}</Hint>
        : (
          <div className="px-5 pb-4 pt-1">
            {searching && <p className="pt-1 text-[13px] text-muted">{found.data!.count > found.data!.entries.length ? `The newest ${found.data!.entries.length} of ${found.data!.count}` : `${found.data!.count} found`}, in every month</p>}
            {byDay.map(([date, rows]) => (
              <section key={date}>
                <h3 className="border-b border-line pb-1 pt-3 text-[13px] font-medium text-muted">{dayName(date)}{searching && ` ${date.slice(0, 4)}`}</h3>
                <ul>{rows.map((e) => <Row key={e.id} e={e} editable={!searching || state.entries.some((x) => x.id === e.id)} />)}</ul>
              </section>
            ))}
            {shown.length > limit && <Button className="mt-3" size="sm" onClick={() => setLimit(limit + 200)}>Show {Math.min(200, shown.length - limit)} more</Button>}
          </div>
        )}
    </Card>
  );
}

function Row({ e, editable }: { e: MoneyEntry; editable: boolean }) {
  const { show, act, open } = useFinance();
  const note = [e.category, e.paid !== null && e.paid !== e.amount && `your share of ${show(e.paid)}`].filter(Boolean).join(", ");
  return (
    <li className="reveal flex items-center gap-2 border-b border-line/60 py-2 last:border-0">
      <div className="min-w-0 flex-1"><div className="[overflow-wrap:anywhere]">{e.what}</div><div className="text-[13px] text-muted">{note}</div></div>
      <span className="row-actions flex">
        {editable && <IconButton small label={`Edit ${e.what}`} onClick={() => open({ kind: "entry", id: e.id })}><Pencil size={14} /></IconButton>}
        <IconButton small danger label={`Delete ${e.what}`} onClick={() => void act("delete", { what: "entries", ids: [e.id] }, `Deleted ${e.what}`)}><Trash2 size={14} /></IconButton>
      </span>
      <span className={cn("shrink-0 text-right", e.kind === "income" ? "font-medium text-ok" : e.kind === "transfer" && "text-muted")}>{e.kind === "income" && "+"}{show(e.amount)}</span>
    </li>
  );
}
