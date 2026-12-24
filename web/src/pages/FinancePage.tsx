import { useCallback, useMemo, useRef, useState, type FormEvent, type ReactNode } from "react";
import { useSearchParams } from "react-router";
import { AlertTriangle, ChevronLeft, ChevronRight, Clock, Download, FileUp, Info, Plus } from "lucide-react";
import type { FinanceState, MoneyEntry, MoneyOverview } from "../api/types";
import { useApi, useToast } from "../lib/context";
import { cn, errorText } from "../lib/format";
import { useKept, useQuery } from "../lib/query";
import { Button, Card, IconButton, LoadError, PageHeader, Skeleton, Spinner } from "../components/ui";
import { CurrencyCard, Dialogs } from "./finance/dialogs";
import { Bills, Budget, Entries, Goals, Months, People } from "./finance/parts";
import { FinanceContext, moneyFormat, monthName, shiftMonth, useFinance, type Finance, type FinanceDialog } from "./finance/use";

const LOOKS = ["plan", "statement-look", "export"]; // these change nothing on the page

/** Your money notebook. Everything here is calculated on this PC, without an AI (web/backend/finance.py). */
export function FinancePage() {
  const { api, storageChanged } = useApi();
  const toast = useToast();
  const [params, setParams] = useSearchParams();
  const month = params.get("month") ?? "";
  const { data, error, stale, reload } = useQuery(`finance:${month}`, () => api.finance.state(month), { keep: true });
  const [dialog, setDialog] = useState<FinanceDialog | null>(null);

  // The month on screen when it is needed: Undo may be pressed after you moved on to another one.
  const refresh = useRef(reload);
  refresh.current = reload;
  const act = useCallback<Finance["act"]>(async (action, body, done) => {
    try {
      const result = await api.finance.act<never>(action, body);
      if (!LOOKS.includes(action)) await refresh.current();
      const change = (result as { change?: number }).change;
      if (done) toast({ ...(typeof done === "string" ? { title: done } : done(result)), action: change ? { label: "Undo", run: () => void undo(change) } : undefined });
      return result;
    } catch (e) {
      toast({ title: "That didn't work", body: errorText(e), tone: "error" });
      return null;
    }
    async function undo(change: number) {
      try {
        await api.finance.act("undo", { change });
        toast({ title: "Undone" });
      } catch (e) {
        toast({ title: "Couldn't undo it", body: errorText(e), tone: "error" });
      }
      await refresh.current();
    }
  }, [api, toast]);

  const finance = useMemo<Finance | null>(() => data?.currency ? { state: data, ...moneyFormat(data.currency, data.decimals), act, open: setDialog } : null, [data, act]);
  const go = (m: string) => setParams(m === data?.now ? {} : { month: m }, { replace: true });

  async function save() {
    const done = await act<{ files: string[] }>("export", { month: data!.overview.month });
    if (!done) return;
    storageChanged();
    toast({ title: "Saved in storage/finance", body: done.files.map((f) => f.split("/")[1]).join(", ") });
  }

  return (
    <div className="mx-auto flex max-w-[1180px] flex-col gap-5 px-4 pb-11 pt-6 nav:px-7">
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <PageHeader title="Finance" description="Your own money notebook, on this PC. It can't reach your bank, cards or payment apps: it only knows what you write down or import." />
        {finance && <div className="flex flex-wrap gap-2">
          <Button onClick={() => setDialog({ kind: "statement" })}><FileUp size={16} aria-hidden />Import statement</Button>
          <Button onClick={() => void save()} disabled={!data!.entries.length}><Download size={16} aria-hidden />Export month</Button>
          <Button variant="primary" onClick={() => setDialog({ kind: "entry" })}><Plus size={16} aria-hidden />Add</Button>
        </div>}
      </div>

      {error && !data ? <LoadError title="Couldn't open your notebook" error={error} onRetry={() => void reload()} />
        : !data ? <Loading />
        : !finance ? <CurrencyCard onPick={(currency) => act("currency", { currency })} />
        : (
          <FinanceContext.Provider value={finance}>
            <QuickNote />
            <div className={cn("flex flex-col gap-5 transition-opacity", stale && "opacity-50")}>
              <MonthBar state={data} onGo={go} />
              <Summary o={data.overview} />
              <Alerts o={data.overview} />
              <div className="grid items-start gap-5 min-[1080px]:grid-cols-[minmax(0,1.75fr)_minmax(0,1fr)]">
                <div className="flex min-w-0 flex-col gap-5"><Budget /><Entries key={data.overview.month} /></div>
                <div className="flex min-w-0 flex-col gap-5"><Bills /><Months onGo={go} /><Goals /><People /></div>
              </div>
            </div>
            <Dialogs dialog={dialog} onClose={() => setDialog(null)} />
          </FinanceContext.Provider>
        )}
    </div>
  );
}

