import { useEffect, useRef, type KeyboardEvent, type ReactNode } from "react";
import { Link } from "react-router";
import { motion } from "motion/react";
import { HelpCircle, MessageSquare, ShieldAlert, ShieldCheck, SlidersHorizontal, X, Zap, type LucideIcon } from "lucide-react";
import type { AgentInfo } from "../../api/types";
import { agentColor, AgentTile, Code, CopyButton, IconButton } from "../../components/ui";
import { cn } from "../../lib/format";
import { useKept } from "../../lib/query";
import { READS_YOUR_FILES, TOOLS, TRY } from "./info";
import { Soul } from "./Soul";

const TABS = ["overview", "tools", "instructions"] as const;
type Tab = (typeof TABS)[number];
const RANK = ["Main", "Backup", "Second backup", "Third backup"];

/** One agent up close. */
export function Details({ agent, onClose, closable }: { agent: AgentInfo; onClose: () => void; closable: boolean }) {
  const [tab, setTab] = useKept<Tab>("agents.tab", "overview");
  const tabs = useRef<HTMLDivElement>(null);
  const body = useRef<HTMLDivElement>(null);
  useEffect(() => { body.current?.scrollTo(0, 0); }, [agent.id, tab]);

  function onKey(e: KeyboardEvent) {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (!step) return;
    e.preventDefault();
    const next = (TABS.indexOf(tab) + step + TABS.length) % TABS.length;
    setTab(TABS[next]);
    (tabs.current?.children[next] as HTMLElement).focus();
  }

  return (
    <div style={agentColor(agent.id)} className="flex h-full flex-col">
      <div className="flex shrink-0 items-center gap-3.5 px-6 pb-4 pt-5">
        <AgentTile agent={agent.id} size={48} className="bg-(--c)! text-surface!" />
        <div className="min-w-0 flex-1">
          <h2 className="text-[24px] font-semibold capitalize leading-tight tracking-[-0.02em]">{agent.name}</h2>
          <p className="text-muted first-letter:uppercase">{agent.subtitle}</p>
        </div>
        {closable && <IconButton label="Close details" onClick={onClose}><X size={19} /></IconButton>}
      </div>

      <div ref={tabs} role="tablist" aria-label={agent.name} onKeyDown={onKey} className="mx-6 grid shrink-0 grid-cols-3 rounded-[11px] bg-rail p-[3px]">
        {TABS.map((t) => (
          <button key={t} role="tab" id={`tab-${t}`} aria-controls="agent-panel" aria-selected={tab === t} tabIndex={tab === t ? 0 : -1} onClick={() => setTab(t)}
            className={cn("relative h-[34px] rounded-lg text-[13px] capitalize transition-colors", tab === t ? "font-semibold text-ink" : "font-medium text-muted hover:text-ink")}>
            {tab === t && <motion.span layoutId="agent-tab" transition={{ type: "spring", bounce: 0.2, visualDuration: 0.35 }} className="absolute inset-0 rounded-lg bg-surface shadow-sm shadow-black/20" aria-hidden />}
            <span className="relative">{t}{t === "tools" && ` (${agent.tools.length})`}</span>
          </button>
        ))}
      </div>

      <div ref={body} id="agent-panel" role="tabpanel" aria-labelledby={`tab-${tab}`} tabIndex={0} className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-6 pb-8 pt-5 focus-visible:-outline-offset-2">
        <div key={`${agent.id}${tab}`} className="flex animate-rise flex-col gap-6">
          {tab === "overview" ? <Overview agent={agent} /> : tab === "tools" ? <Tools names={agent.tools} /> : <Instructions agent={agent} />}
        </div>
      </div>
    </div>
  );
}

function Part({ title, icon: Icon, children }: { title: string; icon?: LucideIcon; children: ReactNode }) {
  return <section><h3 className="mb-2 flex items-center gap-2 font-semibold">{Icon && <Icon size={16} aria-hidden />}{title}</h3>{children}</section>;
}

function Overview({ agent }: { agent: AgentInfo }) {
  return <>
    <p className="text-[16px]">{agent.job}</p>
    <Part title="Model, then its backups">
      <ol>
        {agent.models.map((m, i) => {
          const [name, ...from] = m.split(" · ");
          return (
            <li key={m} className="grid grid-cols-[108px_1fr] gap-x-3 border-t border-line py-2 first:border-0 first:pt-0">
              <span className="text-[13px] leading-[21px] text-muted">{RANK[i] ?? "Backup"}</span>
              <span><b className={i ? "font-medium" : "font-semibold"}>{name}</b>{from.length > 0 && <span className="block text-[13px] text-muted">{from.join(", ")}</span>}</span>
            </li>
          );
        })}
      </ol>
      {READS_YOUR_FILES.includes(agent.id) && !agent.models.some((m) => m.includes("Google")) && (
        <div className="mb-2.5 mt-1 flex items-start gap-2 rounded-[10px] border border-line bg-subtle px-3 py-2 text-[13px] text-body"><ShieldCheck size={17} className="shrink-0 text-ok" aria-hidden />No Gemini: this agent reads your files.</div>
      )}
      <Link to="/models" className="mt-1 inline-flex h-[38px] items-center gap-2 rounded-[9px] border border-control px-3.5 text-[13px] font-medium transition-colors hover:border-muted hover:bg-subtle"><SlidersHorizontal size={16} aria-hidden />Change models</Link>
    </Part>
    <Part title="Try asking">
      <div className="overflow-hidden rounded-xl border border-line">
        {TRY[agent.id].map((t) => (
          <Link key={t} to={`/chat?ask=${encodeURIComponent(t)}`} className="group flex items-center justify-between gap-2.5 border-t border-line px-3.5 py-2.5 transition-colors first:border-0 hover:bg-subtle focus-visible:-outline-offset-2">
            {t}<MessageSquare size={16} className="shrink-0 text-muted transition-[translate,color] duration-300 ease-spring group-hover:translate-x-0.5 group-hover:text-ink" aria-hidden />
          </Link>
        ))}
      </div>
    </Part>
  </>;
}

function Tools({ names }: { names: string[] }) {
  const list = (some: string[]) => (
    <ul>{some.map((t) => (
      <li key={t} className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5 border-t border-line py-2 first:border-0">{TOOLS[t] && <span>{TOOLS[t].does}</span>}<Code>{t}</Code></li>
    ))}</ul>
  );
  const free = names.filter((t) => TOOLS[t] && !TOOLS[t].asks), asks = names.filter((t) => TOOLS[t]?.asks), other = names.filter((t) => !TOOLS[t]);
  return <>
    {free.length > 0 && <Part title="Does straight away" icon={Zap}>{list(free)}</Part>}
    {asks.length > 0 && <Part title="Asks you first" icon={ShieldAlert}>{list(asks)}</Part>}
    {other.length > 0 && <Part title="No description yet" icon={HelpCircle}>{list(other)}</Part>}
  </>;
}

function Instructions({ agent }: { agent: AgentInfo }) {
  return <>
    <div>
      <div className="flex items-center justify-between gap-2"><span className="font-mono text-[13px] [overflow-wrap:anywhere]">{agent.soulPath}</span><CopyButton text={() => agent.soul} className="-mr-2.5" /></div>
      <p className="text-[13px] text-muted">Read-only here. Edit it in the repo, then run <Code>scripts/deploy.py</Code>.</p>
    </div>
    <Soul text={agent.soul} />
  </>;
}
