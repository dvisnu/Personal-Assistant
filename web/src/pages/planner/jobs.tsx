import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { AlertTriangle, Bot, CalendarClock, Check, ChevronDown, Clock, Mail, MessageSquare, Play, Send, Trash2, X } from "lucide-react";
import type { Job, JobRun } from "../../api/types";
import { cn, formatWhen } from "../../lib/format";
import { useKept } from "../../lib/query";
import { RichText } from "../../chat/Message";
import { Button, Card, Dialog, Empty, Field, inputClass, Notice, Spinner } from "../../components/ui";
import { useRepeat } from "./dialog";
import { dayName, usePlanner } from "./use";

export const OPEN_JOB = "planner.job";
const IDEAS = ["Every weekday at 8, tell me the weather in Chennai and what's on my calendar", "Tomorrow at 14:00, email Ravi that I'm on my way", "Every Friday at 18:00, move finished notes in storage/projects to an archive folder"];

const at = (iso: string, today: string) => `${dayName(iso.slice(0, 10), today)}, ${iso.slice(11, 16)}`;
const STATE: Record<JobRun["state"], string> = { queued: "Not started yet", running: "Running now", done: "Done", check: "Needs a look", failed: "Not done", asks: "Waits for you", missed: "Missed", skipped: "Skipped" };

