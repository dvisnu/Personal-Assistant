import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router";
import { Bell, CalendarDays, Check, ChevronDown, Clock, Plus, ReceiptText, Repeat, SlidersHorizontal, Tag as TagIcon, Trash2, Wallet, type LucideIcon } from "lucide-react";
import type { Todo, TodoFields } from "../../api/types";
import { useApi } from "../../lib/context";
import { cn } from "../../lib/format";
import { useKept, usePoll, useQuery, useStored } from "../../lib/query";
import { Button, Card, Empty, IconButton, Spinner } from "../../components/ui";
import { Chip } from "../finance/parts";
import { addDays, bellName, dayName, usePlanner } from "./use";

const FILTER = "planner.list";

export function Todos() {
  const { state: s } = usePlanner();
  const [picked, setPicked] = useKept(FILTER, "");
  const used = s.lists.filter((l) => [...s.todos, ...s.done].some((t) => t.list === l));
  const list = used.includes(picked) ? picked : ""; // the last to-do of a list may be gone
  const open = s.todos.filter((t) => !list || t.list === list);
  const tomorrow = addDays(s.today, 1);
  const groups: [string, Todo[]][] = [
    ["Late", open.filter((t) => t.late)],
    ["Today", open.filter((t) => !t.late && t.date === s.today)],
    ["Tomorrow", open.filter((t) => t.date === tomorrow)],
    ["Later", open.filter((t) => t.date && t.date > tomorrow)],
    ["No day", open.filter((t) => !t.date)],
  ];
  return (
    <>
      <AddBox />
      {used.length > 0 && (
        <div role="group" aria-label="Show a list" className="-my-1 flex gap-1.5 overflow-x-auto py-1 [scrollbar-width:none]">
          {["", ...used].map((l) => <Chip key={l} aria-pressed={list === l} onClick={() => setPicked(l)}>{l || "All"}</Chip>)}
        </div>
      )}
      {open.length === 0 && <Card><Empty icon={<Check size={26} />} title={list ? `Nothing open in ${list}` : "Nothing to do"}>{list ? "Everything on this list is done." : "Write what's on your mind in the box above. A day and a time are optional."}</Empty></Card>}
      {groups.filter(([, all]) => all.length).map(([name, all]) => (
        <section key={name} aria-label={name}>
          <h2 className={cn("mb-1.5 flex items-baseline gap-2 px-1 font-semibold", name === "Late" && "text-danger")}>{name}<span className="text-[13px] font-normal text-muted">{all.length}</span></h2>
          <Card className="overflow-hidden"><ul>{all.map((t) => <Row key={t.id} t={t} short={name === "Today" || name === "Tomorrow"} />)}</ul></Card>
        </section>
      ))}
      {!list && <AlsoSoon />}
      <Done list={list} />
    </>
  );
}

// ---------------------------------------------------------------- from Calendar and Finance

