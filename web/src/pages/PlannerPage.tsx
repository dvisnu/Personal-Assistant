import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router";
import { Bell, BellOff } from "lucide-react";
import { SideChat } from "../chat/SideChat";
import type { PlannerState, Todo } from "../api/types";
import { useApi, useToast } from "../lib/context";
import { errorText } from "../lib/format";
import { cn } from "../lib/format";
import { peek, useKept, usePoll, useQuery } from "../lib/query";
import { useKeptScroll } from "../lib/scroll";
import { Button, LoadError, PageHeader, Skeleton } from "../components/ui";
import { TodoDialog } from "./planner/dialog";
import { Jobs, OPEN_JOB } from "./planner/jobs";
import { ReachDialog } from "./planner/reach";
import { Todos } from "./planner/todos";
import { longDay, PlannerContext, type Planner, type Said } from "./planner/use";

const KEY = "planner";

const TABS = { todos: "To-do", jobs: "Scheduled jobs" };

/** Your to-dos, and what Argus does by itself (plugins/planner). The clocks are in web/backend: reminders.py and jobs.py. */
export function PlannerPage() {
  const { api } = useApi();
  const toast = useToast();
  const { data, error, reload } = useQuery(KEY, () => api.planner.state());
  const [editing, setEditing] = useState<Partial<Todo> | null>(null);
  const [reaching, setReaching] = useState(false);
  const [tab, setTab] = useKept<keyof typeof TABS>("planner.tab", "todos");
  const [, setOpenJob] = useKept<number | null>(OPEN_JOB, null);
  const [ask, setAsk] = useState({ text: "", n: 0 });
  const [params, setParams] = useSearchParams();
  const { ref: scroll, onScroll } = useKeptScroll<HTMLElement>("/planner");
  const newest = useRef(reload);
  newest.current = reload;

  // Argus may have changed something in chat, or it is another minute: late ones move up.
  usePoll(async () => {
    const old = peek<PlannerState>(KEY), clock = new Date().toTimeString().slice(0, 5);
    const v = await api.planner.act<{ version: string }>("version", {}).catch(() => null);
    if (old && (v && v.version !== old.version || clock !== old.now)) await newest.current();
  }, 5000, !!data);
  useEffect(() => {
    const back = () => { if (document.visibilityState === "visible") void newest.current(); };
    document.addEventListener("visibilitychange", back);
    return () => document.removeEventListener("visibilitychange", back);
  }, []);

  const act = useCallback<Planner["act"]>(async (action, body, done) => {
    try {
      const result = await api.planner.act(action, body);
      await newest.current();
      const change = result.change;
      if (done) {
        const { undo: back, ...said }: Said = typeof done === "string" ? { title: done } : typeof done === "function" ? done(result) : done;
        toast({ ...said, action: back ? { label: "Undo", run: () => void undo(...back) } : change ? { label: "Undo", run: () => void undo("undo", { change }) } : undefined });
      }
      return result;
    } catch (e) {
      toast({ title: "That didn't work", body: errorText(e), tone: "error" });
      return null;
    }
    async function undo(what: string, how: Record<string, unknown>) {
      try {
        await api.planner.act(what, how);
        toast({ title: "Undone" });
      } catch (e) {
        toast({ title: "Couldn't undo it", body: errorText(e), tone: "error" });
      }
      await newest.current();
    }
  }, [api, toast]);
  const planner = useMemo<Planner | null>(() => data ? { state: data, act, edit: setEditing, reload, say: (text) => setAsk((a) => ({ text, n: a.n + 1 })) } : null, [data, act, reload]);

  // A click on a notification opens /planner?todo=3 or /planner?job=3.
  const wanted = Number(params.get("todo")), wantedJob = Number(params.get("job"));
  useEffect(() => {
    if (!(wanted || wantedJob) || !data) return;
    const t = [...data.todos, ...data.done].find((x) => x.id === wanted);
    setTab(wantedJob ? "jobs" : "todos");
    if (t) setEditing(t);
    if (wantedJob) setOpenJob(wantedJob);
    setParams({}, { replace: true });
  }, [wanted, wantedJob, data, setParams, setTab, setOpenJob]);
  const need = data?.jobs.filter((j) => j.runs.some((r) => r.state === "asks")).length ?? 0;
  const reach = data?.reach, silent = !!reach && !reach.pc && !reach.email, trouble = !!reach && !silent && Object.keys(reach.problems).length > 0;

  return (
    <div className="@container relative flex min-h-0 flex-1 animate-fade">
    <main ref={scroll} onScroll={onScroll} tabIndex={-1} className="min-h-0 min-w-0 flex-1 overflow-y-auto overscroll-contain outline-none [scrollbar-gutter:stable]">
      <div className="mx-auto flex max-w-[900px] flex-col gap-4.5 px-4 pb-28 pt-6 nav:px-7">
        <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
          <PageHeader title="Planner" description={data ? longDay(data.today) : "Your to-dos"} />
          {planner && <Button onClick={() => setReaching(true)}>{silent ? <BellOff size={16} aria-hidden /> : <Bell size={16} aria-hidden />}{silent ? "Reminders are off" : "How I'm reminded"}{trouble && <span className="h-2 w-2 rounded-full bg-gold" role="img" aria-label="Something needs a look" />}</Button>}
        </div>
        {error && !data ? <LoadError title="Couldn't open your planner" error={error} onRetry={() => void reload()} />
          : !planner ? <><Skeleton className="h-24 rounded-[14px]" /><Skeleton className="h-56 rounded-[14px]" /></>
          : <PlannerContext.Provider value={planner}>
            <nav aria-label="Planner" className="flex shrink-0 gap-0.5 border-b border-line">
              {(Object.entries(TABS) as [keyof typeof TABS, string][]).map(([k, name]) => (
                <button key={k} aria-current={k === tab ? "page" : undefined} onClick={() => setTab(k)} className={cn("-mb-px flex items-center gap-1.5 border-b-2 px-3 py-2.5 font-medium", k === tab ? "border-accent font-semibold" : "border-transparent text-muted hover:text-ink")}>
                  {name}{k === "jobs" && need > 0 && <span className="min-w-[19px] rounded-full bg-gold px-1.5 text-center text-[12px] leading-[19px] text-surface" aria-label={`${need} waiting for you`}>{need}</span>}
                </button>
              ))}
            </nav>
            {tab === "jobs" ? <Jobs /> : <Todos />}{reaching && <ReachDialog onClose={() => setReaching(false)} />}{editing && <TodoDialog todo={editing} onClose={() => setEditing(null)} />}</PlannerContext.Provider>}
      </div>
    </main>
    {planner && <SideChat name="planner" title="Argus" hint="To-dos and scheduled jobs" placeholder="Add a to-do, or schedule a job" ask={ask} onAnswered={reload}
      ideas={["What do I have to do this week?", "Remind me to call Mum on Sunday at 11", "Every weekday at 8, tell me the weather in Chennai and my calendar"]}
      intro={<><p>Tell me what you have to do, and I'll remind you.</p><p className="mt-2">Or tell me what <b className="font-semibold text-ink">I</b> should do and when, like sending an email at 14:00. I'll show you an example first, and it only starts after your yes.</p></>} />}
    </div>
  );
}
