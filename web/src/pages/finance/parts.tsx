import { useState, type ReactNode } from "react";
import { ArrowLeft, ArrowRight, Check, ChevronDown, Pencil, Plus, Trash2 } from "lucide-react";
import type { CategorySpend, FinanceState, MoneyEntry } from "../../api/types";
import { cn } from "../../lib/format";
import { useStored } from "../../lib/query";
import { Button, Card, CardTitle, IconButton } from "../../components/ui";
import { dayName, monthName, shiftMonth, shortDay, useFinance } from "./use";

export function Head({ title, action, children }: { title: string; action?: ReactNode; children?: ReactNode }) {
  return <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1"><div className="min-w-0"><CardTitle>{title}</CardTitle>{children && <p className="text-[13px] text-muted">{children}</p>}</div>{action}</div>;
}
export const Box = ({ className, ...rest }: React.ComponentProps<typeof Card>) => <Card className={cn("min-w-0 px-5 py-4.5 max-nav:px-4", className)} {...rest} />;

/** A box you can fold away. `short`: what it says while it is closed. It stays the way you left it. */
export function Fold({ id, title, note, short, action, closed = false, className, children }: { id: string; title: string; note?: ReactNode; short?: ReactNode; action?: ReactNode; closed?: boolean; className?: string; children: ReactNode }) {
  const [open, setOpen] = useStored(`finance.open.${id}`, !closed);
  return (
    <Box aria-label={title} className={className}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <button type="button" aria-expanded={open} aria-controls={`fold-${id}`} onClick={() => setOpen(!open)} className="group -my-1.5 -ml-1.5 flex min-w-0 flex-1 items-center gap-1.5 rounded-lg px-1.5 py-1.5 text-left hover:bg-subtle">
          <ChevronDown size={17} className={cn("mt-[3px] shrink-0 self-start text-muted transition-transform group-hover:text-ink", !open && "-rotate-90")} aria-hidden />
          <span className="min-w-0 flex-1"><CardTitle>{title}</CardTitle>{(open ? note : short ?? note) && <span className="block text-[13px] text-muted">{open ? note : short ?? note}</span>}</span>
        </button>
        {open && action}
      </div>
      <div id={`fold-${id}`} hidden={!open}>{open && children}</div>
    </Box>
  );
}
export const Row = ({ className, ...rest }: React.LiHTMLAttributes<HTMLLIElement>) => <li className={cn("flex items-center gap-3 border-t border-line py-2.5 first:border-0", className)} {...rest} />;
export const LinkButton = (p: React.ButtonHTMLAttributes<HTMLButtonElement>) => <button type="button" {...p} className={cn("text-[13px] text-muted underline underline-offset-3 hover:text-ink", p.className)} />;
export const Chip = ({ className, ...rest }: React.ButtonHTMLAttributes<HTMLButtonElement>) =>
  <button type="button" className={cn("h-8 shrink-0 whitespace-nowrap rounded-full border border-control px-3 text-[13px] transition-colors hover:border-accent aria-pressed:border-accent aria-pressed:bg-accent aria-pressed:text-on-accent", className)} {...rest} />;

/** A thin bar: how much of something is used. The words next to it say the same. */
export function Meter({ label, percent, tone = "plain" }: { label: string; percent: number; tone?: "plain" | "warn" | "over" | "goal" }) {
  const fill = { plain: "bg-accent", warn: "bg-gold", over: "bg-danger", goal: "bg-finance" }[tone];
  return (
    <div className="h-2 overflow-hidden rounded-full bg-line" role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.max(0, Math.min(100, Math.round(percent)))} aria-valuetext={`${Math.round(percent)}%`}>
      <div className={cn("h-full rounded-full transition-[width] duration-500", fill)} style={{ width: `${percent > 0 ? Math.max(2, Math.min(100, percent)) : 0}%` }} />
    </div>
  );
}

/** Bills of this month that aren't paid yet, per category. Not one the page still asks about ("Was BESCOM your electricity?"). */
export function dueIn(state: FinanceState, category: string) {
  const o = state.overview;
  return o.current ? o.due.filter((d) => d.kind === "expense" && !d.maybe?.length && d.category === category && d.due.slice(0, 7) <= o.month).reduce((t, d) => t + d.amount, 0) : 0;
}

/** One limit: what is left of it, with the bills still to come already taken off. */
export function LimitLine({ c, state }: { c: CategorySpend; state: FinanceState }) {
  const { show } = useFinance();
  const limit = (c.limit ?? 0) + (c.extra ?? 0), due = dueIn(state, c.category), left = limit - c.spent - due, used = limit ? ((c.spent + due) * 100) / limit : 100;
  return (
    <div className="grid w-full gap-1.5">
      <div className="flex justify-between gap-3"><span className="min-w-0 truncate font-medium">{c.category}</span><span className={cn("shrink-0", left < 0 && "text-danger")}><b className="font-semibold">{show(Math.abs(left))}</b> {left < 0 ? "over" : "left"}</span></div>
      <Meter label={`${c.category} limit`} percent={used} tone={left < 0 ? "over" : used >= 80 && left > 0 ? "warn" : "plain"} />
      <span className="text-[13px] text-muted">{show(c.spent)} spent{due > 0 && ` + ${show(due)} still to pay`}, of {show(limit)}{!!c.extra && `, ${show(c.extra)} of it extra for ${c.extraFor!.join(" and ")}`}</span>
    </div>
  );
}