const Loading = () => <><Skeleton className="h-12 rounded-xl" /><Skeleton className="h-32 rounded-[14px]" /><Skeleton className="h-80 rounded-[14px]" /></>;

/** One line, no form and no AI: "250 auto to college". */
function QuickNote() {
  const { act, show } = useFinance();
  const [text, setText] = useKept("finance.quick", "");
  const [busy, setBusy] = useState(false);
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!text.trim() || busy) return;
    setBusy(true);
    const done = await act<{ entries: MoneyEntry[] }>("quick", { text }, ({ entries: [entry] }) => ({
      title: `${entry.what}, ${show(entry.amount)}`, body: `${entry.kind === "income" ? "Came in" : "Spent"}: ${entry.category}`,
    }));
    setBusy(false);
    if (done) setText("");
  }
  return (
    <form onSubmit={submit} className="flex flex-col gap-1.5">
      <label htmlFor="quick" className="sr-only">Write something down</label>
      <div className="flex gap-2">
        <input id="quick" value={text} onChange={(e) => setText(e.target.value)} autoComplete="off" placeholder="250 auto to college"
          className="h-12 min-w-0 flex-1 rounded-xl border border-control bg-surface px-4 text-[16px] placeholder:text-muted focus:border-accent focus:outline-none focus:ring-3 focus:ring-accent/20" />
        <Button type="submit" variant="primary" size="lg" className="h-12 px-6" disabled={!text.trim() || busy}>{busy ? <Spinner /> : "Write down"}</Button>
      </div>
      <p className="text-[13px] text-muted">The amount and what it was for. Start with + for money that came in. Or tell Argus in a chat, in your own words.</p>
    </form>
  );
}

function MonthBar({ state, onGo }: { state: FinanceState; onGo: (m: string) => void }) {
  const { open } = useFinance();
  const m = state.overview.month;
  return (
    <div className="flex items-center gap-1">
      <IconButton label="Month before" disabled={m <= state.first} onClick={() => onGo(shiftMonth(m, -1))} className="-ml-2"><ChevronLeft size={19} /></IconButton>
      <h2 aria-live="polite" className="min-w-[9.5rem] text-center text-[18px] font-semibold tracking-[-0.01em]">{monthName(m)}</h2>
      <IconButton label="Next month" disabled={m >= state.now} onClick={() => onGo(shiftMonth(m, 1))}><ChevronRight size={19} /></IconButton>
      {m !== state.now && <Button variant="ghost" size="sm" onClick={() => onGo(state.now)}>This month</Button>}
      <Button variant="ghost" size="sm" className="ml-auto" title="Change the currency" aria-label={`Currency: ${state.currency}. Change it`} onClick={() => open({ kind: "currency" })}>{state.currency}</Button>
    </div>
  );
}

function Tile({ label, value, children, lead }: { label: string; value: string; children?: ReactNode; lead?: boolean }) {
  return (
    <div className={cn("flex min-w-0 flex-col px-5 py-4", lead && "bg-subtle")}>
      <div className="text-[13px] text-muted">{label}</div>
      <div className={cn("font-semibold tracking-[-0.02em] [overflow-wrap:anywhere]", lead ? "text-[34px] leading-tight min-[1080px]:text-[40px]" : "text-[24px] leading-snug")}>{value}</div>
      {children && <div className="mt-0.5 text-[13px] text-body">{children}</div>}
    </div>
  );
}

