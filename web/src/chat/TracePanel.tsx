import { ArrowDown, Check, Circle, X } from "lucide-react";
import type { TraceStep } from "../api/types";
import { useApi } from "../lib/context";
import { CardTitle, Meter, Spinner } from "../components/ui";
import { AGENT_TEXT } from "../components/ui";
import { cn, formatDuration } from "../lib/format";
import { usePoll, useQuery } from "../lib/query";
import { useFollowEnd } from "../lib/scroll";

/** The steps scroll on their own and follow the newest one; title and budget stay in place. */
export function TracePanel({ question, steps, running, inDialog }: { question: string | null; steps: TraceStep[]; running: boolean; inDialog?: boolean }) {
  const { box, content, atEnd, toEnd } = useFollowEnd({ ready: steps.length > 0 });
  return (
    <div className={cn("flex flex-col gap-5", !inDialog && "h-full min-h-0")}>
      <section className="flex min-h-0 flex-1 flex-col gap-3" aria-label="Live trace">
        <div className="flex shrink-0 items-center justify-between">
          <CardTitle>{running ? "Live trace" : "Last trace"}</CardTitle>
          {running && <span className="flex items-center gap-1.5 text-[12px] text-accent"><Spinner className="h-3 w-3" /> working</span>}
        </div>
        {question ? (
          <>
            <div className="line-clamp-2 shrink-0 text-[13px] text-muted [overflow-wrap:anywhere]" title={question}>{question}</div>
            {steps.length === 0 ? (
              <div className="text-[13px] text-faint">{running ? "Argus is reading your message…" : "Answered without using any tools."}</div>
            ) : (
              <div className="relative flex min-h-0 flex-1 flex-col">
              <div ref={box} data-testid="trace" tabIndex={0} role="region" aria-label="Steps" className={cn("-mr-3 overflow-y-auto overscroll-contain pr-3 [scrollbar-gutter:stable]", inDialog ? "max-h-[45vh]" : "min-h-0 flex-1")}>
              <div ref={content}><ol className="flex flex-col">
                {steps.map((s, i) => (
                  <li key={s.id} className={cn("flex gap-2.5 py-2 text-[13px]", i < steps.length - 1 && "border-b border-line")}>
                    <span className="mt-0.5 flex w-4 shrink-0 justify-center">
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
                      {s.preview && <div className="line-clamp-3 font-mono text-[11px] text-muted [overflow-wrap:anywhere]" title={s.preview}>{s.preview}</div>}
                    </div>
                  </li>
                ))}
              </ol></div>
              </div>
              {!atEnd && (
                <button onClick={() => toEnd(true)} className="absolute bottom-1 left-1/2 flex h-7 -translate-x-1/2 animate-fade items-center gap-1 rounded-full border border-control bg-surface px-2.5 text-[11px] font-medium shadow-sm hover:bg-subtle">
                  <ArrowDown size={12} aria-hidden />Latest step
                </button>
              )}
              </div>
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
  const { data: lines, reload } = useQuery("budget", () => api.agents.budget());
  usePoll(reload, live ? 1500 : 5000);

  const tone: Record<string, string> = { nvidia: "bg-accent", lite: "bg-files", embed: "bg-knowledge-solid" };
  return (
    <section className="flex shrink-0 flex-col gap-3 rounded-xl border border-line bg-surface p-4" aria-label="Model budget">
      <CardTitle>Model budget</CardTitle>
      {lines ? lines.map((l) => (
        <Meter key={l.id} label={l.label} used={l.used} limit={l.limit} unit={l.per === "minute" ? "per min" : "today"} tone={tone[l.id]} />
      )) : <div className="h-24" />}
      <div className="text-[12px] text-muted">If NVIDIA is busy: OpenRouter (same model), then Gemini Flash Lite for Argus and research only.</div>
    </section>
  );
}