export function MonthSwitch() {
  const { state, go } = useFinance();
  const tab = new URLSearchParams(location.search).get("tab") === "lookback" ? "lookback" : "activity";
  const m = state.overview.month;
  const to = (month: string) => go(tab, { month });
  return (
    <div className="flex items-center gap-1">
      <IconButton label="Month before" disabled={m <= state.first} onClick={() => to(shiftMonth(m, -1))} className="-ml-2"><ArrowLeft size={18} /></IconButton>
      <h2 aria-live="polite" className="min-w-[8.5rem] text-center text-[16px] font-semibold">{monthName(m)}</h2>
      <IconButton label="Next month" disabled={m >= state.now} onClick={() => to(shiftMonth(m, 1))}><ArrowRight size={18} /></IconButton>
      {m !== state.now && <Button variant="ghost" size="sm" onClick={() => to(state.now)}>This month</Button>}
    </div>
  );
}

// ---------------------------------------------------------------- bills

const every = (e: string) => ({ once: "once", week: "every week", "2 weeks": "every 2 weeks", month: "every month", year: "every year" })[e] ?? `every ${e}`;
export const when = (days: number) => (days < -1 ? `${-days} days late` : days === -1 ? "1 day late" : days === 0 ? "today" : days === 1 ? "tomorrow" : `in ${days} days`);
export const PayButton = ({ id, name, income }: { id: number; name: string; income: boolean }) => {
  const { open } = useFinance();
  return <Button size="sm" className="min-w-[92px]" aria-label={income ? `${name} came in` : `Mark ${name} as paid`} onClick={() => open({ kind: "pay", id })}><Check size={14} aria-hidden />{income ? "Came in" : "I paid it"}</Button>;
};

export function Bills() {
  const { now: state, show, open, today } = useFinance();
  const { bills, perYear, maybe } = state.bills;
  const days = (due: string) => Math.round((Date.parse(due) - Date.parse(today)) / 86_400_000);
  return (
    <Fold id="bills" title="Bills" action={<Button size="sm" onClick={() => open({ kind: "bill" })}><Plus size={14} aria-hidden />Add</Button>}
      note={bills.length ? perYear > 0 && `${show(perYear)} a year in all` : "Rent, phone, subscriptions, also your salary: add them once, and they are counted before you spend the money."}
      short={bills.length ? `${bills.length} on the list. Next: ${bills[0].name}, ${shortDay(bills[0].due)}` : "None yet"}>
      {bills.length > 0 && <ul className="pt-1">
        {bills.map((b) => {
          const d = days(b.due);
          return (
            <Row key={b.id} className="reveal gap-2">
              <div className="min-w-0 flex-1">
                <div className="flex justify-between gap-2"><span className="min-w-0 font-medium [overflow-wrap:anywhere]">{b.name}</span><span className="shrink-0">{b.kind === "income" && "+"}{show(b.amount)}</span></div>
                <div className="text-[13px] text-muted"><span className={cn(d < 0 && "font-medium text-danger")}>{shortDay(b.due)}, {when(d)}</span> · {every(b.every)}{b.lastPaid && ` · last ${b.kind === "income" ? "came in" : "paid"} ${shortDay(b.lastPaid)}`}</div>
              </div>
              <IconButton small className="row-actions" label={`Change ${b.name}`} onClick={() => open({ kind: "bill", id: b.id })}><Pencil size={14} /></IconButton>
              {d <= 10 ? <PayButton id={b.id} name={b.name} income={b.kind === "income"} /> : <Button size="sm" variant="ghost" aria-label={`${b.name}: ${b.kind === "income" ? "it came in early" : "I paid it early"}`} onClick={() => open({ kind: "pay", id: b.id })}>{b.kind === "income" ? "Came early" : "Pay early"}</Button>}
            </Row>
          );
        })}
      </ul>}
      {maybe.length > 0 && (
        <div className="mt-3 rounded-xl bg-subtle px-3.5 py-2.5 text-[13px]">
          <p className="text-muted">You seem to pay these every month:</p>
          <ul className="mt-1 flex flex-col gap-1">
            {maybe.map((m) => (
              <li key={m.name} className="flex items-center justify-between gap-2"><span className="min-w-0 truncate" title={m.name}>{m.name}, {show(m.perYear)} a year</span>
                <Button size="sm" variant="ghost" aria-label={`Add ${m.name} to your bills`} onClick={() => open({ kind: "bill", start: { name: m.name, amount: m.amount, category: m.category, due: m.last } })}>Add as bill</Button></li>
            ))}
          </ul>
        </div>
      )}
    </Fold>
  );
}

// ---------------------------------------------------------------- who owes whom

