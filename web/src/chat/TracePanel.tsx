import { ArrowDown, X } from "lucide-react";
import type { TraceStep } from "../api/types";
import { agentColor, Button, CardTitle, IconButton } from "../components/ui";
import { cn, formatDuration } from "../lib/format";
import { useFollowEnd } from "../lib/scroll";

const STATE: Partial<Record<TraceStep["status"], string>> = { running: "working", waiting: "needs you", error: "not done" };

/** The steps scroll on their own and follow the newest one; the title stays in place. */
export function TracePanel({ question, steps, running, inDialog, onHide }: { question: string | null; steps: TraceStep[]; running: boolean; inDialog?: boolean; onHide?: () => void }) {
  const { box, content, atEnd, toEnd } = useFollowEnd({ ready: steps.length > 0 });
  return (
      <section className={cn("flex flex-col gap-3", !inDialog && "h-full min-h-0")} aria-label={running ? "Live trace" : "Last trace"}>
        {!inDialog && <div className="flex shrink-0 items-center justify-between">
          <CardTitle className="text-[15px]!">{running ? "Live trace" : "Last trace"}</CardTitle>
          <IconButton label="Hide trace" onClick={onHide}><X size={17} /></IconButton>
        </div>}
        {question ? (
          <>
            <div className="line-clamp-2 shrink-0 text-[13px] text-muted [overflow-wrap:anywhere]" title={question}>{question}</div>
            {steps.length === 0 ? (
              <div className="text-[13px] text-muted">{running ? "Argus is reading your message…" : "Answered without using any tools."}</div>
            ) : (
              <div className="relative flex min-h-0 flex-1 flex-col">
              <div ref={box} data-testid="trace" tabIndex={0} role="region" aria-label="Steps" className={cn("-mr-3 overflow-y-auto overscroll-contain pr-3 [scrollbar-gutter:stable]", inDialog ? "max-h-[45vh]" : "min-h-0 flex-1")}>
              <div ref={content}><ol className="flex flex-col">
                {steps.map((s, i) => (
                  <li key={s.id} style={agentColor(s.agent)} className={cn("relative pb-4.5 pl-7 text-[13px]", running && i === steps.length - 1 && "animate-rise")}>
                    {i < steps.length - 1 && <span className="absolute -bottom-0.5 left-[7px] top-[18px] w-0.5 rounded-full bg-line" aria-hidden />}
                    <span className={cn("absolute left-0 top-0.5 h-4 w-4 rounded-full border-2 border-(--c)", s.status === "done" ? "bg-(--c)" : s.status === "error" ? "border-danger!" : "bg-tint", s.status === "running" && "animate-pulse-dot")} aria-hidden />
                    <div className="flex items-baseline justify-between gap-2">
                      <span className="min-w-0"><b className="font-semibold text-(--c)">{s.agent === "argus" ? "Argus" : s.agent}</b> <span className="[overflow-wrap:anywhere]">{s.tool}</span></span>
                      <span className={cn("shrink-0", s.status === "error" ? "text-danger" : "text-muted")}>{STATE[s.status] ?? formatDuration(s.durationMs)}</span>
                    </div>
                    {s.preview && <div className="line-clamp-3 font-mono text-muted [overflow-wrap:anywhere]" title={s.preview}>{s.preview}</div>}
                  </li>
                ))}
              </ol></div>
              </div>
              {!atEnd && (
                <Button size="sm" onClick={() => toEnd(true)} className="absolute! bottom-1 left-1/2 -translate-x-1/2 animate-fade rounded-full! shadow-md shadow-black/10">
                  <ArrowDown size={14} aria-hidden />Latest step
                </Button>
              )}
              </div>
            )}
          </>
        ) : (
          <div className="text-[13px] text-muted">Send a message to see each step: who Argus asked and which tools they used.</div>
        )}
      </section>
  );
}