/** Things Argus does by itself. They are made in the chat, where you see an example first. */
export function Jobs() {
  const { state: s, say } = usePlanner();
  return (
    <>
      {s.jobsWaiting && <Notice role="status">A job is due but can't start: {s.jobsWaiting}</Notice>}
      {s.jobs.length === 0 ? (
        <Card className="pb-6">
          <Empty icon={<CalendarClock size={26} />} title="Nothing scheduled">Tell Argus in the chat what to do and when. You see an example first, and it only starts after your yes. Your PC has to be on at that time.</Empty>
          <div className="mx-auto grid max-w-[560px] gap-2 px-5">{IDEAS.map((t) => <button key={t} type="button" onClick={() => say(t)} className="rounded-xl border border-line px-4 py-2.5 text-left transition-colors hover:border-accent hover:bg-accent-tint">{t}</button>)}</div>
        </Card>
      ) : (
        <>
          <div className="flex flex-wrap items-center justify-between gap-3"><p className="text-muted">Argus does these by itself, while this PC is on.</p><Button onClick={() => say("")}><MessageSquare size={15} aria-hidden />New job</Button></div>
          {s.jobs.map((j) => <JobCard key={j.id} j={j} />)}
        </>
      )}
    </>
  );
}

function Part({ title, children }: { title: string; children: ReactNode }) {
  return <div className="grid gap-1.5"><h4 className="text-[13px] font-semibold text-muted">{title}</h4>{children}</div>;
}

function JobCard({ j }: { j: Job }) {
  const { state: s, act, say } = usePlanner();
  const [openId, setOpenId] = useKept<number | null>(OPEN_JOB, null);
  const [dialog, setDialog] = useState<"when" | "run" | "email" | null>(null);
  const [busy, setBusy] = useState(false);
  const card = useRef<HTMLElement>(null);
  const open = openId === j.id, on = j.state === "on", over = j.state === "done";
  const last = j.runs.find((r) => r.state !== "asks"), asks = j.runs.filter((r) => r.state === "asks"), busyRun = j.runs.find((r) => r.state === "running" || r.state === "queued"), working = !!busyRun;
  const Icon = j.email ? Mail : Bot;
  useEffect(() => { if (open) card.current?.scrollIntoView({ block: "nearest" }); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  async function go(action: string, body: Record<string, unknown> = {}, done?: string) {
    if (busy) return false;
    setBusy(true);
    const ok = await act(action, { id: j.id, ...body }, done);
    setBusy(false);
    return !!ok;
  }
  const run = () => (j.outside.length ? setDialog("run") : void go("job-run", {}, "Started"));

  return (
    <Card ref={card} className="overflow-hidden" aria-label={j.title}>
      <div className="flex items-start gap-3 py-3.5 pl-4 pr-3">
        <span className={cn("mt-0.5 grid h-9 w-9 shrink-0 place-items-center rounded-[10px]", on ? "bg-accent-tint text-ink" : "bg-subtle text-muted")}><Icon size={18} aria-hidden /></span>
        <button type="button" aria-expanded={open} onClick={() => setOpenId(open ? null : j.id)} className="grid min-w-0 flex-1 gap-0.5 rounded-lg text-left">
          <span className="flex items-center gap-1.5 font-semibold"><span className="min-w-0 [overflow-wrap:anywhere]">{j.title}</span><ChevronDown size={16} className={cn("shrink-0 text-muted transition-transform", !open && "-rotate-90")} aria-hidden /></span>
          <span className="text-[13px] text-muted">{j.repeats ? `${j.repeats} at ${j.time}` : `Once: ${at(`${j.date}T${j.time}`, s.today)}`}{on && j.repeats && `. Next: ${at(j.next!, s.today)}`}{j.state === "paused" && ". Paused"}{over && ". Finished"}</span>
          {working ? <span className="flex items-center gap-1.5 text-[13px]">{busyRun!.state === "queued" && s.jobsWaiting ? <Clock size={14} className="text-gold" aria-hidden /> : <Spinner className="h-3 w-3" />}{busyRun!.state === "queued" ? (s.jobsWaiting ? "Due, waiting to start" : "Starts in a moment") : "Running now"}</span>
            : last && <span className={cn("flex items-start gap-1.5 text-[13px]", last.state === "failed" ? "text-danger" : "text-muted")}><RunIcon r={last} />{STATE[last.state]}, {formatWhen(last.ended ?? last.due)}</span>}
        </button>
        {!over && <button type="button" role="switch" aria-checked={on} aria-label={`${j.title} is on`} disabled={busy} onClick={() => void go(on ? "job-pause" : "job-resume", {}, on ? "Paused" : "Switched on")} className={cn("mt-1 h-6 w-[42px] shrink-0 rounded-full p-[3px] transition-colors disabled:opacity-60", on ? "bg-ok" : "bg-control")}><span className={cn("block h-[18px] w-[18px] rounded-full bg-surface transition-transform", on && "translate-x-[18px]")} /></button>}
      </div>

      {asks.map((r) => (
        <Notice key={r.id} icon={Clock} className="mx-4 mb-3.5" role="group" aria-label="Waits for you">
          <b className="font-semibold">Not done yet: {at(r.due, s.today)}.</b> {r.problem}
          <span className="mt-2 flex flex-wrap gap-2"><Button size="sm" variant="primary" disabled={busy} onClick={() => void go("job-answer", { run: r.id, yes: true }, "Started")}>Do it now</Button><Button size="sm" disabled={busy} onClick={() => void go("job-answer", { run: r.id, yes: false }, "Skipped")}>Skip it</Button></span>
        </Notice>
      ))}

      {open && (
        <div className="grid gap-4 border-t border-line px-4 py-4">
          {j.email ? (
            <Part title="Sends this, word for word">
              <div className="grid gap-2 rounded-xl border border-line bg-subtle px-3.5 py-3"><p className="text-[13px] text-muted [overflow-wrap:anywhere]">To {[...j.email.to, ...j.email.cc].join(", ")}{j.email.bcc.length > 0 && `, hidden: ${j.email.bcc.join(", ")}`}</p><b className="font-semibold">{j.email.subject}</b><p className="whitespace-pre-line [overflow-wrap:anywhere]">{j.email.body}</p></div>
            </Part>
          ) : (
            <>
              <Part title="What Argus does"><p className="whitespace-pre-line [overflow-wrap:anywhere]">{j.task}</p></Part>
              <Part title="You allowed">
                <ul className="grid gap-1">{(j.mayWords.length ? j.mayWords : ["Only reading, and reporting to you"]).map((w) => <li key={w} className="flex gap-2 [overflow-wrap:anywhere]"><Check size={16} className="mt-0.5 shrink-0 text-ok" aria-hidden /><span className="min-w-0">{w}</span></li>)}</ul>
              </Part>
              <details className="group"><summary className="flex w-fit cursor-pointer list-none items-center gap-1 text-[13px] font-semibold text-muted hover:text-ink"><ChevronDown size={15} className="-rotate-90 transition-transform group-open:rotate-0" aria-hidden />The example you approved</summary><div className="mt-2 whitespace-pre-line rounded-xl border border-line bg-subtle px-3.5 py-3 [overflow-wrap:anywhere]">{j.example}</div></details>
            </>
          )}
          {j.runs.length > 0 && <Part title="Last runs"><ul className="rounded-xl border border-line">{j.runs.slice(0, 10).map((r) => <Run key={r.id} r={r} />)}</ul></Part>}
          <div className="flex flex-wrap gap-2">
            <Button size="sm" disabled={busy || working} onClick={run}><Play size={14} aria-hidden />Run now</Button>
            <Button size="sm" onClick={() => setDialog("when")}><Clock size={14} aria-hidden />{over ? "Schedule again" : "Change time"}</Button>
            {j.email ? <Button size="sm" onClick={() => setDialog("email")}><Mail size={14} aria-hidden />Change text</Button> : <Button size="sm" onClick={() => say(`Change my job "${j.title}": `)}><MessageSquare size={14} aria-hidden />Change what it does</Button>}
            <Button size="sm" variant="danger" className="ml-auto" disabled={busy} onClick={() => void act("job-delete", { id: j.id }, { title: "Deleted", body: j.title, undo: ["job-restore", { id: j.id }] })}><Trash2 size={14} aria-hidden />Delete</Button>
          </div>
        </div>
      )}
      {dialog === "when" && <WhenDialog j={j} onClose={() => setDialog(null)} />}
      {dialog === "email" && <EmailDialog j={j} onClose={() => setDialog(null)} />}
      {dialog === "run" && (
        <Dialog open onClose={() => setDialog(null)} title="Run it now?" description={`This goes to ${j.outside.join(", ")} right away, besides its normal times.`} footer={<><Button onClick={() => setDialog(null)}>Cancel</Button><Button variant="primary" disabled={busy} onClick={async () => { if (await go("job-run", {}, "Started")) setDialog(null); }}><Send size={15} aria-hidden />Run now</Button></>} />
      )}
    </Card>
  );
}

function RunIcon({ r }: { r: JobRun }) {
  const Icon = { done: Check, check: AlertTriangle, failed: X, asks: Clock, missed: Clock, skipped: X, queued: Clock, running: Clock }[r.state];
  return <Icon size={14} className={cn("mt-[3px] shrink-0", r.state === "done" ? "text-ok" : r.state === "failed" ? "text-danger" : r.state === "check" ? "text-gold" : "text-muted")} aria-hidden />;
}

function Run({ r }: { r: JobRun }) {
  const { state: s } = usePlanner();
  const more = !!(r.text || r.problem || r.did.length);
  const line = <><RunIcon r={r} /><span className="min-w-0 flex-1">{STATE[r.state]}</span><span className="shrink-0 text-[13px] text-muted">{r.cost ? `about $${r.cost.toFixed(2)}, ` : ""}{at(r.due, s.today)}</span></>;
  if (!more) return <li className="flex gap-2 border-t border-line px-3.5 py-2.5 first:border-0">{line}</li>;
  return (
    <li className="border-t border-line first:border-0">
      <details><summary className="flex cursor-pointer list-none gap-2 px-3.5 py-2.5 hover:bg-subtle [&::-webkit-details-marker]:hidden">{line}</summary>
        <div className="grid gap-2 px-3.5 pb-3 pl-9">
          {r.problem && <p className={cn("[overflow-wrap:anywhere]", r.state === "failed" && "text-danger")}>{r.problem}</p>}
          {r.did.length > 0 && <ul className="grid gap-0.5 text-[13px] text-muted">{r.did.map((d, i) => <li key={i} className="[overflow-wrap:anywhere]">{d}</li>)}</ul>}
          {r.text && !r.did.includes(r.text.replace(/\.$/, "")) && <div className="[overflow-wrap:anywhere]"><RichText text={r.text} /></div>}
        </div>
      </details>
    </li>
  );
}

function WhenDialog({ j, onClose }: { j: Job; onClose: () => void }) {
  const { state: s, act } = usePlanner();
  const [date, setDate] = useState(j.date < s.today ? s.today : j.date);
  const [time, setTime] = useState(j.time);
  const repeat = useRepeat(j.rep);
  const [busy, setBusy] = useState(false);
  async function save(e: FormEvent) {
    e.preventDefault();
    if (busy || !date || !time || !repeat.ready) return;
    setBusy(true);
    if (await act("job-when", { id: j.id, date, time, repeat: repeat.value }, "Saved")) onClose();
    else setBusy(false);
  }
  return (
    <Dialog open onClose={onClose} title="When" description={j.title}>
      <form onSubmit={save} className="flex flex-col gap-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <Field id="j-date" label={repeat.value ? "From" : "Day"}><input id="j-date" type="date" className={inputClass} value={date} min={s.today} max="2099-12-31" onChange={(e) => setDate(e.target.value)} /></Field>
          <Field id="j-time" label="Time"><input id="j-time" type="time" className={inputClass} value={time} onChange={(e) => setTime(e.target.value)} /></Field>
        </div>
        {repeat.fields("j-rep")}
        <div className="flex justify-end gap-2"><Button onClick={onClose}>Cancel</Button><Button type="submit" variant="primary" disabled={busy || !date || !time || !repeat.ready}>{busy && <Spinner className="h-3.5 w-3.5" />}Save</Button></div>
      </form>
    </Dialog>
  );
}

function EmailDialog({ j, onClose }: { j: Job; onClose: () => void }) {
  const { act } = usePlanner();
  const [to, setTo] = useState(j.email!.to.join(", "));
  const [subject, setSubject] = useState(j.email!.subject);
  const [body, setBody] = useState(j.email!.body);
  const [busy, setBusy] = useState(false);
  async function save(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    if (await act("job-email", { id: j.id, to: to.split(/[,;\s]+/).filter(Boolean), subject, body }, "Saved")) onClose();
    else setBusy(false);
  }
  return (
    <Dialog open onClose={onClose} title="Change the email" description={`${j.repeats || "Once"} at ${j.time}, from your Gmail`} width="max-w-lg">
      <form onSubmit={save} className="flex flex-col gap-4">
        <Field id="e-to" label="To" hint="More than one: put a comma between them."><input id="e-to" className={inputClass} value={to} onChange={(e) => setTo(e.target.value)} autoComplete="off" /></Field>
        <Field id="e-subject" label="Subject"><input id="e-subject" className={inputClass} value={subject} maxLength={300} onChange={(e) => setSubject(e.target.value)} /></Field>
        <Field id="e-body" label="Text"><textarea id="e-body" rows={8} maxLength={15000} className={`${inputClass} field-sizing-content h-auto max-h-80 min-h-40 py-2`} value={body} onChange={(e) => setBody(e.target.value)} /></Field>
        <div className="flex justify-end gap-2"><Button onClick={onClose}>Cancel</Button><Button type="submit" variant="primary" disabled={busy || !to.trim() || !subject.trim() || !body.trim()}>{busy && <Spinner className="h-3.5 w-3.5" />}Save</Button></div>
      </form>
    </Dialog>
  );
}
