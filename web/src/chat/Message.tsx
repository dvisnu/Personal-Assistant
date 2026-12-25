import { Fragment, memo, type ReactNode } from "react";
import { Link } from "react-router";
import { AlertTriangle, Check, Mail, Pencil, RotateCcw, ShieldAlert, ShieldCheck, X } from "lucide-react";
import type { AgentId, Approval, AssistantMessage, Delegation, UserMessage } from "../api/types";
import { Logo } from "../components/Logo";
import { AgentBadge, Button, Code, CopyButton, Notice, Spinner } from "../components/ui";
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
  finance: "Finance is looking in your notebook…",
};

/** ```lang … ``` with its own copy button. */
function CodeBlock({ lang, code }: { lang: string; code: string }) {
  return (
    <div className="my-2.5 overflow-hidden rounded-[11px] border border-line bg-subtle first:mt-0 last:mb-0">
      <div className="flex items-center justify-between border-b border-line py-0.5 pl-3.5 pr-1 text-[13px] text-muted">{lang || "code"}<CopyButton text={() => code} label="Copy code" /></div>
      <pre tabIndex={0} className="overflow-x-auto px-3.5 py-3 font-mono text-[13px] leading-relaxed">{code}</pre>
    </div>
  );
}

function Paragraphs({ text }: { text: string }) {
  return text.split(/\n{2,}/).map((p, i) => (
    <p key={i} className="whitespace-pre-wrap [overflow-wrap:anywhere] [&+p]:mt-2.5">
      {p.split(/(\*\*[^*]+\*\*|`[^`]+`|https:\/\/(?:(?:docs|drive|calendar|meet|mail)\.google\.com|www\.google\.com\/calendar)\/[^\s)>\]]+)/g).map((part, j) =>
        part.startsWith("**") && part.endsWith("**") ? <b key={j} className="font-semibold">{part.slice(2, -2)}</b>
        : part.length > 2 && part.startsWith("`") && part.endsWith("`") ? <Code key={j}>{part.slice(1, -1)}</Code>
        : /^https:\/\/((docs|drive|calendar|meet|mail)\.google\.com|www\.google\.com\/calendar)\//.test(part) ? <a key={j} href={part} target="_blank" rel="noreferrer" className="break-all underline underline-offset-3">{part}</a>
        : <Fragment key={j}>{part}</Fragment>,
      )}
    </p>
  ));
}

/** Tiny formatter: **bold**, `code`, code blocks, paragraphs. Model text is never rendered as HTML. */
export function RichText({ text }: { text: string }) {
  // An answer still being written may have opened a code block it hasn't closed yet: that counts too.
  const parts = text.split(/^[ \t]*```([^\n`]*)\n([\s\S]*?)(?:\n?^[ \t]*```[ \t]*$|(?![\s\S]))/m);
  return (
    <>
      {parts.map((p, i) => (
        i % 3 === 0 ? (p.trim() ? <Paragraphs key={i} text={p.replace(/^\n+|\n+$/g, "")} /> : null)
        : i % 3 === 1 ? <CodeBlock key={i} lang={p.trim()} code={parts[i + 1].replace(/\n$/, "")} /> : null
      ))}
    </>
  );
}

/** What Copy takes: the answer, with its report and sources. */
export function plainText(m: UserMessage | AssistantMessage): string {
  if (m.role === "user") return m.text;
  const { report: r, citations } = m;
  return [
    m.text,
    [...(r?.done.map((d) => `Done: ${d}`) ?? []), ...(r?.notDone.map((d) => `Not done: ${d}`) ?? []), ...(r?.undo ? [`Undo: ${r.undo}`] : [])].join("\n"),
    citations?.length ? `Sources: ${citations.map((c) => `${c.path}:${c.line}`).join(", ")}` : "",
    m.status === "error" ? m.error ?? "Something went wrong." : "",
  ].filter(Boolean).join("\n\n");
}

// memo: while an answer streams in, only that one message is drawn again, not the whole chat.
export const UserBubble = memo(function UserBubble({ m, isNew, onEdit }: { m: UserMessage; isNew: boolean; onEdit: (text: string) => void }) {
  return (
    <div className={cn("reveal -mb-3 flex max-w-[85%] flex-col items-end gap-0.5 self-end", isNew && "animate-rise")}>
      <div className={cn("whitespace-pre-wrap rounded-[18px_18px_5px_18px] bg-accent-tint px-4 py-2.5 [overflow-wrap:anywhere]", m.unsent && "opacity-60")}>{m.text}</div>
      <div className="row-actions -mr-1 flex text-[14px] transition-opacity">
        <CopyButton text={() => m.text} />
        <Button variant="ghost" size="sm" onClick={() => onEdit(m.text)}><Pencil size={15} aria-hidden />Edit</Button>
      </div>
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
    i % 2 ? <Link key={i} to={`/files?file=${encodeURIComponent(p)}`} className="font-mono text-[13px] underline decoration-control underline-offset-3 hover:decoration-current">{p}</Link> : <Fragment key={i}>{p}</Fragment>,
  );
}

/** What to say while there is no text yet. Never nothing: a blank gap looks like a crash. */
function progress(m: AssistantMessage): string | null {
  if (m.status !== "thinking" || m.approvals?.some((a) => a.state === "pending")) return null;
  if (!m.delegation) return "Thinking…";
  return m.delegation.status === "running" ? WORKING[m.delegation.agent] : "Argus is writing the answer…";
}

export const AssistantBlock = memo(function AssistantBlock({ m, isNew, liveSteps, question, onDecide, onAgain }: {
  m: AssistantMessage; isNew: boolean; liveSteps: number; onDecide: (approvalId: string, choice: "approved" | "denied") => void;
  /** What this answers. */
  question?: string; onAgain: (question: string) => void;
}) {
  const busy = progress(m);
  return (
    <div className={cn("flex flex-col gap-2 text-[15px]", isNew && "animate-rise")}>
      <div className="flex flex-wrap items-center gap-2 text-[13px]">
        <Logo className="h-[22px] w-[22px]" /><b className="font-semibold">Argus</b>
        {m.delegation && <DelegationChip d={m.delegation} liveSteps={liveSteps} />}
      </div>

      {m.approvals?.map((a) => <ApprovalCard key={a.id} approval={a} onDecide={onDecide} />)}

      {busy && <div role="status" className="flex items-center gap-2.5 text-muted"><Logo kind="working" className="h-7 w-7" />{busy}</div>}

      {m.text && <div className="text-ink"><RichText text={m.text} />{m.status === "streaming" && <span className="ml-0.5 inline-block h-4 w-[2px] translate-y-[3px] animate-pulse-dot bg-ink" aria-hidden />}</div>}

      {m.report && (m.report.done.length > 0 || m.report.notDone.length > 0) && (
        <div className="flex flex-col gap-1.5 rounded-xl border border-line px-3.5 py-2.5 text-[14px]">
          {m.report.done.map((d, i) => (
            <div key={`d${i}`} className="flex gap-2"><Check size={16} className="mt-0.5 shrink-0 text-ok" aria-hidden /><div className="min-w-0 [overflow-wrap:anywhere]"><b>Done:</b> {withPaths(d)}</div></div>
          ))}
          {m.report.notDone.map((d, i) => (
            <div key={`n${i}`} className="flex gap-2"><X size={16} className="mt-0.5 shrink-0 text-danger" aria-hidden /><div className="min-w-0 [overflow-wrap:anywhere]"><b>Not done:</b> {withPaths(d)}</div></div>
          ))}
          {m.report.undo && (
            <div className="flex flex-wrap items-center gap-2">
              <RotateCcw size={15} className="shrink-0 text-muted" aria-hidden />
              <span><b>Undo:</b> <span className="break-all font-mono text-[13px]">{m.report.undo}</span></span>
              <Link to="/files?trash=1" className="font-medium underline underline-offset-3">Open trash</Link>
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
              className="rounded-[7px] border border-line bg-subtle px-2 py-0.5 font-mono text-[13px] text-body transition-colors hover:border-accent hover:bg-accent-tint"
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

      {(m.status === "done" || m.status === "error") && (
        <div className="-ml-2.5 flex">
          {plainText(m) && <CopyButton text={() => plainText(m)} />}
          {question && <Button variant="ghost" size="sm" onClick={() => onAgain(question)}><RotateCcw size={15} aria-hidden />Ask again</Button>}
        </div>
      )}
    </div>
  );
});

const VERDICT: Record<Approval["state"], string> = {
  pending: "Approval needed", approved: "You approved", denied: "You denied", expired: "Not answered in time, so it wasn't done",
};

function ApprovalCard({ approval, onDecide }: { approval: Approval; onDecide: (approvalId: string, c: "approved" | "denied") => void }) {
  const pending = approval.state === "pending";
  const busy = !!approval.sending;
  const what = <><b className="font-semibold">{approval.action}</b> <Code>{approval.path}</Code></>;
  const text = (
    <>
      {approval.codeLabel && <div className="text-[13px] font-semibold text-muted">{approval.codeLabel}</div>}
      {approval.code && (
        <pre tabIndex={0} aria-label={approval.codeLabel ?? (approval.agent === "email" ? "The email" : "What would run")} className="max-h-72 overflow-auto whitespace-pre-wrap rounded-lg border border-line bg-surface p-3 font-mono text-[13px] [overflow-wrap:anywhere]">{approval.code}</pre>
      )}
      <div className="whitespace-pre-line text-muted [overflow-wrap:anywhere]">{approval.detail}</div>
    </>
  );

  // Answered: one line, so it doesn't stand between you and the answer. Everything is still in there.
  if (!pending) {
    const Icon = approval.state === "approved" ? ShieldCheck : X;
    return (
      <details aria-label={VERDICT[approval.state]} className="group animate-fade rounded-xl border border-line bg-subtle px-3.5 py-2 text-[14px]">
        <summary className="flex cursor-pointer list-none items-start gap-2 [overflow-wrap:anywhere] [&::-webkit-details-marker]:hidden">
          <Icon size={17} className={cn("mt-0.5 shrink-0", approval.state === "approved" ? "text-ok" : "text-muted")} aria-hidden />
          <span className="min-w-0 flex-1">{VERDICT[approval.state]}: {what}</span>
          <span className="shrink-0 text-[13px] text-muted underline underline-offset-3"><span className="group-open:hidden">Details</span><span className="hidden group-open:inline">Hide</span></span>
        </summary>
        <div className="flex flex-col gap-2.5 pb-1 pt-2.5">{text}{approval.warning && <div className="text-muted">{approval.warning}</div>}</div>
      </details>
    );
  }

  return (
    <div role="group" aria-label={VERDICT.pending} className="flex flex-col gap-2.5 rounded-[13px] border border-warn-line bg-warn-bg p-4 text-[14px]">
      <div className="flex items-center gap-2 font-semibold"><ShieldAlert size={19} className="text-gold" aria-hidden />{VERDICT.pending}</div>
      <div className="[overflow-wrap:anywhere]"><span className="capitalize">{approval.agent}</span> wants to {what}</div>
      {text}
      {approval.warning && <Notice icon={Mail} className="bg-surface! font-medium">{approval.warning}</Notice>}
      <div className="flex flex-wrap gap-2">
        <Button variant="primary" disabled={busy} onClick={() => onDecide(approval.id, "approved")}>{busy ? <Spinner className="h-3.5 w-3.5" /> : null}Approve</Button>
        <Button disabled={busy} onClick={() => onDecide(approval.id, "denied")}>Deny</Button>
      </div>
    </div>
  );
}
