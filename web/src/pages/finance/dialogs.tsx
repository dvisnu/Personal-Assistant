import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { FileUp, Trash2 } from "lucide-react";
import type { BillStart, EntryKind, StatementLook } from "../../api/types";
import { cn } from "../../lib/format";
import { Button, Card, CardTitle, CopyButton, Dialog, Field, inputClass, Notice, Spinner } from "../../components/ui";
import { dayName, monthName, monthOnly, shortDay, useFinance, type FinanceDialog } from "./use";

const NEW = "\n"; // no category has this name

export function Dialogs({ dialog, onClose }: { dialog: FinanceDialog | null; onClose: () => void }) {
  switch (dialog?.kind) {
    case "entry": return <EntryDialog id={dialog.id} onClose={onClose} />;
    case "bill": return <BillDialog id={dialog.id} start={dialog.start} onClose={onClose} />;
    case "pay": return <PayDialog id={dialog.id} onClose={onClose} />;
    case "goal": return <GoalDialog id={dialog.id} onClose={onClose} />;
    case "save": return <SaveDialog id={dialog.id} onClose={onClose} />;
    case "buy": return <BuyDialog id={dialog.id} onClose={onClose} />;
    case "income": return <IncomeDialog month={dialog.month} onClose={onClose} />;
    case "leftover": return <LeftoverDialog way={dialog.way} onClose={onClose} />;
    case "settle": return <SettleDialog person={dialog.person} onClose={onClose} />;
    case "remind": return <RemindDialog person={dialog.person} onClose={onClose} />;
    case "lend": return <LendDialog onClose={onClose} />;
    case "statement": return <StatementDialog onClose={onClose} />;
    case "currency": return <CurrencyDialog onClose={onClose} />;
    default: return null;
  }
}

/** A dialog that is a form. onSave: true = done, close it. false = a message said why, and what you typed stays. */
function Form({ title, description, submit, ready, onSave, onClose, left, width, children }: {
  title: string; description?: ReactNode; submit: string; ready: boolean; onSave: () => Promise<boolean>; onClose: () => void; left?: ReactNode; width?: string; children: ReactNode;
}) {
  const [busy, setBusy] = useState(false);
  async function send(e: FormEvent) {
    e.preventDefault();
    if (!ready || busy) return;
    setBusy(true);
    if (await onSave()) onClose();
    else setBusy(false);
  }
  return (
    <Dialog open onClose={onClose} title={title} description={description} width={width}>
      <form onSubmit={send} className="flex flex-col gap-4">
        {children}
        <div className="flex flex-wrap justify-end gap-2">
          {left && <div className="mr-auto flex gap-2">{left}</div>}
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={!ready || busy}>{busy && <Spinner className="h-3.5 w-3.5" />}{submit}</Button>
        </div>
      </form>
    </Dialog>
  );
}

function Input({ id, label, hint, ...rest }: { id: string; label: string; hint?: ReactNode } & React.InputHTMLAttributes<HTMLInputElement>) {
  return <Field id={id} label={label} hint={hint}><input id={id} autoComplete="off" className={inputClass} {...rest} /></Field>;
}
const Amount = (p: { id: string; label: string; hint?: ReactNode; value: string; onChange: (v: string) => void; disabled?: boolean; placeholder?: string }) =>
  <Input {...p} inputMode="decimal" onChange={(e) => p.onChange(e.target.value)} />;

function Choice<T extends string>({ label, value, options, onChange }: { label: string; value: T; options: [T, string][]; onChange: (v: T) => void }) {
  return (
    <div role="group" aria-label={label} className="flex rounded-[10px] border border-line bg-subtle p-0.5">
      {options.map(([v, name]) => <button key={v} type="button" aria-pressed={value === v} onClick={() => onChange(v)} className={cn("h-9 flex-1 rounded-lg px-2 text-[13px]", value === v ? "bg-surface font-semibold shadow-sm" : "text-muted hover:text-ink")}>{name}</button>)}
    </div>
  );
}

