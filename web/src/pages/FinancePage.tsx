import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router";
import { Download, FileUp } from "lucide-react";
import type { FinanceProgress, FinanceState, PlanSuggestion } from "../api/types";
import { useApi, useToast } from "../lib/context";
import { cn, errorText } from "../lib/format";
import { peek, setQuery, usePoll, useQuery } from "../lib/query";
import { useKeptScroll } from "../lib/scroll";
import { agentColor, Button, LoadError, PageHeader, Skeleton } from "../components/ui";
import { ActivityTab } from "./finance/activity";
import { Assistant } from "./finance/assistant";
import { CurrencyCard, Dialogs } from "./finance/dialogs";
import { LookBack } from "./finance/lookback";
import { Overview } from "./finance/overview";
import { Plan } from "./finance/plan";
import { Savings } from "./finance/savings";
import { DRAFT, FILTER, FinanceContext, IDEA, moneyFormat, SEARCH, SHEET, TABS, THINKING, type Draft, type Finance, type FinanceDialog, type Tab } from "./finance/use";

const LOOKS = ["statement-look", "export", "ai-plan", "ai-sort"]; // these change nothing on the page
const VIEW = { overview: Overview, plan: Plan, savings: Savings, activity: ActivityTab, lookback: LookBack };
const NOW = "finance:";

