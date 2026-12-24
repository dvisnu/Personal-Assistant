import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { ShieldCheck, Sparkles, X } from "lucide-react";
import type { AgentId, AgentInfo } from "../api/types";
import { useWorking } from "../chat/store";
import { Logo } from "../components/Logo";
import { useChats } from "../components/Shell";
import { agentColor, AgentTile, CardTitle, LoadError, Meter, PageHeader, Skeleton } from "../components/ui";
import { useApi } from "../lib/context";
import { cn } from "../lib/format";
import { useKept, usePoll, useQuery } from "../lib/query";
import { useKeptScroll } from "../lib/scroll";
import { Details } from "./agents/Details";
import { LANES } from "./agents/info";

const SIDE_BY_SIDE = 980; // px the page needs to show the team and one agent next to each other
const plural = (n: number, w: string) => `${n} ${w}${n === 1 ? "" : "s"}`;

/** Argus on top, the team below it in three groups, and one agent up close on the right. */
export function AgentsPage() {
  const { api } = useApi();
  const { store } = useChats();
  const { data: agents, error, reload } = useQuery("agents", () => api.agents.list());
  const [selected, setSelected] = useKept<AgentId>("agents.selected", "argus");
  const [open, setOpen] = useKept("agents.open", false); // on small screens the details slide over the team
  const working = useWorking(store);
  const { ref: team, onScroll } = useKeptScroll<HTMLDivElement>(agents ? "agents" : "agents.loading");
  const page = useRef<HTMLElement>(null);
  const [wide, setWide] = useState(true);
  const agent = agents?.find((a) => a.id === selected) ?? agents?.[0];

  useLayoutEffect(() => {
    const ro = new ResizeObserver(([e]) => setWide(e.contentRect.width >= SIDE_BY_SIDE));
    ro.observe(page.current!);
    return () => ro.disconnect();
  }, []);

  const close = useCallback(() => {
    setOpen(false);
    team.current?.querySelector<HTMLElement>('[aria-pressed="true"]')?.focus({ preventScroll: true });
  }, [setOpen, team]);
  const over = open && !wide;
  useEffect(() => {
    if (!over) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape" && !document.querySelector("dialog:modal")) close(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [over, close]);

  const pick = (id: AgentId) => { setSelected(id); setOpen(true); };

  return (
    <main ref={page} className="relative flex min-h-0 flex-1 animate-fade overflow-hidden">
      <div ref={team} onScroll={onScroll} inert={over} className="@container/team min-w-0 flex-1 overflow-y-auto overscroll-contain [scrollbar-gutter:stable]">
        <div className="mx-auto flex max-w-[1040px] flex-col px-4 pb-11 pt-6 @min-[590px]/team:px-6">
          <PageHeader title="Agents" description="Who does what, which model they run on, and what each one is allowed to touch." />
          {error && !agents ? <LoadError title="Couldn't load the agents" error={error} onRetry={() => void reload()} />
            : !agents ? <div className="mt-5 flex flex-col gap-10"><Skeleton className="h-24 rounded-2xl" /><div className="grid gap-4 @min-[590px]/team:grid-cols-3">{[1, 2, 3].map((i) => <Skeleton key={i} className="h-80 rounded-[14px]" />)}</div></div>
            : <Team agents={agents} selected={agent!.id} working={working} onPick={pick} />}
          <House />
        </div>
      </div>

      {agent && <>
        {!wide && <div onClick={close} className={cn("absolute inset-0 z-[6] bg-black/40 transition-opacity duration-300", !over && "pointer-events-none opacity-0")} />}
        <section aria-label="Agent details" inert={!wide && !over}
          className={cn("bg-surface", wide ? "w-[clamp(376px,36%,480px)] shrink-0 border-l border-line"
            : cn("absolute inset-y-0 right-0 z-[7] w-[min(480px,100%)] shadow-2xl shadow-black/40 transition-[translate,visibility] duration-400 ease-spring", !over && "invisible translate-x-[104%]"))}>
          <Details agent={agent} closable={!wide} onClose={close} />
        </section>
      </>}
    </main>
  );
}

function Team({ agents, selected, working, onPick }: { agents: AgentInfo[]; selected: AgentId; working: AgentId[]; onPick: (id: AgentId) => void }) {
  const argus = agents.find((a) => a.id === "argus");
  const known = LANES.flatMap((l) => l.agents);
  const others = agents.filter((a) => a.id !== "argus" && !known.includes(a.id)).map((a) => a.id); // a new agent this page doesn't know yet
  const lanes = [...LANES, ...(others.length ? [{ title: "Other", about: "New on the team", agents: others }] : [])];
  return <>
    {argus && (
      <button onClick={() => onPick("argus")} aria-pressed={selected === "argus"}
        className="mt-5 flex items-center gap-4 rounded-2xl bg-accent px-5 py-4 text-left text-on-accent transition-[scale,box-shadow] duration-300 ease-spring active:scale-[0.99] aria-pressed:shadow-[0_0_0_3px_var(--color-ground),0_0_0_5px_var(--color-accent)]">
        <Logo kind={working.includes("argus") ? "working" : "short"} className="h-[52px] w-[52px] shrink-0" />
        <span className="min-w-0 flex-1"><b className="text-[20px] font-semibold tracking-[-0.01em]">{argus.name}</b><span className="block opacity-85">{argus.job}</span></span>
        <span className="hidden shrink-0 text-right text-[13px] opacity-85 @min-[590px]/team:block"><b className="block font-semibold">{argus.models[0]?.split(" · ")[0]}</b>{plural(argus.tools.length, "tool")}</span>
      </button>
    )}
    <Wires lanes={lanes.map((l) => l.agents)} selected={selected} working={working} />
    <div data-lanes className="mt-4 grid items-start gap-3 @min-[590px]/team:mt-0 @min-[590px]/team:auto-cols-fr @min-[590px]/team:grid-flow-col @min-[800px]/team:gap-4">
      {lanes.map((l) => (
        <section key={l.title} className="overflow-hidden rounded-[14px] border border-line bg-surface">
          <header className="bg-subtle px-4 py-3"><h2 className="text-[15px] font-semibold leading-tight">{l.title}</h2><p className="text-[13px] text-muted">{l.about}</p></header>
          {l.agents.map((id) => {
            const a = agents.find((x) => x.id === id);
            return a && <Row key={id} agent={a} active={selected === id} working={working.includes(id)} onPick={() => onPick(id)} />;
          })}
        </section>
      ))}
    </div>
  </>;
}

function Row({ agent: a, active, working, onPick }: { agent: AgentInfo; active: boolean; working: boolean; onPick: () => void }) {
  return (
    <button style={agentColor(a.id)} onClick={onPick} aria-pressed={active}
      className={cn("group grid w-full grid-cols-[34px_1fr] items-center gap-x-3 gap-y-0.5 border-t border-line px-4 py-3.5 text-left transition-colors focus-visible:-outline-offset-3", active ? "bg-(--c)/9" : "hover:bg-subtle")}>
      <AgentTile agent={a.id} className={cn("transition-[scale,background-color,color] duration-300 ease-spring group-hover:scale-[1.08]", active && "bg-(--c)! text-surface!")} />
      <span className="min-w-0"><b className="block text-[15px] font-semibold capitalize leading-tight">{a.name}</b><span className="block text-[13px] leading-tight text-muted first-letter:uppercase">{a.subtitle}</span></span>
      <span className="col-span-2 mt-1.5 line-clamp-3 leading-snug text-body">{a.job}</span>
      <span className="col-span-2 mt-1 flex flex-wrap justify-between gap-x-2.5 text-[13px] text-muted">
        <span>{a.models[0]?.split(" · ")[0]}</span>
        {working ? <span className="flex items-center gap-1.5 font-semibold text-(--c)"><span className="h-2 w-2 animate-pulse-dot rounded-full bg-(--c)" aria-hidden />Working now</span> : <span>{plural(a.tools.length, "tool")}</span>}
      </span>
    </button>
  );
}

/** Lines from Argus down to each group. The one to the agent you picked is coloured in, and one to an agent at work moves. */
function Wires({ lanes, selected, working }: { lanes: AgentId[][]; selected: AgentId; working: AgentId[] }) {
  const ref = useRef<SVGSVGElement>(null);
  const [{ width, xs }, setSize] = useState<{ width: number; xs: number[] }>({ width: 0, xs: [] });
  useLayoutEffect(() => {
    const svg = ref.current!, grid = svg.parentElement!.querySelector("[data-lanes]")!;
    const measure = () => {
      const left = svg.getBoundingClientRect().x;
      setSize({ width: svg.clientWidth, xs: [...grid.children].map((l) => { const b = l.getBoundingClientRect(); return b.x - left + b.width / 2; }) });
    };
    const ro = new ResizeObserver(measure);
    ro.observe(svg);
    return () => ro.disconnect();
  }, [lanes.length]);

  const mid = width / 2, r = 12;
  const path = (x: number) => {
    const s = Math.sign(x - mid);
    return Math.abs(x - mid) < 2 * r ? `M${mid} 0V42` : `M${mid} 0V${21 - r}Q${mid} 21 ${mid + s * r} 21H${x - s * r}Q${x} 21 ${x} ${21 + r}V42`;
  };
  const laneOf = (a: AgentId) => lanes.findIndex((l) => l.includes(a));
  const busy = working.filter((a) => laneOf(a) >= 0);
  return (
    <svg ref={ref} className="hidden h-[42px] w-full overflow-visible fill-none @min-[590px]/team:block" aria-hidden>
      {width > 0 && <>
        {xs.map((x, i) => <path key={i} d={path(x)} className="stroke-control" strokeWidth={1.5} />)}
        {laneOf(selected) >= 0 && !busy.includes(selected) && <path key={selected} pathLength={1} d={path(xs[laneOf(selected)])} style={agentColor(selected)} strokeWidth={3} strokeLinecap="round" strokeDasharray={1} className="animate-draw stroke-(--c)" />}
        {busy.map((a) => <path key={`busy-${a}`} pathLength={1} d={path(xs[laneOf(a)])} style={agentColor(a)} strokeWidth={3} strokeLinecap="round" strokeDasharray=".06 .05" className="animate-flow stroke-(--c)" />)}
      </>}
    </svg>
  );
}

/** What holds for the whole team: guards, skills, and how much of the free model limits is used. */
function House() {
  const { api } = useApi();
  const { data: guards } = useQuery("guards", () => api.agents.guards());
  const { data: skills } = useQuery("skills", () => api.agents.skills());
  const { data: budget, reload } = useQuery("budget", () => api.agents.budget());
  usePoll(reload, 5000);
  return (
    <div className="mt-9 grid items-start gap-x-8 gap-y-7 @min-[590px]/team:grid-cols-[minmax(0,1.7fr)_minmax(0,1fr)]">
      <section>
        <CardTitle>Safety guards</CardTitle>
        <p className="mb-3.5 text-muted">Rules that hold for every agent, whatever it's asked.</p>
        <ul className="grid gap-x-6 gap-y-3.5 @min-[720px]/team:grid-cols-2">
          {guards?.map((g) => (
            <li key={g.name} className="flex gap-2.5">
              {g.active ? <ShieldCheck size={18} className="mt-px shrink-0 text-ok" aria-label="on" /> : <X size={18} className="mt-px shrink-0 text-danger" aria-label="off" />}
              <div className="min-w-0"><b className="font-semibold">{g.name}</b><div className="text-muted">{g.description}</div></div>
            </li>
          ))}
        </ul>
      </section>
      <div className="flex flex-col gap-6">
        <section>
          <CardTitle>Skills</CardTitle>
          {skills?.map((s) => (
            <div key={s.name} className="mt-2.5 flex gap-2.5"><Sparkles size={17} className="mt-0.5 shrink-0 text-gold" aria-hidden /><div className="min-w-0"><div className="font-mono text-[13px]">{s.name}</div><div className="text-muted">{s.description}</div></div></div>
          ))}
          <p className="mt-3 border-t border-line pt-2.5 text-[13px] text-muted">Coming later: always-on gateway and scheduled jobs (Phase 7).</p>
        </section>
        <section aria-label="Model budget">
          <CardTitle>Model budget</CardTitle>
          <div className="mb-2 mt-2.5 flex flex-col gap-3">{budget?.map((l) => <Meter key={l.id} label={l.label} used={l.used} limit={l.limit} unit={l.per === "minute" ? "per min" : "today"} />) ?? <Skeleton className="h-8" />}</div>
          <p className="text-[13px] text-muted">If a model is busy or down, the agent's backups take over. You pick them on the Models page.</p>
        </section>
      </div>
    </div>
  );
}