/** The one number that matters now, and the three behind it. */
function Summary({ o }: { o: MoneyOverview }) {
  const { show, whole, open } = useFinance();
  const before = o.before && (o.current ? o.before.spentByNow : o.before.spent);
  const gap = before === null ? null : o.spent - before;
  const taken = o.safe && [o.safe.billsToCome > 0 && `${show(o.safe.billsToCome)} of bills`, o.safe.forGoals > 0 && `${show(whole(o.safe.forGoals))} for your goals`].filter(Boolean).join(" and ");
  return (
    <Card className="grid overflow-hidden min-[620px]:grid-cols-2 min-[1080px]:grid-cols-[1.7fr_1fr_1fr_1fr]">
      {!o.current ? <Tile lead label="Left over" value={show(o.left)}>{o.setAside > 0 ? `After ${show(o.setAside)} put into goals` : "What came in, minus what you spent"}</Tile>
        : !o.safe ? <Tile lead label="Safe to spend" value="Not known yet">Write down your income, or <button className="font-medium underline underline-offset-3" onClick={() => open({ kind: "budget" })}>set a budget for the month</button>.</Tile>
        : <Tile lead label="Safe to spend" value={`${show(Math.max(0, whole(o.safe.perDay)))} a day`}>
            {o.safe.total > 0 ? `${show(whole(o.safe.total))} for ${o.safe.daysLeft} day${o.safe.daysLeft === 1 ? "" : "s"}` : `${show(-whole(o.safe.total))} short this month`}{taken && `, with ${taken} already taken off`}. {o.safe.becauseOf === "budget" ? "By your budget." : "By your income."}
          </Tile>}
      <Tile label="Spent" value={show(o.spent)}>{gap === null ? "Nothing to compare with yet" : gap === 0 ? "The same as last month" : `${show(Math.abs(gap))} ${gap > 0 ? "more" : "less"} than ${o.current ? "by this day last month" : "the month before"}`}</Tile>
      <Tile label="Came in" value={show(o.income)}>{o.safe && o.safe.incomeToCome > 0 ? `${show(o.safe.incomeToCome)} still to come` : null}</Tile>
      {o.current ? <Tile label="Month will end at" value={o.forecast ? `about ${show(whole(o.forecast))}` : "Too early to say"}>{o.budget ? `Your budget is ${show(o.budget.limit)}` : o.forecast ? "Spent, at this pace" : "From the 5th on"}</Tile>
        : <Tile label="Budget" value={o.budget ? show(o.budget.limit) : "None"}>{o.budget && (o.budget.left >= 0 ? `${show(o.budget.left)} under it` : `${show(-o.budget.left)} over it`)}</Tile>}
    </Card>
  );
}

function Alerts({ o }: { o: MoneyOverview }) {
  const [all, setAll] = useState(false);
  if (!o.alerts.length) return null;
  const shown = all ? o.alerts : o.alerts.slice(0, 3);
  const look = { bad: [AlertTriangle, "text-danger"], warn: [Clock, "text-gold"], info: [Info, "text-muted"] } as const;
  return (
    <Card aria-label="Worth knowing" className="px-5 py-3">
      <ul className="flex flex-col gap-1.5">
        {shown.map((a) => { const [Icon, color] = look[a.tone]; return <li key={a.text} className="flex items-start gap-2.5"><Icon size={17} className={cn("mt-0.5 shrink-0", color)} aria-hidden /><span className="min-w-0 [overflow-wrap:anywhere]">{a.text}</span></li>; })}
      </ul>
      {o.alerts.length > 3 && <button className="mt-2 text-[13px] text-muted underline underline-offset-3 hover:text-ink" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show ${o.alerts.length - 3} more`}</button>}
    </Card>
  );
}