function AlsoSoon() {
  const { api } = useApi();
  const { state: s } = usePlanner();
  const { data, error, reload } = useQuery("planner.soon", () => api.planner.soon(), { version: s.today });
  usePoll(reload, 5 * 60_000);
  const problem = error ?? (data?.calendar && data.calendar !== "off" ? data.calendar : "");
  if (!data?.items.length && !problem) return null; // nothing to show, or no calendar connected: the Connections page is the place for that
  return (
    <section aria-label="Also coming up">
      <h2 className="mb-1.5 flex flex-wrap items-baseline gap-x-2 px-1 font-semibold">Also coming up<span className="text-[13px] font-normal text-muted">the next 7 days, from Calendar and Finance</span></h2>
      {problem && <p className="mb-1.5 px-1 text-[13px] text-muted [overflow-wrap:anywhere]">Your calendar couldn't be read. {problem}</p>}
      {!!data?.items.length && <Card className="overflow-hidden"><ul>{data.items.map((x, i) => {
        const Icon = x.kind === "event" ? CalendarDays : x.kind === "bill" ? ReceiptText : Wallet;
        const when = `${dayName(x.date, s.today)}${x.until ? ` until ${dayName(x.until, s.today).replace(/^To/, "to")}` : ""}${x.time && `, ${x.time}`}${x.end ? ` to ${x.end}` : ""}`;
        const row = <>
          <Icon size={18} className="mt-0.5 shrink-0 text-muted" aria-hidden />
          <span className="grid min-w-0 flex-1 gap-0.5"><span className="font-medium [overflow-wrap:anywhere]">{x.title}</span>
            <span className="flex flex-wrap gap-x-3 text-[13px] text-muted"><span className={cn(x.late && "text-danger")}>{x.late && "Not paid yet: "}{when}</span>{[x.where, x.from].filter(Boolean).map((w) => <span key={w} className="[overflow-wrap:anywhere]">{w}</span>)}</span></span>
          {x.amount && <span className="shrink-0 tabular-nums">{x.amount}</span>}
        </>;
        const look = "flex gap-3 px-4 py-2.5";
        return <li key={i} className="border-t border-line first:border-0">{x.kind === "event" ? <div className={look}>{row}</div> : <Link to="/finance" className={cn(look, "transition-colors hover:bg-subtle/60")}>{row}</Link>}</li>;
      })}</ul></Card>}
    </section>
  );
}

// ---------------------------------------------------------------- one to-do

function Info({ icon: Icon, bad, children }: { icon: LucideIcon; bad?: boolean; children: React.ReactNode }) {
  return <span className={cn("inline-flex min-w-0 items-center gap-1", bad && "text-danger")}><Icon size={13} className="shrink-0" aria-hidden />{children}</span>;
}

/** short: the heading already says the day. */
function Row({ t, short }: { t: Todo; short?: boolean }) {
  const { state: s, act, edit } = usePlanner();
  const [busy, setBusy] = useState(false);
  const when = t.date && [!short && dayName(t.date, s.today), t.time].filter(Boolean).join(", ");
  const bell = !t.late && bellName(t, s.today);
  async function tick() {
    if (busy) return;
    setBusy(true);
    await act("done", { ids: [t.id], yes: !t.done }, (r) => t.done ? { title: "Back on your list" } : r.next?.[0] ? { title: "Done", body: `Next time: ${dayName(r.next[0].date!, s.today)}` } : { title: "Done", body: t.title });
    setBusy(false);
  }
  return (
    <li className="reveal flex items-center gap-1 border-t border-line pr-2 transition-colors first:border-0 hover:bg-subtle/60">
      <button type="button" onClick={() => void tick()} aria-label={`${t.done ? "Not done yet" : "Done"}: ${t.title}`} title={t.done ? "Not done yet" : "Done"} className="group grid h-12 w-12 shrink-0 place-items-center rounded-lg">
        <span className={cn("grid h-[21px] w-[21px] place-items-center rounded-full border-[1.5px] transition-colors", t.done || busy ? "border-ok bg-ok text-surface" : "border-control text-transparent group-hover:border-ok group-hover:text-ok")}><Check size={13} strokeWidth={3} aria-hidden /></span>
      </button>
      <button type="button" onClick={() => edit(t)} className="grid min-w-0 flex-1 gap-0.5 rounded-lg py-2.5 text-left">
        <span className={cn("[overflow-wrap:anywhere]", t.done ? "text-muted line-through" : "font-medium")}>{t.title}</span>
        {(when || bell || t.repeats || t.list || t.note) && (
          <span className="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[13px] text-muted">
            {when && <Info icon={Clock} bad={t.late}>{when}</Info>}
            {bell && <span title={`Reminds you: ${bell}`}><Info icon={Bell}><span className="sr-only">Reminder {bell}</span>{bell !== t.time && <span aria-hidden>{bell}</span>}</Info></span>}
            {t.repeats && <Info icon={Repeat}>{t.repeats}</Info>}
            {t.list && <Info icon={TagIcon}>{t.list}</Info>}
            {t.note && <span className="max-w-full truncate">{t.note.split("\n")[0]}</span>}
          </span>
        )}
      </button>
      {t.late && <Button size="sm" onClick={() => void act("change", { id: t.id, date: t.time && t.time > s.now ? s.today : addDays(s.today, 1) }, (r) => ({ title: `Moved to ${dayName(r.todos![0].date!, s.today).toLowerCase()}` }))}>{t.time && t.time > s.now ? "Today" : "Tomorrow"}</Button>}
      <IconButton label={`Delete "${t.title}"`} danger className="row-actions transition-opacity" onClick={() => void act("delete", { ids: [t.id] }, () => ({ title: "Deleted", body: t.title }))}><Trash2 size={16} /></IconButton>
    </li>
  );
}

function Done({ list }: { list: string }) {
  const { state: s, act } = usePlanner();
  const [open, setOpen] = useStored("planner.done", false);
  const done = s.done.filter((t) => !list || t.list === list);
  if (!done.length) return null;
  return (
    <section aria-label="Done">
      <div className="flex items-center justify-between gap-3">
        <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className="flex min-h-10 items-center gap-1.5 rounded-lg px-1 font-semibold text-muted hover:text-ink">
          <ChevronDown size={17} className={cn("transition-transform", !open && "-rotate-90")} aria-hidden />Done<span className="text-[13px] font-normal">{list ? done.length : s.doneTotal}</span>
        </button>
        {open && !list && <Button size="sm" variant="ghost" onClick={() => void act("clear-done", {}, () => ({ title: "Cleared the done ones" }))}>Clear all</Button>}
      </div>
      {open && <Card className="overflow-hidden"><ul>{done.map((t) => <Row key={t.id} t={t} />)}</ul></Card>}
    </section>
  );
}

// ---------------------------------------------------------------- adding

function AddBox() {
  const { api } = useApi();
  const { act, edit, state: s } = usePlanner();
  const [text, setText] = useKept("planner.draft", "");
  const [heard, setHeard] = useState<{ text: string; got: TodoFields } | null>(null);
  const [busy, setBusy] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const help = useId();

  // What the words mean, while you type. The server reads them, so page and chat understand the same.
  useEffect(() => {
    if (!text.trim()) return setHeard(null);
    let current = true;
    const timer = setTimeout(() => { api.planner.act<TodoFields>("read", { text }).then((got) => { if (current) setHeard({ text, got }); }, () => {}); }, 120);
    return () => { current = false; clearTimeout(timer); };
  }, [text, api]);

  async function add(e: FormEvent) {
    e.preventDefault();
    if (!text.trim() || busy) return;
    setBusy(true);
    const sent = text;
    const done = await act("add", { text }, (r) => { const t = r.todos![0]; return { title: `Added${t.date ? ` for ${dayName(t.date, s.today).replace(/^To/, "to")}${t.time && `, ${t.time}`}` : ""}`, body: t.title }; });
    if (done) setText((now) => (now === sent ? "" : now));
    setBusy(false);
    input.current?.focus();
  }
  async function details() {
    const got = text.trim() ? await api.planner.act<TodoFields>("read", { text }).catch(() => null) : null;
    edit(got ?? {});
  }
  const got = text.trim() ? heard?.got : undefined;
  const bell = got && bellName(got, s.today);
  return (
    <Card className="p-3">
      <form onSubmit={add} className="flex gap-2">
        <input ref={input} value={text} onChange={(e) => setText(e.target.value)} maxLength={500} autoComplete="off" aria-label="New to-do" aria-describedby={help} placeholder="Pay the electricity bill tomorrow at 6"
          className="h-11 min-w-0 flex-1 rounded-[10px] border border-control bg-surface px-3.5 text-[16px] placeholder:text-muted focus:border-accent focus:outline-none focus:ring-3 focus:ring-accent/20" />
        <IconButton label="With all details" className="h-11! w-11! border border-control" onClick={() => void details()}><SlidersHorizontal size={17} /></IconButton>
        <Button type="submit" variant="primary" size="lg" disabled={!text.trim() || busy}>{busy ? <Spinner /> : <Plus size={17} aria-hidden />}Add</Button>
      </form>
      <div id={help} className="mt-2 flex min-h-6 flex-wrap items-center gap-x-3 gap-y-1 px-1 text-[13px] text-muted" aria-live="polite">
        {!got ? "Write it the way you'd say it: a day, a time, “every Monday”, “1 hour before”, #college" : <>
          <b className="font-semibold text-ink [overflow-wrap:anywhere]">{got.title || "What is there to do?"}</b>
          {got.date ? <Info icon={Clock}>{dayName(got.date, s.today)}{got.time && `, ${got.time}`}</Info> : <span>No day</span>}
          {got.repeats && <Info icon={Repeat}>{got.repeats}</Info>}
          {bell && <Info icon={Bell}>{bell}</Info>}
          {got.list && <Info icon={TagIcon}>{got.list}</Info>}
        </>}
      </div>
    </Card>
  );
}