/** Your money notebook. The numbers are worked out on this PC (plugins/finance); the assistant beside them only words and sorts. */
export function FinancePage() {
  const { api, storageChanged } = useApi();
  const toast = useToast();
  const [params, setParams] = useSearchParams();
  const tab = (params.get("tab") ?? "") in TABS ? (params.get("tab") as Tab) : "overview";
  const past = tab === "activity" || tab === "lookback" ? params.get("month") ?? "" : "";
  const now = useQuery(NOW, () => api.finance.state(""));
  const then = useQuery(`finance:${past}`, () => api.finance.state(past), { on: !!past, keep: true });
  const data = past ? then.data : now.data;
  const [dialog, setDialog] = useState<FinanceDialog | null>(null);
  const { ref: scroll, onScroll } = useKeptScroll<HTMLElement>(`/finance/${tab}`);

  // The month on screen when it is needed: Undo may be pressed after you moved on to another one.
  const refresh = useRef(async () => {});
  refresh.current = async () => { await Promise.all([now.reload(), past ? then.reload() : null]); };
  const reload = useCallback(() => refresh.current(), []);
  // Back at this tab: it may be another day, or Argus wrote something down in chat.
  useEffect(() => {
    const back = () => { if (document.visibilityState === "visible") void refresh.current(); };
    document.addEventListener("visibilitychange", back);
    return () => document.removeEventListener("visibilitychange", back);
  }, []);

  const act = useCallback<Finance["act"]>(async (action, body, done) => {
    try {
      const result = await api.finance.act<never>(action, body);
      if (!LOOKS.includes(action)) await reload();
      const change = (result as { change?: number }).change;
      if (done) toast({ ...(typeof done === "string" ? { title: done } : done(result)), action: change && action !== "undo" ? { label: "Undo", run: () => void undo(change) } : undefined });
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
      await reload();
    }
  }, [api, toast, reload]);

  // ---- the assistant: it works on the server, so it goes on while you are on another page
  const onProgress = useCallback((p: FinanceProgress) => {
    const old = peek<FinanceState>(NOW);
    if (old?.ai) setQuery(NOW, { ...old, ai: { ...old.ai, ...p } });
  }, []);
  const ai = now.data?.ai, working = !!ai && (ai.busy || ai.looking);
  usePoll(async () => {
    const p = await api.finance.act<FinanceProgress>("ai", {}).catch(() => null);
    if (!p) return;
    if (p.busy || p.looking) onProgress(p);
    else await reload(); // done: new entries, new words
  }, 900, working);
  const due = !!ai?.lookDue;
  useEffect(() => { if (due) api.finance.act<FinanceProgress>("ai-look", {}).then(onProgress, () => {}); }, [due, api, onProgress]);

  const go = useCallback<Finance["go"]>((to, where = {}) => {
    if (where.filter !== undefined || where.text !== undefined) { setQuery(FILTER, where.filter ?? ""); setQuery(SEARCH, where.text ?? ""); }
    const next: Record<string, string> = {};
    if (to !== "overview") next.tab = to;
    if (where.month && where.month !== peek<FinanceState>(NOW)?.now) next.month = where.month;
    setQuery(SHEET, false);
    setParams(next);
  }, [setParams]);

  const suggest = useCallback<Finance["suggest"]>(async (wish = "") => {
    go("plan");
    if (peek<boolean>(THINKING)) return;
    setQuery(THINKING, true);
    const d = peek<Draft>(DRAFT); // only what you wrote yourself is fixed; what a suggestion filled in is worked out again
    const idea = await act<PlanSuggestion>("ai-plan", { wish, ...(d?.typed.income ? { income: d.income } : {}), ...(d?.typed.save ? { save: d.save } : {}) });
    setQuery(THINKING, false);
    if (idea) setQuery(IDEA, idea);
  }, [act, go]);

  const press = useCallback<Finance["press"]>(async (a) => {
    if (a.suggest) void suggest();
    else if (a.go) go(a.go, a.go === "activity" ? { filter: a.filter ?? "", text: a.text ?? "" } : {});
    if (a.open === "goal") setDialog({ kind: "goal", id: a.id });
    if (a.open === "buy") setDialog({ kind: "buy", id: a.id! });
    if (a.open === "bill") setDialog({ kind: "bill", id: a.id, start: a.start });
    return a.action ? !!(await act(a.action, a.body ?? {}, () => ({ title: "Done", body: a.label }))) : false;
  }, [act, go, suggest]);

  const finance = useMemo<Finance | null>(() => data?.currency && now.data?.currency ? { state: data, now: now.data, today: now.data.today, ...moneyFormat(data.currency, data.decimals), act, open: setDialog, go, press, suggest } : null, [data, now.data, act, go, press, suggest]);

  async function save() {
    const done = await act<{ files: string[] }>("export", { month: data!.overview.month });
    if (!done) return;
    storageChanged();
    toast({ title: "Saved in storage/finance", body: done.files.map((f) => f.split("/")[1]).join(", ") });
  }

  const error = now.error && !now.data ? now.error : past && then.error && !then.data ? then.error : null;
  const View = VIEW[tab];
  const page = (
    <div style={agentColor("finance")} className="@container relative flex min-h-0 flex-1 animate-fade">
      <main ref={scroll} onScroll={onScroll} tabIndex={-1} className="min-h-0 min-w-0 flex-1 overflow-y-auto overscroll-contain outline-none [scrollbar-gutter:stable]">
        <div className="@container mx-auto flex max-w-[900px] flex-col gap-4.5 px-4 pb-28 pt-6 nav:px-7">
          <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
            <PageHeader title="Finance" description="Your own money notebook. It can't reach your bank or cards." />
            {finance && <div className="flex flex-wrap gap-2">
              <Button variant="ghost" title="Change the currency" aria-label={`Currency: ${finance.now.currency}. Change it`} onClick={() => setDialog({ kind: "currency" })}>{finance.now.currency}</Button>
              <Button onClick={() => setDialog({ kind: "statement" })}><FileUp size={16} aria-hidden />Import statement</Button>
              <Button onClick={() => void save()} disabled={!data!.entries.length} title="Save this month as a CSV and a report in storage/finance"><Download size={16} aria-hidden />Export</Button>
            </div>}
          </div>
          {error ? <LoadError title="Couldn't open your notebook" error={error} onRetry={() => void reload()} />
            : !now.data || !data ? <><Skeleton className="h-10 rounded-xl" /><Skeleton className="h-64 rounded-[14px]" /><Skeleton className="h-56 rounded-[14px]" /></>
            : !finance ? <CurrencyCard onPick={(currency) => act("currency", { currency })} />
            : <>
                <nav aria-label="Finance" className="flex shrink-0 gap-0.5 overflow-x-auto border-b border-line [scrollbar-width:none]">
                  {(Object.entries(TABS) as [Tab, string][]).map(([k, name]) => (
                    <button key={k} aria-current={k === tab ? "page" : undefined} onClick={() => go(k)} className={cn("-mb-px flex shrink-0 items-center gap-1.5 border-b-2 px-3 py-2.5 font-medium", k === tab ? "border-accent font-semibold" : "border-transparent text-muted hover:text-ink")}>
                      {name}{k === "activity" && finance.now.ai.unclear.length > 0 && <span className="min-w-[19px] rounded-full bg-gold px-1.5 text-center text-[12px] leading-[19px] text-surface" aria-label={`${finance.now.ai.unclear.length} to check`}>{finance.now.ai.unclear.length}</span>}
                    </button>
                  ))}
                </nav>
                <div key={tab} className={cn("flex flex-col gap-4.5 transition-opacity", past && then.stale && "opacity-50")}><View /></div>
              </>}
        </div>
      </main>
      {finance && <Assistant onProgress={onProgress} onReload={reload} />}
      {finance && <Dialogs dialog={dialog} onClose={() => setDialog(null)} />}
    </div>
  );
  return finance ? <FinanceContext.Provider value={finance}>{page}</FinanceContext.Provider> : page;
}