/** "" = chosen from the words. NEW = the name in `own`. */
function CategoryField({ id, kind, value, own, onChange, onOwn, auto }: { id: string; kind: "expense" | "income"; value: string; own: string; onChange: (v: string) => void; onOwn: (v: string) => void; auto?: boolean }) {
  const { state } = useFinance();
  return (
    <Field id={id} label="Category">
      <select id={id} className={inputClass} value={value} onChange={(e) => onChange(e.target.value)}>
        {auto && <option value="">Pick it for me</option>}
        {state.categories[kind].map((c) => <option key={c}>{c}</option>)}
        <option value={NEW}>New category…</option>
      </select>
      {value === NEW && <input aria-label="Name of the new category" className={inputClass} value={own} onChange={(e) => onOwn(e.target.value)} placeholder="Name of the new category" maxLength={40} />}
    </Field>
  );
}
const categoryBody = (value: string, own: string) => (value === NEW ? { category: own, new_category: true } : value ? { category: value } : {});

// ---------------------------------------------------------------- entry

function EntryDialog({ id, onClose }: { id?: number; onClose: () => void }) {
  const { state, act, plain, show, today } = useFinance();
  const [old] = useState(() => state.entries.find((e) => e.id === id));
  const [kind, setKind] = useState<EntryKind>(old?.kind ?? "expense");
  const [amount, setAmount] = useState(old ? plain(old.amount) : "");
  const [what, setWhat] = useState(old?.what ?? "");
  const [category, setCategory] = useState(old && old.kind !== "transfer" ? old.category : "");
  const [own, setOwn] = useState("");
  const [date, setDate] = useState(old?.date ?? today);
  const [people, setPeople] = useState("");
  const [payer, setPayer] = useState("");
  const names = people.split(",").map((n) => n.trim()).filter(Boolean);
  const split = old?.paid !== null && old?.paid !== undefined;

  async function save() {
    const cat = kind === "transfer" ? {} : categoryBody(category, own);
    if (!old) return !!(await act("add", { kind, amount, what, date, ...cat, ...(kind === "expense" && names.length ? { split_with: names, ...(payer && names.includes(payer) ? { paid_by: payer } : {}) } : {}) }, `Added ${what.trim()}`));
    const body: Record<string, unknown> = {};
    if (kind !== old.kind) body.kind = kind;
    if (amount !== plain(old.amount)) body.amount = amount;
    if (what !== old.what) body.what = what;
    if (date !== old.date) body.date = date;
    if (kind !== "transfer" && category && category !== old.category) Object.assign(body, cat);
    if (!Object.keys(body).length) return true;
    return !!(await act("change", { ids: [old.id], ...body }, `Changed ${what.trim()}`));
  }

  return (
    <Form title={old ? "Edit entry" : "Add an entry"} submit={old ? "Save" : "Add"} ready={!!amount.trim() && !!what.trim() && !!date && (category !== NEW || !!own.trim())} onSave={save} onClose={onClose}>
      <Choice label="Kind" value={kind} onChange={(k) => { setKind(k); setCategory(""); }} options={[["expense", "Spent"], ["income", "Came in"], ["transfer", "Own accounts"]]} />
      {kind === "transfer" && <p className="text-[13px] text-muted">Money moved between your own accounts, cash you took out, or a card you paid off. It doesn't count as spending.</p>}
      <div className="grid grid-cols-2 gap-3">
        <Amount id="e-amount" label={split ? "Your share" : `Amount (${state.currency})`} value={amount} onChange={setAmount} disabled={split} />
        <Input id="e-date" label="Day" type="date" max={today} value={date} onChange={(e) => setDate(e.target.value)} />
      </div>
      {split && <p className="-mt-2 text-[13px] text-muted">You paid {show(old!.paid!)} and split it. To change the amount, delete it and add it again.</p>}
      <Input id="e-what" label="What for" value={what} maxLength={120} onChange={(e) => setWhat(e.target.value)} placeholder="Lunch" hint="Never write card numbers or PINs here. They are refused." />
      {kind !== "transfer" && <CategoryField id="e-cat" kind={kind} value={category} own={own} onChange={setCategory} onOwn={setOwn} auto={!old || kind !== old.kind} />}
      {!old && kind === "expense" && (
        <Input id="e-people" label="Split equally with (optional)" value={people} onChange={(e) => setPeople(e.target.value)} placeholder="Ravi, Ann" hint="Enter the full amount above. Only your share counts as spending." />
      )}
      {!old && names.length > 0 && kind === "expense" && (
        <Field id="e-payer" label="Who paid"><select id="e-payer" className={inputClass} value={payer} onChange={(e) => setPayer(e.target.value)}><option value="">I did</option>{names.map((n) => <option key={n}>{n}</option>)}</select></Field>
      )}
    </Form>
  );
}

// ---------------------------------------------------------------- bills

const EVERY: Record<string, string> = { once: "Only once", week: "Every week", "2 weeks": "Every 2 weeks", month: "Every month", year: "Every year" };

function BillDialog({ id, start, onClose }: { id?: number; start?: BillStart; onClose: () => void }) {
  const { now: state, act, plain, show, today } = useFinance();
  const [old] = useState(() => state.bills.bills.find((b) => b.id === id));
  const from = old ?? start;
  const [kind, setKind] = useState<"expense" | "income">(old?.kind ?? "expense");
  const [name, setName] = useState(from?.name ?? "");
  const [amount, setAmount] = useState(from ? plain(from.amount) : "");
  const [every, setEvery] = useState(old?.every ?? "month");
  const [due, setDue] = useState(old?.due ?? start?.due ?? "");
  const [category, setCategory] = useState(from?.category ?? "");
  const [own, setOwn] = useState("");
  async function save() {
    const body = { name, amount, every, kind, ...categoryBody(category, own) };
    if (!old) return !!(await act<{ counted: { amount: number; date: string }[]; bill: { due: string } }>("bill-add", { ...body, due }, (r) => ({
      title: `Added ${name.trim()}`, body: r.counted.length ? `${r.counted.length === 1 ? `The ${show(r.counted[0].amount)} from ${dayName(r.counted[0].date)} counts` : `${r.counted.length} payments you wrote down count`} as paid. Next: ${dayName(r.bill.due)}.` : `Next: ${dayName(r.bill.due)}.`,
    })));
    if (name === old.name && amount === plain(old.amount) && every === old.every && due === old.due && category === old.category) return true;
    // The day only if it changed: a bill due on the 31st stays one, also when February moved it to the 28th.
    return !!(await act("bill-change", { id: old.id, ...body, ...(due !== old.due ? { due } : {}) }, `Changed ${name.trim()}`));
  }
  return (
    <Form title={old ? "Change bill" : "Add a bill"} description="Something that comes back, like rent or a subscription. Nothing is paid for you." submit={old ? "Save" : "Add"} onSave={save} onClose={onClose}
      ready={!!name.trim() && !!amount.trim() && !!due && (category !== NEW || !!own.trim())}
      left={old && <>
        <Button variant="danger" onClick={async () => { if (await act("delete", { what: "bills", ids: [old.id] }, `Deleted ${old.name}`)) onClose(); }}><Trash2 size={15} aria-hidden />Delete</Button>
        <Button onClick={async () => { if (await act("bill-skip", { id: old.id }, `Skipped ${old.name} this time`)) onClose(); }}>Skip once</Button>
      </>}>
      {!old && <Choice label="Kind" value={kind} onChange={(k) => { setKind(k); setCategory(""); }} options={[["expense", "I pay it"], ["income", "It comes in"]]} />}
      <Input id="l-name" label="Name" value={name} maxLength={60} onChange={(e) => setName(e.target.value)} placeholder={kind === "income" ? "Salary" : "Rent"} />
      <div className="grid grid-cols-2 gap-3">
        <Amount id="l-amount" label={`Amount (${state.currency})`} value={amount} onChange={setAmount} />
        <Input id="l-due" label={old ? "Next day" : "A day it's due"} type="date" value={due} onChange={(e) => setDue(e.target.value)} />
      </div>
      {!old && <p className="-mt-2 text-[13px] text-muted">{due && due <= today ? "If you already wrote this payment down, it counts as paid. Nothing is counted twice." : "Any day it was or will be due."}</p>}
      <Field id="l-every" label="How often"><select id="l-every" className={inputClass} value={every} onChange={(e) => setEvery(e.target.value)}>{state.every.map((e) => <option key={e} value={e}>{EVERY[e] ?? `Every ${e}`}</option>)}</select></Field>
      <CategoryField id="l-cat" kind={kind} value={category} own={own} onChange={setCategory} onOwn={setOwn} auto={!old} />
    </Form>
  );
}

function PayDialog({ id, onClose }: { id: number; onClose: () => void }) {
  const { now: state, act, plain, parse, show, today } = useFinance();
  const [bill] = useState(() => state.bills.bills.find((b) => b.id === id)!);
  const [maybe] = useState(() => state.overview.due.find((d) => d.bill === id && d.first)?.maybe ?? []);
  const [amount, setAmount] = useState(plain(bill.amount));
  const [date, setDate] = useState(bill.due < today ? bill.due : today); // late: you probably paid on time and forgot to write it down
  const [keep, setKeep] = useState(false);
  const income = bill.kind === "income", other = parse(amount) !== null && parse(amount) !== bill.amount && bill.every !== "once";
  return (
    <Form title={income ? `${bill.name} came in` : `${bill.name} is paid`} description={`Writes it down for the one due on ${shortDay(bill.due)}. No money is moved.`} submit="Write down" ready={!!amount.trim() && !!date} onClose={onClose}
      onSave={async () => !!(await act<{ nextDue: string | null }>("bill-pay", { id, amount, date, keep: other && keep }, (r) => ({ title: `Wrote down ${bill.name}`, body: r.nextDue ? `Next: ${dayName(r.nextDue)}.` : undefined })))}>
      {maybe.length > 0 && (
        <div className="rounded-xl bg-subtle px-3.5 py-2.5">
          <p className="text-[13px] text-muted">Is it one of these? Then it's already written down.</p>
          <ul className="mt-1.5 grid gap-1.5">{maybe.map((m) => <li key={m.id} className="flex items-center justify-between gap-3"><span className="min-w-0 [overflow-wrap:anywhere]">{m.what}, {show(m.amount)}, {dayName(m.date)}</span><Button size="sm" onClick={async () => { if (await act("bill-match", { id, entry: m.id }, `${bill.name} is paid`)) onClose(); }}>That's it</Button></li>)}</ul>
        </div>
      )}
      <div className="grid grid-cols-2 gap-3">
        <Amount id="p-amount" label={`Amount (${state.currency})`} value={amount} onChange={setAmount} />
        <Input id="p-date" label={income ? "Day it came in" : "Day you paid"} type="date" max={today} value={date} onChange={(e) => setDate(e.target.value)} />
      </div>
      {other && <label className="flex items-center gap-2.5"><input type="checkbox" className="h-4 w-4 accent-(--color-accent)" checked={keep} onChange={(e) => setKeep(e.target.checked)} />It's {show(parse(amount)!)} from now on</label>}
    </Form>
  );
}

// ---------------------------------------------------------------- goals and people

function GoalDialog({ id, onClose }: { id?: number; onClose: () => void }) {
  const { now: state, act, plain, parse, show, today } = useFinance();
  const [old] = useState(() => state.overview.goals.find((g) => g.id === id));
  const [name, setName] = useState(old?.name ?? "");
  const [target, setTarget] = useState(old ? plain(old.target) : "");
  const [way, setWay] = useState<"monthly" | "by">(old?.by ? "by" : "monthly");
  const [by, setBy] = useState(old?.by ?? "");
  const [monthly, setMonthly] = useState(old?.monthly ? plain(old.monthly) : "");
  const missing = (parse(target) ?? 0) - (old?.saved ?? 0), each = parse(monthly);
  async function save() {
    const plan = way === "by" ? { by } : { monthly };
    if (!old) return !!(await act("goal-add", { name, target, ...plan }, `Added ${name.trim()}`));
    const same = way === "by" ? by === (old.by ?? "") : !old.by && monthly === (old.monthly ? plain(old.monthly) : "");
    if (name === old.name && target === plain(old.target) && same) return true;
    return !!(await act("goal-change", { id: old.id, name, target, ...(same ? {} : plan) }, `Changed ${name.trim()}`));
  }
  return (
    <Form title={old ? "Change goal" : "Add a savings goal"} submit={old ? "Save" : "Add"} ready={!!name.trim() && !!target.trim()} onSave={save} onClose={onClose}
      left={old && <Button variant="danger" onClick={async () => { if (await act("delete", { what: "goals", ids: [old.id] }, `Deleted ${old.name}`)) onClose(); }}><Trash2 size={15} aria-hidden />Delete</Button>}>
      <Input id="g-name" label="Name" value={name} maxLength={60} onChange={(e) => setName(e.target.value)} placeholder="New laptop" />
      <Amount id="g-target" label={`How much (${state.currency})`} value={target} onChange={setTarget} />
      <Choice label="Plan it by" value={way} onChange={setWay} options={[["monthly", "Amount per month"], ["by", "A date"]]} />
      {way === "monthly" ? <Amount id="g-monthly" label="Put aside per month (optional)" value={monthly} onChange={setMonthly} hint={each && missing > 0 ? `${Math.ceil(missing / each)} month${missing > each ? "s" : ""} in all.` : "You can also try amounts on the Savings tab."} />
        : <Input id="g-by" label="Until (optional)" type="date" min={today} value={by} onChange={(e) => setBy(e.target.value)} hint={old?.by && by === old.by && old.perMonth ? `${show(old.perMonth)} a month until then.` : "The amount per month follows from it."} />}
    </Form>
  );
}

function SaveDialog({ id, onClose }: { id: number; onClose: () => void }) {
  const { now: state, act, show } = useFinance();
  const [goal] = useState(() => state.overview.goals.find((g) => g.id === id)!);
  const [way, setWay] = useState<"in" | "out">("in");
  const [amount, setAmount] = useState("");
  return (
    <Form title={goal.name} description={`${show(goal.saved)} of ${show(goal.target)} so far. This only keeps count: move the money yourself.`} submit="Save" ready={!!amount.trim()} onClose={onClose}
      onSave={async () => !!(await act("goal-save", { id, amount, take_out: way === "out" }, way === "in" ? `Put into ${goal.name}` : `Took from ${goal.name}`))}>
      {goal.saved > 0 && <Choice label="Direction" value={way} onChange={setWay} options={[["in", "Put in"], ["out", "Take out"]]} />}
      <Amount id="s-amount" label={`Amount (${state.currency})`} value={amount} onChange={setAmount} hint={way === "in" && goal.toPut ? `${show(goal.toPut)} is still planned for this month.` : undefined} />
    </Form>
  );
}

function BuyDialog({ id, onClose }: { id: number; onClose: () => void }) {
  const { now: state, act, plain, parse, show, today } = useFinance();
  const [goal] = useState(() => state.overview.goals.find((g) => g.id === id)!);
  const [amount, setAmount] = useState(plain(goal.target));
  const [date, setDate] = useState(today);
  const [category, setCategory] = useState("");
  const [own, setOwn] = useState("");
  const price = parse(amount) ?? 0, gap = goal.saved - price;
  return (
    <Form title={`You bought ${goal.name}`} description="Writes it down as spent, and pays it from the goal." submit="Write down" ready={!!amount.trim() && !!date && (category !== NEW || !!own.trim())} onClose={onClose}
      onSave={async () => !!(await act("goal-buy", { id, amount, date, ...categoryBody(category, own) }, `${goal.name} is done`))}>
      <div className="grid grid-cols-2 gap-3">
        <Amount id="b-amount" label={`What it cost (${state.currency})`} value={amount} onChange={setAmount} />
        <Input id="b-date" label="Day" type="date" max={today} value={date} onChange={(e) => setDate(e.target.value)} />
      </div>
      {price > 0 && <p className="-mt-2 text-[13px] text-muted">{gap >= 0 ? `All of it comes from the ${show(goal.saved)} you saved.${gap ? ` The other ${show(gap)} goes back into what you can spend this month.` : ""}` : `${show(goal.saved)} comes from the goal, and ${show(-gap)} from what you can spend this month.`}</p>}
      <CategoryField id="b-cat" kind="expense" value={category} own={own} onChange={setCategory} onOwn={setOwn} auto />
    </Form>
  );
}

/** What really came in, for people who don't write every salary down. */
function IncomeDialog({ month, onClose }: { month: string; onClose: () => void }) {
  const { now: state, act, plain, today } = useFinance();
  const current = month === state.now, o = state.overview;
  const [amount, setAmount] = useState(current ? plain(o.pots.comesIn - (o.pots.fromBefore ?? 0) - (o.pots.fromGoals ?? 0)) : o.plan.income ? plain(o.plan.income) : "");
  const [date, setDate] = useState(current ? today : "");
  return (
    <Form title={`What came in, in ${monthOnly(month)}?`} description="All of it together: salary, gifts, refunds. What you already wrote down is taken off." submit="Save" ready={!!amount.trim()} onClose={onClose}
      onSave={async () => !!(await act("income", { amount, month, ...(date ? { date } : {}) }, `${monthName(month)} counts with what really came in`))}>
      <Amount id="i-amount" label={`In all (${state.currency})`} value={amount} onChange={setAmount} />
      {current && <Input id="i-date" label="Day it came in" type="date" min={`${month}-01`} max={today} value={date} onChange={(e) => setDate(e.target.value)} />}
    </Form>
  );
}

function LeftoverDialog({ way, onClose }: { way: "use" | "set"; onClose: () => void }) {
  const { now: state, act, plain, show } = useFinance();
  const total = state.overview.leftover.total, use = way === "use";
  const [amount, setAmount] = useState(use ? "" : plain(total));
  return (
    <Form title={use ? "Use left-over money this month" : "How much do you really still have?"} description={use ? `You have ${show(total)} from earlier months. What you take is added to what you can spend this month.` : "Money from earlier months that isn't in a goal. The count goes on from here."} submit={use ? "Take it" : "Save"} ready={!!amount.trim()} onClose={onClose}
      onSave={async () => !!(await act(use ? "leftover-use" : "leftover-set", { amount }, use ? "Added to what you can spend this month" : "Left-over money corrected"))}>
      <Amount id="o-amount" label={`Amount (${state.currency})`} value={amount} onChange={setAmount} hint={use ? undefined : "0 if it's gone."} />
    </Form>
  );
}

function SettleDialog({ person, onClose }: { person: string; onClose: () => void }) {
  const { now: state, act, plain } = useFinance();
  const [balance] = useState(() => state.overview.people.find((p) => p.person === person)?.balance ?? 0);
  const [amount, setAmount] = useState(plain(Math.abs(balance)));
  return (
    <Form title={`Settle with ${person}`} description={balance > 0 ? `${person} paid you back. This isn't income: your own share already counted.` : `You paid ${person} back. This isn't spending: your own share already counted.`} submit="Settle" ready={!!amount.trim()} onClose={onClose}
      onSave={async () => !!(await act("settle", { person, amount }, `Settled with ${person}`))}>
      <Amount id="t-amount" label={`Amount (${state.currency})`} value={amount} onChange={setAmount} />
    </Form>
  );
}

/** Words to send yourself: nothing is sent from here. */
function RemindDialog({ person, onClose }: { person: string; onClose: () => void }) {
  const { now, show } = useFinance();
  const [p] = useState(() => now.overview.people.find((x) => x.person === person));
  const [text, setText] = useState(`Hey ${person}! Could you send me ${show(Math.abs(p?.balance ?? 0))}? It's from what we shared${p ? `, last on ${shortDay(p.last)}` : ""}. No rush. Thanks!`);
  return (
    <Dialog open onClose={onClose} title={`A reminder for ${person}`} description="Copy it into any chat. Nothing is sent from here."
      footer={<><Button onClick={onClose}>Close</Button><CopyButton variant="primary" size="md" text={() => text} /></>}>
      <textarea aria-label="Reminder" rows={4} value={text} onChange={(e) => setText(e.target.value)} className={cn(inputClass, "h-auto! resize-none py-2")} />
    </Dialog>
  );
}

function LendDialog({ onClose }: { onClose: () => void }) {
  const { state, act } = useFinance();
  const [way, setWay] = useState<"lent" | "borrowed">("lent");
  const [person, setPerson] = useState("");
  const [amount, setAmount] = useState("");
  return (
    <Form title="Lent or borrowed" description="For money that changed hands without buying anything. Shared a cost? Add the entry and split it there." submit="Add" ready={!!person.trim() && !!amount.trim()} onClose={onClose}
      onSave={async () => !!(await act("lend", { person, amount, i_owe: way === "borrowed" }, `Added ${person.trim()}`))}>
      <Choice label="Direction" value={way} onChange={setWay} options={[["lent", "I lent it"], ["borrowed", "I borrowed it"]]} />
      <div className="grid grid-cols-2 gap-3">
        <Input id="d-person" label="Person" value={person} onChange={(e) => setPerson(e.target.value)} placeholder="Ravi" />
        <Amount id="d-amount" label={`Amount (${state.currency})`} value={amount} onChange={setAmount} />
      </div>
    </Form>
  );
}

// ---------------------------------------------------------------- bank statement

const toBase64 = (file: File) => new Promise<string>((done, fail) => {
  const r = new FileReader();
  r.onload = () => done(String(r.result).split(",")[1] ?? "");
  r.onerror = () => fail(r.error);
  r.readAsDataURL(file);
});

interface How { categories: Record<string, string>; dayFirst?: boolean; plusIs?: "expense" | "income" }

function StatementDialog({ onClose }: { onClose: () => void }) {
  const { now: state, act, show } = useFinance();
  const [sorting, setSorting] = useState(false);
  const [file, setFile] = useState<{ name: string; data: string } | null>(null);
  const [how, setHow] = useState<How>({ categories: {} });
  const [seen, setSeen] = useState<StatementLook | null>(null);
  const [rows, setRows] = useState<StatementLook["unplaced"]>([]); // stay on screen after you gave them a category
  const [busy, setBusy] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const newest = useRef(0);
  useEffect(() => () => { newest.current = -1; }, []);

  async function look(f: NonNullable<typeof file>, next: How, first = false) {
    const mine = ++newest.current;
    setBusy(true);
    setHow(next);
    const got = await act<StatementLook>("statement-look", { data: f.data, ...next });
    if (mine !== newest.current) return; // a later click already asked again
    setBusy(false);
    if (!got) { if (first) setFile(null); setSeen(null); return; }
    setSeen(got);
    if (first) void sort(f, got);
    setRows((old) => (first ? got.unplaced : [...old, ...got.unplaced.filter((u) => !old.some((o) => o.what === u.what && o.kind === u.kind))]));
  }
  /** Names the notebook doesn't know go to the assistant, without amounts. What you chose meanwhile wins. */
  async function sort(f: NonNullable<typeof file>, got: StatementLook) {
    const names = got.unplaced.filter((u) => u.kind === "expense").map((u) => u.what);
    if (!names.length) return;
    const mine = newest.current;
    setSorting(true);
    const found = await act<{ sorted: [string, string][] }>("ai-sort", { names });
    if (newest.current < 0) return;
    setSorting(false);
    if (found?.sorted.length && newest.current === mine) await look(f, { categories: Object.fromEntries(found.sorted) });
  }
  async function pick(list: FileList | null) {
    const f = list?.[0];
    if (!f) return;
    const next = { name: f.name, data: await toBase64(f) };
    setFile(next);
    await look(next, { categories: {} }, true);
  }
  const save = async () => !!(await act("statement-save", { data: file!.data, id: seen!.id, ...how }, `Added ${seen!.new} payments`));

  return (
    <Form title="Import a bank statement" description="A CSV file you downloaded from your bank's website. It is read on this PC, and account and card numbers are left out. Names it can't sort go to the assistant, without the amounts." submit={seen?.new ? `Add ${seen.new}` : "Add"} ready={!!seen?.new && !busy} onSave={save} onClose={onClose} width="max-w-2xl">
      <input ref={input} type="file" accept=".csv,.tsv,.txt,text/csv" className="hidden" aria-label="Statement file" onChange={(e) => { void pick(e.target.files); e.target.value = ""; }} />
      <button type="button" onClick={() => input.current?.click()} onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); void pick(e.dataTransfer.files); }}
        className="flex items-center justify-center gap-2.5 rounded-xl border border-dashed border-control px-4 py-5 hover:bg-subtle [overflow-wrap:anywhere]">
        {busy ? <Spinner /> : <FileUp size={18} aria-hidden />}{file ? `${file.name}. Choose another` : "Choose a CSV file, or drop it here"}
      </button>
      {seen && (
        <div className={cn("flex flex-col gap-4 transition-opacity", busy && "opacity-60")}>
          <div role="status">
            <p className="font-medium">{seen.new ? `${seen.new} new payments, ${shortDay(seen.from)} to ${shortDay(seen.to)}` : "Nothing new: everything in this file is already in your notebook."}</p>
            <p className="text-[13px] text-muted">{[
              seen.new > 0 && `${show(seen.spent)} spent, ${show(seen.income)} came in`, seen.ownAccounts > 0 && `${seen.ownAccounts} between your own accounts`,
              seen.alreadyThere > 0 && `${seen.alreadyThere} already in your notebook, left out`, seen.skippedRows > 0 && `${seen.skippedRows} rows without a payment skipped`,
            ].filter(Boolean).join(" · ")}</p>
          </div>
          {seen.assumed.length > 0 && (
            <Notice>
              Please check: {seen.assumed.join("; ")}.
              <div className="mt-2 flex flex-wrap gap-2">
                {(how.dayFirst !== undefined || seen.assumed.some((a) => a.startsWith("dates"))) && <Button size="sm" onClick={() => void look(file!, { ...how, dayFirst: !(how.dayFirst ?? seen.assumed.some((a) => a.includes("day/month"))) })}>Swap day and month</Button>}
                {seen.assumed.some((a) => a.includes("expense")) && <Button size="sm" onClick={() => void look(file!, { ...how, plusIs: "income" })}>These are income</Button>}
              </div>
            </Notice>
          )}
          {rows.length > 0 && (
            <div>
              <p className="font-medium">What are these?</p>
              <p className="text-[13px] text-muted" role="status">{sorting ? <span className="flex items-center gap-2"><Spinner className="h-3.5 w-3.5" />The assistant is sorting them. You can already choose.</span> : `${Object.keys(how.categories).length ? "Check the ones that are filled in. " : ""}Anything you leave goes into Other. Your choice is remembered for next time.`}</p>
              <ul className="mt-2 flex max-h-52 flex-col gap-2 overflow-y-auto pr-1">
                {rows.map((u) => (
                  <li key={u.kind + u.what} className="flex items-center gap-3">
                    <span className="min-w-0 flex-1 truncate" title={u.what}>{u.what}{u.times > 1 && ` (${u.times}×)`}</span>
                    <span className="shrink-0 text-muted">{u.kind === "income" && "+"}{show(u.amount)}</span>
                    <select aria-label={`Category of ${u.what}`} className={cn(inputClass, "h-9 w-40!")} value={how.categories[u.what] ?? ""} onChange={(e) => {
                      const { [u.what]: _, ...others } = how.categories;
                      void look(file!, { ...how, categories: e.target.value ? { ...others, [u.what]: e.target.value } : others });
                    }}>
                      <option value="">Other</option>
                      {(u.kind === "income" ? state.categories.income : state.categories.expense).filter((c) => !c.startsWith("Other")).map((c) => <option key={c}>{c}</option>)}
                    </select>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {seen.entries.length > 0 && (
            <details>
              <summary className="cursor-pointer text-[13px] font-medium">Show the payments</summary>
              <div className="mt-2 max-h-60 overflow-auto rounded-lg border border-line">
                <table className="w-full text-[13px]"><tbody>
                  {seen.entries.map((e, i) => <tr key={i} className="border-b border-line last:border-0"><td className="whitespace-nowrap px-3 py-1.5 text-muted">{shortDay(e.date)}</td><td className="py-1.5 [overflow-wrap:anywhere]">{e.what}</td><td className="px-3 py-1.5 text-muted">{e.category}</td><td className="whitespace-nowrap px-3 py-1.5 text-right">{e.kind === "income" && "+"}{show(e.amount)}</td></tr>)}
                </tbody></table>
              </div>
              {seen.new > seen.entries.length && <p className="mt-1 text-[13px] text-muted">The first {seen.entries.length} of {seen.new}.</p>}
            </details>
          )}
        </div>
      )}
    </Form>
  );
}

// ---------------------------------------------------------------- currency

const CURRENCIES = ["INR", "USD", "EUR", "GBP", "AED", "AUD", "BDT", "BRL", "CAD", "CHF", "CNY", "IDR", "JPY", "KES", "LKR", "MXN", "MYR", "NGN", "NPR", "NZD", "PHP", "PKR", "PLN", "SAR", "SEK", "SGD", "THB", "TRY", "VND", "ZAR"];

function CurrencySelect({ id, value, onChange, hint }: { id: string; value: string; onChange: (v: string) => void; hint: string }) {
  const names = new Intl.DisplayNames("en", { type: "currency" });
  const list = !value || CURRENCIES.includes(value) ? CURRENCIES : [value, ...CURRENCIES];
  return (
    <Field id={id} label="Currency" hint={hint}>
      <select id={id} className={inputClass} value={value} onChange={(e) => onChange(e.target.value)}><option value="" disabled>Choose one</option>{list.map((c) => <option key={c} value={c}>{c}, {names.of(c)}</option>)}</select>
    </Field>
  );
}

function CurrencyDialog({ onClose }: { onClose: () => void }) {
  const { state, act } = useFinance();
  const [currency, setCurrency] = useState(state.currency!);
  return (
    <Form title="Currency" submit="Save" ready={currency !== state.currency} onClose={onClose} onSave={async () => !!(await act("currency", { currency }, `Currency is now ${currency}`))}>
      <CurrencySelect id="c-change" value={currency} onChange={setCurrency} hint="Only the name changes. Amounts you already wrote down keep their number: nothing is converted." />
    </Form>
  );
}

/** Only when Windows doesn't say which currency you use. */
export function CurrencyCard({ onPick }: { onPick: (currency: string) => Promise<unknown> }) {
  const [currency, setCurrency] = useState("");
  return (
    <Card className="flex max-w-md flex-col gap-4 p-5">
      <CardTitle>Which currency do you use?</CardTitle>
      <CurrencySelect id="c-currency" value={currency} onChange={setCurrency} hint="The notebook has one currency." />
      <Button variant="primary" className="self-start" disabled={!currency} onClick={() => void onPick(currency)}>Open the notebook</Button>
    </Card>
  );
}
