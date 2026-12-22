import { useEffect, useState } from "react";
import { Check, Circle, X } from "lucide-react";
import type { BudgetLine, TraceStep } from "../api/types";
import { useApi } from "../lib/context";
import { CardTitle, Meter, Spinner } from "../components/ui";
import { AGENT_TEXT } from "../components/ui";
import { cn, formatDuration } from "../lib/format";

export function TracePanel({ question, steps, running }: { question: string | null; steps: TraceStep[]; running: boolean }) {
  return (
    <div className="flex flex-col gap-6">
      <section className="flex flex-col gap-3" aria-label="Live trace">
        <div className="flex items-center justify-between">
          <CardTitle>{running ? "Live trace" : "Last trace"}</CardTitle>
          {running && <span className="flex items-center gap-1.5 text-[12px] text-accent"><Spinner className="h-3 w-3" /> working</span>}
        </div>
        {question ? (
          <>
            <div className="line-clamp-2 text-[13px] text-muted">{question}</div>
            {steps.length === 0 ? (
              <div className="text-[13px] text-faint">Argus is reading your message…</div>
            ) : (
              <ol className="flex flex-col">
                {steps.map((s, i) => (
                  <li key={s.id} className={cn("flex gap-2.5 py-2 text-[13px]", i < steps.length - 1 && "border-b border-line")}>
                    <span className="mt-0.5 shrink-0">
                      {s.status === "done" ? <Check size={15} className="text-knowledge-solid" aria-label="done" />
                        : s.status === "error" ? <X size={15} className="text-danger" aria-label="failed or blocked" />
                        : s.status === "waiting" ? <Circle size={15} className="text-faint" aria-label="waiting" />
                        : <Spinner className="h-3.5 w-3.5 text-accent" />}
                    </span>
                    <div className="min-w-0 flex-1">
                      <div className="flex items-baseline justify-between gap-2">
                        <span><b className={AGENT_TEXT[s.agent]}>{s.agent === "argus" ? "Argus" : s.agent}</b> · <span className="font-mono text-[12px]">{s.tool}</span></span>
                        {!!s.durationMs && <span className="shrink-0 font-mono text-[11px] text-faint">{formatDuration(s.durationMs)}</span>}
                      </div>
                      {s.preview && <div className="break-words font-mono text-[11px] text-muted">{s.preview}</div>}
                    </div>
                  </li>
                ))}
              </ol>
            )}
          </>
        ) : (
          <div className="text-[13px] text-faint">Send a message to see each step: who Argus asked and which tools they used.</div>
        )}
      </section>
      <BudgetCard live={running} />
    </div>
  );
}

export function BudgetCard({ live }: { live?: boolean }) {
  const { api } = useApi();
  const [lines, setLines] = useState<BudgetLine[] | null>(null);
  useEffect(() => {
    let alive = true;
    const load = () => api.agents.budget().then((b) => alive && setLines(b)).catch(() => {});
    void load();
    const t = setInterval(load, live ? 1500 : 5000);
    return () => { alive = false; clearInterval(t); };
  }, [api, live]);

  const tone: Record<string, string> = { nvidia: "bg-accent", lite: "bg-files", embed: "bg-knowledge-solid" };
  return (
    <section className="flex flex-col gap-3 rounded-xl border border-line bg-surface p-4" aria-label="Model budget">
      <CardTitle>Model budget</CardTitle>
      {lines ? lines.map((l) => (
        <Meter key={l.id} label={l.label} used={l.used} limit={l.limit} unit={l.per === "minute" ? "per min" : "today"} tone={tone[l.id]} />
      )) : <div className="h-24" />}
      <div className="text-[12px] text-muted">If NVIDIA is busy: OpenRouter (same model), then Gemini Flash Lite for Argus and research only.</div>
    </section>
  );
}
