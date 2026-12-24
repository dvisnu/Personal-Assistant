import { Fragment, useRef, type ReactNode } from "react";
import { Check, FileCode2, Sparkles } from "lucide-react";
import type { AgentId } from "../api/types";
import { useApi } from "../lib/context";
import { cn } from "../lib/format";
import { useKept, useQuery } from "../lib/query";
import { AGENT_DOT, AGENT_TEXT, Button, Card, CardTitle, LoadError, PageHeader, Skeleton } from "../components/ui";
import { BudgetCard } from "../chat/TracePanel";

/** Inline `code` and **bold** inside one line of SOUL.md. */
function inline(text: string): ReactNode {
  return text.split(/(`[^`]+`|\*\*[^*]+\*\*)/g).map((p, i) =>
    p.startsWith("`") ? <code key={i} className="rounded bg-[#f1f2f5] px-1 font-mono text-[12px]">{p.slice(1, -1)}</code>
    : p.startsWith("**") ? <b key={i}>{p.slice(2, -2)}</b>
    : <Fragment key={i}>{p}</Fragment>);
}

/** Just enough Markdown for SOUL.md files: headings, bullets, numbered steps, paragraphs. */
function Soul({ text }: { text: string }) {
  const blocks: ReactNode[] = [];
  let list: { ordered: boolean; items: string[] } | null = null;
  const flush = () => {
    if (!list) return;
    const L = list.ordered ? "ol" : "ul";
    blocks.push(<L key={blocks.length} className={cn("flex flex-col gap-1 pl-5", list.ordered ? "list-decimal" : "list-disc")}>{list.items.map((t, i) => <li key={i}>{inline(t)}</li>)}</L>);
    list = null;
  };
  for (const raw of text.split("\n")) {
    const line = raw.trimEnd();
    const bullet = line.match(/^\s*[-*]\s+(.*)/);
    const num = line.match(/^\s*\d+\.\s+(.*)/);
    if (bullet || num) {
      const ordered = !!num;
      if (list && list.ordered !== ordered) flush();
      list ??= { ordered, items: [] };
      list.items.push((bullet ?? num)![1]);
      continue;
    }
    if (/^\s+\S/.test(line) && list) { list.items[list.items.length - 1] += " " + line.trim(); continue; }
    flush();
    if (!line) continue;
    if (line.startsWith("# ")) blocks.push(<h3 key={blocks.length} className="font-display text-[18px] font-semibold">{line.slice(2)}</h3>);
    else if (line.startsWith("## ")) blocks.push(<h4 key={blocks.length} className="mt-2 font-display text-[14px] font-semibold">{line.slice(3)}</h4>);
    else blocks.push(<p key={blocks.length}>{inline(line)}</p>);
  }
  flush();
  return <div className="flex flex-col gap-2 text-[13px] leading-relaxed text-body">{blocks}</div>;
}

export function AgentsPage() {
  const { api } = useApi();
  const { data: agents, error, reload } = useQuery("agents", () => api.agents.list());
  const { data: guards } = useQuery("guards", () => api.agents.guards());
  const { data: skills } = useQuery("skills", () => api.agents.skills());
  const [selected, setSelected] = useKept<AgentId>("agents.selected", "files");
  const instructions = useRef<HTMLDivElement>(null);

  const soul = agents?.find((a) => a.id === selected);

  function view(id: AgentId) {
    setSelected(id);
    // the text is below the table, often off screen: without this the button seems to do nothing
    const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
    instructions.current?.scrollIntoView({ block: "nearest", behavior: calm ? "auto" : "smooth" });
  }

  if (error && !agents) return <LoadError title="Couldn't load the agents" error={error} onRetry={() => void reload()} />;

  return (
    <div className="flex flex-col gap-5 px-5 py-6 sm:px-7">
      <PageHeader title="Agents" description="Who does what, which model they run on, and what each one is allowed to touch." />

      <div className="overflow-x-auto rounded-xl border border-line bg-surface">
        <table className="w-full min-w-[860px] border-separate border-spacing-0 text-[13px]">
          <thead>
            <tr className="text-left text-[12px] text-muted">
              <th scope="col" className="w-[14%] border-b border-line bg-subtle px-3.5 py-2.5 font-semibold">Agent</th>
              <th scope="col" className="w-[26%] border-b border-line bg-subtle px-3.5 py-2.5 font-semibold">Job</th>
              <th scope="col" className="w-[24%] border-b border-line bg-subtle px-3.5 py-2.5 font-semibold">Model, then fallbacks</th>
              <th scope="col" className="w-[24%] border-b border-line bg-subtle px-3.5 py-2.5 font-semibold">Tools</th>
              <th scope="col" className="w-[12%] border-b border-line bg-subtle px-3.5 py-2.5 font-semibold">Instructions</th>
            </tr>
          </thead>
          <tbody>
            {!agents ? [1, 2, 3, 4, 5, 6, 7].map((i) => <tr key={i}><td colSpan={5} className="px-3.5 py-3"><Skeleton className="h-8" /></td></tr>) : agents.map((a) => (
              <tr key={a.id} className={cn("group align-top transition-colors", selected === a.id ? "bg-subtle" : "hover:bg-subtle")}>
                <th scope="row" className="border-b border-line-soft px-3.5 py-3 text-left font-normal group-last:border-0">
                  <div className="flex items-center gap-2"><span className={cn("h-2 w-2 rounded-full", AGENT_DOT[a.id])} aria-hidden /><b className={AGENT_TEXT[a.id]}>{a.name}</b></div>
                  <div className="pl-4 text-[12px] text-muted">{a.subtitle}</div>
                </th>
                <td className="border-b border-line-soft px-3.5 py-3 group-last:border-0">{a.job}</td>
                <td className="border-b border-line-soft px-3.5 py-3 group-last:border-0">
                  <ol className="flex flex-col gap-0.5">
                    {a.models.map((m, i) => <li key={m} className={i === 0 ? "font-medium" : "text-muted"}>{i > 0 && <span aria-hidden>→ </span>}{m}</li>)}
                    {["knowledge", "files", "drive", "calendar", "email"].includes(a.id) && !a.models.some((m) => m.includes("Google")) ? <li className="text-[12px] text-muted">No Gemini: reads your files</li> : null}
                  </ol>
                </td>
                <td className="border-b border-line-soft px-3.5 py-3 group-last:border-0">
                  <div className="flex flex-wrap gap-1">{a.tools.map((t) => <code key={t} className="rounded bg-[#f1f2f5] px-1.5 py-0.5 font-mono text-[11.5px]">{t}</code>)}</div>
                </td>
                <td className="border-b border-line-soft px-3.5 py-3 group-last:border-0">
                  <Button size="sm" variant={selected === a.id ? "dark" : "outline"} aria-pressed={selected === a.id} onClick={() => view(a.id)}>
                    <FileCode2 size={14} aria-hidden />View
                  </Button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="flex flex-wrap items-start gap-4">
        <div ref={instructions} className="min-w-0 flex-[999_1_520px]">
        <Card className="flex flex-col gap-3 p-5" aria-label="Instructions">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-mono text-[13px] font-medium">{soul?.soulPath ?? "SOUL.md"}</h2>
            <span className="text-[12px] text-muted">Read-only here · edit in the repo, then run scripts/deploy.py</span>
          </div>
          <div key={selected} className="max-h-[480px] overflow-y-auto overscroll-contain rounded-lg border border-line-soft bg-subtle p-4">
            {soul ? <Soul text={soul.soul} /> : <Skeleton className="h-40" />}
          </div>
        </Card>
        </div>

        <div className="flex flex-[1_1_300px] flex-col gap-4">
          <BudgetCard />
          <Card className="flex flex-col gap-3 p-4">
            <CardTitle>Safety guards</CardTitle>
            <ul className="flex flex-col gap-2.5 text-[13px]">
              {guards?.map((g) => (
                <li key={g.name} className="flex gap-2">
                  <Check size={16} className={cn("mt-0.5 shrink-0", g.active ? "text-knowledge-solid" : "text-faint")} aria-label={g.active ? "on" : "off"} />
                  <span><b>{g.name}</b>: {g.description}</span>
                </li>
              ))}
            </ul>
          </Card>
          <Card className="flex flex-col gap-3 p-4">
            <CardTitle>Skills</CardTitle>
            {skills?.map((s) => (
              <div key={s.name} className="flex gap-2.5">
                <Sparkles size={16} className="mt-0.5 shrink-0 text-accent" aria-hidden />
                <div><div className="font-mono text-[13px]">{s.name}</div><div className="text-[13px] text-muted">{s.description}</div></div>
              </div>
            ))}
            <div className="border-t border-line-soft pt-3 text-[12px] text-muted">Coming later: always-on gateway and scheduled jobs (Phase 7).</div>
          </Card>
        </div>
      </div>
    </div>
  );
}