export function PersonRow({ person, balance }: { person: string; balance: number }) {
  const { show, open } = useFinance();
  return (
    <Row className="flex-wrap">
      <span className="min-w-[10rem] flex-1 font-medium [overflow-wrap:anywhere]">{balance > 0 ? `${person} owes you ${show(balance)}` : `You owe ${person} ${show(-balance)}`}</span>
      <span className="flex gap-1.5">
        {balance > 0 && <Button size="sm" variant="ghost" onClick={() => open({ kind: "remind", person })}>Write a reminder</Button>}
        <Button size="sm" aria-label={`Settle with ${person}`} onClick={() => open({ kind: "settle", person })}>{balance > 0 ? "Paid back" : "I paid it back"}</Button>
      </span>
    </Row>
  );
}

export function People() {
  const { now, open } = useFinance();
  const people = now.overview.people;
  return (
    <Fold id="people" title="Who owes whom" action={<Button size="sm" onClick={() => open({ kind: "lend" })}><Plus size={14} aria-hidden />Lent or borrowed</Button>} note={!people.length && "Nobody owes anybody. Split a cost when you write it down, and it shows up here."} short={people.length ? people.map((p) => p.person).join(", ") : "Nobody owes anybody"}>
      {people.length > 0 && <ul className="pt-1">{people.map((p) => <PersonRow key={p.person} {...p} />)}</ul>}
    </Fold>
  );
}

// ---------------------------------------------------------------- entries

export function CategorySelect({ e, className }: { e: MoneyEntry; className?: string }) {
  const { now, act } = useFinance();
  const names = now.categories[e.kind === "income" ? "income" : "expense"];
  return (
    <select aria-label={`Category of ${e.what}`} value={e.category} onChange={(ev) => void act("change", { ids: [e.id], category: ev.target.value }, `${e.what} is now in ${ev.target.value}. I'll remember it`)}
      className={cn("h-8 max-w-[9.5rem] rounded-full border border-control bg-surface px-2.5 text-[13px]", className)}>
      {!names.includes(e.category) && <option>{e.category}</option>}
      {names.map((c) => <option key={c}>{c}</option>)}
    </select>
  );
}

export function EntryRow({ e, editable }: { e: MoneyEntry; editable: boolean }) {
  const { show, act, open } = useFinance();
  return (
    <Row className="reveal gap-2 max-nav:flex-wrap">
      <div className="min-w-[8rem] flex-1"><div className="[overflow-wrap:anywhere]">{e.what}</div>{e.paid !== null && e.paid !== e.amount && <div className="text-[13px] text-muted">your share of {show(e.paid)}</div>}{e.kind === "transfer" && <div className="text-[13px] text-muted">between your own accounts</div>}</div>
      {e.kind !== "transfer" && <CategorySelect e={e} />}
      <span className="row-actions flex">
        {editable && <IconButton small label={`Edit ${e.what}`} onClick={() => open({ kind: "entry", id: e.id })}><Pencil size={14} /></IconButton>}
        <IconButton small danger label={`Delete ${e.what}`} onClick={() => void act("delete", { what: "entries", ids: [e.id] }, `Deleted ${e.what}`)}><Trash2 size={14} /></IconButton>
      </span>
      <span className={cn("min-w-[4.5rem] shrink-0 text-right", e.kind === "income" ? "font-medium text-finance" : e.kind === "transfer" && "text-muted")}>{e.kind === "income" && "+"}{show(e.amount)}</span>
    </Row>
  );
}

/** Names nothing could be read from. The assistant's guesses come first; any choice settles it. */
export function UnclearRow({ u }: { u: FinanceState["ai"]["unclear"][number] }) {
  const { now, act, show } = useFinance();
  const [busy, setBusy] = useState(false);
  const chips = [...u.guess, "Groceries", "Shopping", "Eating out"].filter((c, i, all) => all.indexOf(c) === i && now.categories.expense.includes(c)).slice(0, 3);
  const rest = now.categories.expense.filter((c) => !chips.includes(c));
  async function pick(category: string) {
    setBusy(true);
    await act("change", { ids: [u.id], category }, `${u.what} is in ${category}. I'll remember it`);
    setBusy(false);
  }
  return (
    <Row className="flex-wrap">
      <div className="min-w-[12rem] flex-1"><b className="font-medium [overflow-wrap:anywhere]">What was {u.what}?</b><p className="text-[13px] text-muted">{show(u.amount)} on {dayName(u.date)}. The name alone doesn't say.</p></div>
      <div className="flex flex-wrap gap-1.5">
        {chips.map((c) => <Chip key={c} disabled={busy} onClick={() => void pick(c)}>{c}</Chip>)}
        <select aria-label={`Another category for ${u.what}`} disabled={busy} value="" onChange={(e) => void pick(e.target.value)} className="h-8 w-[5.6rem] rounded-full border border-control bg-surface px-2.5 text-[13px]">
          <option value="" disabled>More</option>{rest.map((c) => <option key={c}>{c}</option>)}
        </select>
      </div>
    </Row>
  );
}
