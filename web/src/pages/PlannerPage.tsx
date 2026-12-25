import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router";
import { Bell, BellOff } from "lucide-react";
import type { PlannerState, Todo } from "../api/types";
import { useApi, useToast } from "../lib/context";
import { errorText } from "../lib/format";
import { peek, usePoll, useQuery } from "../lib/query";
import { useKeptScroll } from "../lib/scroll";
import { Button, LoadError, PageHeader, Skeleton } from "../components/ui";
import { TodoDialog } from "./planner/dialog";
import { ReachDialog } from "./planner/reach";
import { Todos } from "./planner/todos";
import { longDay, PlannerContext, type Planner } from "./planner/use";

const KEY = "planner";

/** Your to-dos. They are kept in one file on this PC (plugins/planner). The clock that reminds you is in web/backend/reminders.py. */
export function PlannerPage() {
  const { api } = useApi();
  const toast = useToast();
  const { data, error, reload } = useQuery(KEY, () => api.planner.state());
  const [editing, setEditing] = useState<Partial<Todo> | null>(null);
  const [reaching, setReaching] = useState(false);
  const [params, setParams] = useSearchParams();
  const { ref: scroll, onScroll } = useKeptScroll<HTMLElement>("/planner");
  const newest = useRef(reload);
  newest.current = reload;

  // Argus may have changed something in chat, or it is another minute: late ones move up.
  usePoll(async () => {
    const old = peek<PlannerState>(KEY), clock = new Date().toTimeString().slice(0, 5);
    const v = await api.planner.act<{ version: number }>("version", {}).catch(() => null);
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
      if (done) toast({ ...(typeof done === "string" ? { title: done } : done(result)), action: change ? { label: "Undo", run: () => void undo(change) } : undefined });
      return result;
    } catch (e) {
      toast({ title: "That didn't work", body: errorText(e), tone: "error" });
      return null;
    }
    async function undo(change: number) {
      try {
        await api.planner.act("undo", { change });
        toast({ title: "Undone" });
      } catch (e) {
        toast({ title: "Couldn't undo it", body: errorText(e), tone: "error" });
      }
      await newest.current();
    }
  }, [api, toast]);
  const planner = useMemo<Planner | null>(() => data ? { state: data, act, edit: setEditing, reload } : null, [data, act, reload]);

  // A click on a notification opens /planner?todo=3.
  const wanted = Number(params.get("todo"));
  useEffect(() => {
    if (!wanted || !data) return;
    const t = [...data.todos, ...data.done].find((x) => x.id === wanted);
    if (t) setEditing(t);
    setParams({}, { replace: true });
  }, [wanted, data, setParams]);
  const reach = data?.reach, silent = !!reach && !reach.pc && !reach.email, trouble = !!reach && !silent && Object.keys(reach.problems).length > 0;

  return (
    <main ref={scroll} onScroll={onScroll} tabIndex={-1} className="min-h-0 flex-1 animate-fade overflow-y-auto overscroll-contain outline-none [scrollbar-gutter:stable]">
      <div className="mx-auto flex max-w-[900px] flex-col gap-4.5 px-4 pb-16 pt-6 nav:px-7">
        <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
          <PageHeader title="Planner" description={data ? longDay(data.today) : "Your to-dos"} />
          {planner && <Button onClick={() => setReaching(true)}>{silent ? <BellOff size={16} aria-hidden /> : <Bell size={16} aria-hidden />}{silent ? "Reminders are off" : "How I'm reminded"}{trouble && <span className="h-2 w-2 rounded-full bg-gold" role="img" aria-label="Something needs a look" />}</Button>}
        </div>
        {error && !data ? <LoadError title="Couldn't open your planner" error={error} onRetry={() => void reload()} />
          : !planner ? <><Skeleton className="h-24 rounded-[14px]" /><Skeleton className="h-56 rounded-[14px]" /></>
          : <PlannerContext.Provider value={planner}><Todos />{reaching && <ReachDialog onClose={() => setReaching(false)} />}{editing && <TodoDialog todo={editing} onClose={() => setEditing(null)} />}</PlannerContext.Provider>}
      </div>
    </main>
  );
}
