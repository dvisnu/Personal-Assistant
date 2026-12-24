import { Fragment, memo, type ReactNode } from "react";
import { Link } from "react-router";
import { AlertTriangle, Check, Mail, RotateCcw, ShieldAlert, X } from "lucide-react";
import type { AgentId, Approval, AssistantMessage, Delegation, UserMessage } from "../api/types";
import { AgentBadge, Button, Spinner } from "../components/ui";
import { cn, formatDuration } from "../lib/format";

const WORKING: Record<AgentId, string> = {
  argus: "Argus is working…",
  research: "Research is searching the web…",
  knowledge: "Knowledge is searching your documents…",
  files: "Files is working in storage/…",
  news: "News is reading the headlines…",
  weather: "Weather is checking the forecast…",
  drive: "Drive is looking in your Google Drive…",
  calendar: "Calendar is looking at your calendar…",
  email: "Email is looking in your Gmail…",
};

/** Tiny formatter: **bold**, `code`, paragraphs. Model text is never rendered as HTML. */
export function RichText({ text }: { text: string }) {
  const paras = text.split(/\n{2,}/);
  return (
    <>
      {paras.map((p, i) => (
        <p key={i} className="whitespace-pre-wrap [overflow-wrap:anywhere] [&+p]:mt-2.5">
          {p.split(/(\*\*[^*]+\*\*|`[^`]+`|https:\/\/(?:(?:docs|drive|calendar|meet|mail)\.google\.com|www\.google\.com\/calendar)\/[^\s)>\]]+)/g).map((part, j) =>
            part.startsWith("**") && part.endsWith("**") ? <b key={j} className="font-semibold">{part.slice(2, -2)}</b>
            : part.startsWith("`") && part.endsWith("`") ? <code key={j} className="rounded bg-[#f1f2f5] px-1 font-mono text-[12.5px]">{part.slice(1, -1)}</code>
            : /^https:\/\/((docs|drive|calendar|meet|mail)\.google\.com|www\.google\.com\/calendar)\//.test(part) ? <a key={j} href={part} target="_blank" rel="noreferrer" className="break-all text-accent hover:underline">{part}</a>
            : <Fragment key={j}>{part}</Fragment>,
          )}
        </p>
      ))}
    </>
  );
}

// memo: while an answer streams in, only that one message is drawn again, not the whole chat.
export const UserBubble = memo(function UserBubble({ m, isNew }: { m: UserMessage; isNew: boolean }) {
  return (
    <div className={cn("max-w-[85%] self-end whitespace-pre-wrap rounded-[16px_16px_4px_16px] bg-ink px-3.5 py-2.5 text-white [overflow-wrap:anywhere]", isNew && "animate-rise", m.unsent && "opacity-60")}>
      {m.text}
    </div>
  );
});

function DelegationChip({ d, liveSteps }: { d: Delegation; liveSteps: number }) {
  const who = [d.agent, ...(d.also ?? [])].join(" + ");
  const label =
    d.status === "running" ? `asking ${who}${liveSteps ? ` · step ${liveSteps}` : ""}`
    : d.status === "waiting" ? `${who} · waiting for you`
    : d.status === "failed" ? `asked ${who} · not done`
    : `asked ${who}${d.steps ? ` · ${d.steps} step${d.steps === 1 ? "" : "s"}` : ""}${d.durationMs ? ` · ${formatDuration(d.durationMs)}` : ""}`;
  return <AgentBadge agent={d.agent} live={d.status === "running" || d.status === "waiting"}>{label}</AgentBadge>;
}

/** Turns a storage path inside report text into a link to the Files screen. */
function withPaths(text: string): ReactNode {
  const parts = text.split(/((?:[\w.-]+\/)+[\w.-]+\.(?:md|txt|docx|pdf))/g);
  return parts.map((p, i) =>
    i % 2 ? <Link key={i} to={`/files?file=${encodeURIComponent(p)}`} className="font-mono text-[12.5px] text-accent hover:underline">{p}</Link> : <Fragment key={i}>{p}</Fragment>,
  );
}

/** What to say while there is no text yet. Never nothing: a blank gap looks like a crash. */
function progress(m: AssistantMessage): string | null {
  if (m.status !== "thinking" || m.approvals?.some((a) => a.state === "pending")) return null;
  if (!m.delegation) return "Thinking…";
  return m.delegation.status === "running" ? WORKING[m.delegation.agent] : "Argus is writing the answer…";
}

export const AssistantBlock = memo(function AssistantBlock({ m, isNew, liveSteps, onDecide }: {
  m: AssistantMessage; isNew: boolean; liveSteps: number; onDecide: (approvalId: string, choice: "approved" | "denied") => void;
}) {
  const busy = progress(m);
  return (
    <div className={cn("flex flex-col gap-2", isNew && "animate-rise")}>
      <div className="flex flex-wrap items-center gap-2 text-[12px] text-muted">
        <b className="text-ink">Argus</b>
        {m.delegation && <DelegationChip d={m.delegation} liveSteps={liveSteps} />}
      </div>

      {m.approvals?.map((a) => <ApprovalCard key={a.id} approval={a} onDecide={onDecide} />)}

      {busy && <div role="status" className="flex items-center gap-2 text-muted"><Spinner className="h-3.5 w-3.5" /> {busy}</div>}

      {m.text && <div className="text-ink"><RichText text={m.text} />{m.status === "streaming" && <span className="ml-0.5 inline-block h-4 w-[2px] translate-y-[3px] animate-pulse-dot bg-ink" aria-hidden />}</div>}

      {m.report && (m.report.done.length > 0 || m.report.notDone.length > 0) && (
        <div className="flex flex-col gap-1.5 rounded-xl border border-line px-3.5 py-2.5 text-[13px]">
          {m.report.done.map((d, i) => (
            <div key={`d${i}`} className="flex gap-2"><Check size={16} className="mt-0.5 shrink-0 text-knowledge-solid" aria-hidden /><div className="min-w-0 [overflow-wrap:anywhere]"><b>Done:</b> {withPaths(d)}</div></div>
          ))}
          {m.report.notDone.map((d, i) => (
            <div key={`n${i}`} className="flex gap-2"><X size={16} className="mt-0.5 shrink-0 text-danger" aria-hidden /><div className="min-w-0 [overflow-wrap:anywhere]"><b>Not done:</b> {withPaths(d)}</div></div>
          ))}
          {m.report.undo && (
            <div className="flex flex-wrap items-center gap-2">
              <RotateCcw size={15} className="shrink-0 text-muted" aria-hidden />
              <span><b>Undo:</b> <span className="break-all font-mono text-[12px]">{m.report.undo}</span></span>
              <Link to="/files?trash=1" className="text-[13px] font-medium text-accent hover:underline">Open trash</Link>
            </div>
          )}
        </div>
      )}

      {m.citations && m.citations.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {m.citations.map((c) => (
            <Link
              key={`${c.path}:${c.line}`}
              to={`/files?file=${encodeURIComponent(c.path)}&line=${c.line}`}
              className="rounded-md bg-[#f1f2f5] px-2 py-0.5 font-mono text-[12px] text-body transition-colors hover:bg-research-tint hover:text-research"
            >
              {c.path.replace(/^samples\//, "")}:{c.line}
            </Link>
          ))}
        </div>
      )}

      {m.status === "error" && (
        <div role="alert" className="flex items-start gap-2 text-[13px] text-danger"><AlertTriangle size={15} className="mt-0.5 shrink-0" aria-hidden /><span className="min-w-0 [overflow-wrap:anywhere]">{m.error || "Something went wrong."}</span></div>
      )}
      {m.status === "done" && !m.text && !m.report && <div className="text-muted">Argus finished without writing an answer.</div>}
    </div>
  );
});

const VERDICT: Record<Approval["state"], string> = {
  pending: "Approval needed", approved: "You approved", denied: "You denied", expired: "Not answered in time, so it wasn't done",
};

function ApprovalCard({ approval, onDecide }: { approval: Approval; onDecide: (approvalId: string, c: "approved" | "denied") => void }) {
  const pending = approval.state === "pending";
  const busy = !!approval.sending;
  return (
    <div
      role="group"
      aria-label={VERDICT[approval.state]}
      className={cn(
        "flex flex-col gap-2.5 rounded-xl border p-4 transition-colors",
        pending ? "border-warn-line bg-warn-bg" : "border-line bg-subtle",
      )}
    >
      <div className="flex items-center gap-2 font-semibold">
        <ShieldAlert size={18} className={pending ? "text-files" : "text-muted"} aria-hidden />
        {VERDICT[approval.state]}
      </div>
      <div className="[overflow-wrap:anywhere]">
        <span className="capitalize">{approval.agent}</span> wants to <b>{approval.action}</b>{" "}
        <span className="rounded border border-warn-line bg-surface px-1.5 py-px font-mono text-[12.5px]">{approval.path}</span>
      </div>
      {approval.code && (
        <pre tabIndex={0} aria-label={approval.agent === "email" ? "The email" : "What would run"} className="max-h-72 overflow-auto whitespace-pre-wrap rounded-lg border border-line bg-surface p-3 font-mono text-[12.5px] [overflow-wrap:anywhere]">{approval.code}</pre>
      )}
      <div className="whitespace-pre-line text-[13px] text-muted [overflow-wrap:anywhere]">{approval.detail}</div>
      {approval.warning && (
        <div className="flex gap-2 rounded-lg border border-warn-line bg-surface px-3 py-2 text-[13px] font-medium [overflow-wrap:anywhere]">
          <Mail size={16} className="mt-0.5 shrink-0 text-files" aria-hidden /><span className="min-w-0">{approval.warning}</span>
        </div>
      )}
      {pending && (
        <div className="flex flex-wrap gap-2">
          <Button variant="dark" disabled={busy} onClick={() => onDecide(approval.id, "approved")}>{busy ? <Spinner className="h-3.5 w-3.5" /> : null}Approve</Button>
          <Button variant="outline" disabled={busy} onClick={() => onDecide(approval.id, "denied")}>Deny</Button>
        </div>
      )}
    </div>
  );
}
