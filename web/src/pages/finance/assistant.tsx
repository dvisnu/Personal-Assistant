import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { ArrowDown, ArrowUp, Check, ChevronDown, Eraser, Maximize2, Minimize2, Paperclip, Pencil, RefreshCw, RotateCcw, Square, Undo2, X } from "lucide-react";
import type { FinanceMessage, FinanceNote, FinanceProgress, NoteAct } from "../../api/types";
import { RichText } from "../../chat/Message";
import { useApi, useToast } from "../../lib/context";
import { cn, errorText, formatWhen } from "../../lib/format";
import { useKept, useStored } from "../../lib/query";
import { useFollowEnd } from "../../lib/scroll";
import { AgentTile, Button, CopyButton, IconButton, Spinner } from "../../components/ui";
import { CategorySelect, Chip } from "./parts";
import { dayName, SHEET, useFinance } from "./use";

const time = (at?: string) => (at ? new Date(at).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" }) : "");

/** The assistant beside the page: a chat about your money, and what it noticed. On a narrow page it is a sheet at the bottom. */
export function Assistant({ onProgress, onReload }: { onProgress: (p: FinanceProgress) => void; onReload: () => Promise<void> }) {
  const { api } = useApi();
  const toast = useToast();
  const { now, open } = useFinance();
  const ai = now.ai;
  const [text, setText] = useKept("finance.ask", "");
  const [sheet, setSheet] = useKept(SHEET, false);
  const [wide, setWide] = useStored("finance.wide", false);
  const [sending, setSending] = useState<string | null>(null); // on its way to the server
  const thread = ai.thread, talked = thread.length > 0 || sending !== null, working = ai.busy || sending !== null;
  const input = useRef<HTMLTextAreaElement>(null);
  const { box, content, atEnd, toEnd } = useFollowEnd();
  const count = useRef(thread.length);
  useEffect(() => { if (thread.length > count.current) toEnd(); count.current = thread.length; }, [thread.length, toEnd]);

  async function call(action: string, body: Record<string, unknown> = {}) {
    try {
      return await api.finance.act<FinanceProgress>(action, body);
    } catch (e) {
      toast({ title: "That didn't work", body: errorText(e), tone: "error" });
      return null;
    }
  }
  async function run(action: string, body: Record<string, unknown>) {
    const p = await call(action, body);
    if (!p) return false;
    onProgress(p);
    if (!p.busy) await onReload(); // written down without the model
    return true;
  }
  async function send(message: string) {
    if (!message.trim() || working) return;
    const typed = message === text;
    setSheet(true);
    setSending(message.trim());
    if (typed) setText("");
    toEnd();
    const sent = await run("ai-send", { text: message });
    setSending(null);
    if (!sent && typed) setText((t) => t || message); // nothing is lost
  }
  async function stop() {
    const p = await call("ai-stop");
    if (p) { onProgress(p); await onReload(); }
    input.current?.focus();
  }
  async function clear() {
    const p = await call("ai-clear");
    if (p) onProgress(p);
    input.current?.focus();
  }
  const edit = (t: string) => { setText(t); input.current?.focus(); };
  const submit = (e: FormEvent) => { e.preventDefault(); void send(text); };
  const key = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void send(text); }
    const last = thread.findLast((m) => m.me)?.me;
    if (e.key === "ArrowUp" && !text && last) { e.preventDefault(); edit(last); }
  };
  const ideas = now.entries.length ? ["What can I cut?", "How am I doing?", "Can I afford "] : ["200 lunch and 60 auto", "My rent is 9000 on the 1st"];
  const question = thread.findLast((m) => m.me !== undefined);

  return (
    <aside aria-label="Finance assistant" className={cn("money-panel absolute inset-x-0 bottom-0 z-20 flex flex-col rounded-t-[18px] border-t border-line bg-surface shadow-[0_-8px_30px_#0002]", sheet && "h-[82%]", wide && "is-wide",
      "@min-[1000px]:static @min-[1000px]:h-auto @min-[1000px]:shrink-0 @min-[1000px]:rounded-none @min-[1000px]:border-l @min-[1000px]:border-t-0 @min-[1000px]:shadow-none", wide ? "@min-[1000px]:w-[min(520px,46%)]" : "@min-[1000px]:w-[360px]")}
      onKeyDown={(e) => { if (e.key === "Escape") setSheet(false); }}>
      <header className={cn("shrink-0 items-center gap-1 border-b border-line py-3 pl-4 pr-2 @min-[1000px]:flex", sheet ? "flex" : "hidden")}>
        <AgentTile agent="finance" className="mr-1.5" />
        <div className="min-w-0 flex-1"><h2 className="font-semibold">Finance</h2><p className="truncate text-[13px] text-muted">Your notebook, never your bank</p></div>
        {thread.length > 0 && <IconButton label="Clear the chat. Your entries stay" onClick={() => void clear()}><Eraser size={17} /></IconButton>}
        <IconButton label={wide ? "Make the chat narrower" : "Make the chat wider"} aria-pressed={wide} className="hidden! @min-[1000px]:grid!" onClick={() => setWide(!wide)}>{wide ? <Minimize2 size={16} /> : <Maximize2 size={16} />}</IconButton>
        <IconButton label="Close" className="@min-[1000px]:hidden" onClick={() => setSheet(false)}><X size={18} /></IconButton>
      </header>

      <Notes hidden={!sheet} talked={talked} onLook={async () => { const p = await call("ai-look", { force: true }); if (p) onProgress(p); }} />

      <div className={cn("relative min-h-0 flex-1 @min-[1000px]:block", !(sheet && talked) && "hidden", !talked && "@min-[1000px]:hidden")}>
        <div ref={box} role="log" aria-label="Chat with Finance" className="h-full overflow-y-auto overscroll-contain px-4 py-3.5">
          <div ref={content} className="flex min-h-full flex-col justify-end gap-3.5">
            {thread.map((m, i) => (
              <Message key={m.id} m={m} day={m.at && m.at.slice(0, 10) !== thread[i - 1]?.at?.slice(0, 10) ? m.at.slice(0, 10) : undefined} onEdit={edit}
                onAgain={i === thread.length - 1 && !working && question && !m.entries && !m.done ? () => void run("ai-again", { id: question.id }) : undefined} />
            ))}
            {sending !== null && !ai.busy && <Mine text={sending} />}
            {working && <p className="flex items-center gap-2.5 text-muted" role="status"><span className="flex gap-1" aria-hidden>{[0, 1, 2].map((n) => <i key={n} className="h-1.5 w-1.5 animate-pulse-dot rounded-full bg-muted" style={{ animationDelay: `${n * 180}ms` }} />)}</span>{ai.step || "Reading your notebook"}</p>}
          </div>
        </div>
        {!atEnd && <Button size="sm" className="absolute bottom-2 left-1/2 -translate-x-1/2 rounded-full! shadow-md" onClick={() => toEnd(true)}><ArrowDown size={14} aria-hidden />Newest</Button>}
      </div>

      <form onSubmit={submit} className={cn("grid shrink-0 gap-2.5 px-3 pb-3.5 pt-2.5 @min-[1000px]:border-t @min-[1000px]:border-line", sheet && "border-t border-line")}>
        {!text && !working && <div className={cn("gap-1.5 overflow-x-auto [scrollbar-width:none] @min-[1000px]:flex", sheet ? "flex" : "hidden")}>{ideas.map((t) => <Chip key={t} onClick={() => { if (t.endsWith(" ")) edit(t); else void send(t); }}>{t.endsWith(" ") ? `${t.trim()}…` : t}</Chip>)}</div>}
        <div className="flex items-end gap-1 rounded-[14px] border border-control bg-surface p-1 focus-within:border-accent focus-within:ring-3 focus-within:ring-accent/18">
          <IconButton label="Import a bank statement" className="h-10! w-10!" onClick={() => open({ kind: "statement" })}><Paperclip size={17} /></IconButton>
          <textarea ref={input} rows={1} value={text} maxLength={2000} onChange={(e) => setText(e.target.value)} onKeyDown={key} onFocus={() => setSheet(true)} aria-label="Tell Finance what you spent, or ask" placeholder="What did you spend? Or ask"
            className="field-sizing-content max-h-40 min-h-10 min-w-0 flex-1 resize-none bg-transparent px-1 py-2 text-[16px] leading-6 placeholder:text-muted focus:outline-none" />
          {working ? <Button variant="primary" size="icon" className="h-10! w-10! rounded-[10px]!" aria-label="Stop" title="Stop" onClick={() => void stop()}><Square size={14} fill="currentColor" /></Button>
            : <Button type="submit" variant="primary" size="icon" className="h-10! w-10! rounded-[10px]!" aria-label="Send" disabled={!text.trim()}><ArrowUp size={18} /></Button>}
        </div>
      </form>
    </aside>
  );
}

/** What it noticed. Fills the panel until you talk; after that it is one line you can open. */
function Notes({ hidden, talked, onLook }: { hidden: boolean; talked: boolean; onLook: () => void }) {
  const { now } = useFinance();
  const ai = now.ai, n = ai.notes.length;
  const [pick, setPick] = useKept<boolean | null>("finance.notes", null);
  const open = !talked || (pick ?? false);
  const title = ai.looking ? "Looking at your month" : n ? "Worth knowing" : now.entries.length ? "Nothing stands out" : "Start by telling me";
  const bad = ai.notes.some((x) => x.tone === "bad");
  return (
    <section aria-label="What Finance noticed" className={cn("min-h-0 flex-col @min-[1000px]:flex", hidden ? "hidden" : "flex", talked ? cn("shrink-0 border-b border-line", open && "max-h-[48%]") : "flex-1")}>
      <div className="flex shrink-0 items-center gap-1 px-4 pr-2">
        {talked ? (
          <button type="button" aria-expanded={open} onClick={() => setPick(!open)} className="flex min-h-11 min-w-0 flex-1 items-center gap-2 text-left text-[14px] font-semibold">
            <ChevronDown size={16} className={cn("shrink-0 text-muted transition-transform", !open && "-rotate-90")} aria-hidden />{title}
            {n > 0 && <span className={cn("min-w-[19px] rounded-full px-1.5 text-center text-[12px] leading-[19px]", bad ? "bg-danger text-surface" : "bg-line text-ink")}>{n}</span>}
          </button>
        ) : <h3 className="flex min-h-11 flex-1 items-center text-[14px] font-semibold">{title}</h3>}
        {ai.looking ? <Spinner className="mr-2 text-muted" /> : now.entries.length > 0 && open && <IconButton small label={ai.lookedAt ? `Look again. Last time: ${formatWhen(ai.lookedAt)}` : "Look now"} onClick={onLook}><RefreshCw size={14} /></IconButton>}
      </div>
      {open && (
        <div className="flex min-h-0 flex-col gap-3 overflow-y-auto px-4 pb-3.5">
          {!ai.looking && ai.lookError && <p className="text-[13px] text-muted">The assistant couldn't look just now, so these are the notebook's own words. {ai.lookError}</p>}
          {!n && !ai.looking && <p className="text-muted">{now.entries.length ? "When something is worth knowing about your money, it shows up here." : "Write what you spent, in your own words, or add a bank statement. I'll sort it and keep count."}</p>}
          {ai.notes.map((x) => <Note key={x.id} n={x} />)}
        </div>
      )}
    </section>
  );
}

function Note({ n }: { n: FinanceNote }) {
  const { show, act } = useFinance();
  const bar = { bad: "border-l-danger", warn: "border-l-gold", good: "border-l-finance", info: "border-l-control" }[n.tone];
  return (
    <section className={cn("grid gap-2 rounded-xl border border-l-[3px] border-line bg-subtle py-3 pl-3.5 pr-3", bar)}>
      <div className="flex items-start gap-1"><h4 className="min-w-0 flex-1 font-semibold [overflow-wrap:anywhere]">{n.title}</h4><IconButton small className="-mr-1 -mt-0.5" label={`Hide "${n.title}"`} onClick={() => void act("ai-hide", { id: n.id })}><X size={14} /></IconButton></div>
      <p className="text-body [overflow-wrap:anywhere]">{n.text}</p>
      {n.rows.length > 0 && <details className="group text-[13px] text-muted"><summary className="flex w-fit cursor-pointer list-none items-center gap-1 hover:text-ink"><ChevronDown size={14} className="transition-transform group-open:rotate-180" aria-hidden />How I know</summary><ul className="mt-1.5 grid gap-0.5">{n.rows.map(([name, value], i) => <li key={i} className="flex justify-between gap-3"><span className="min-w-0 [overflow-wrap:anywhere]">{name}</span><span className="shrink-0">{show(value)}</span></li>)}</ul></details>}
      {n.act && <ActButton act={n.act} id={`note:${n.id}`} />}
    </section>
  );
}

/** A change it offers. The words on it are the notebook's, not the model's. */
function ActButton({ act: a, id }: { act: NoteAct; id: string }) {
  const { press } = useFinance();
  const [done, setDone] = useStored(`finance.done:${id}`, false);
  const [busy, setBusy] = useState(false);
  return <Button size="sm" disabled={busy || done} className="h-auto! min-h-8 max-w-full whitespace-normal! justify-self-start py-1 text-left [overflow-wrap:anywhere]" onClick={async () => { setBusy(true); if (await press(a)) setDone(id.startsWith("offer:")); setBusy(false); }}>{busy ? <Spinner className="h-3.5 w-3.5" /> : done && <Check size={14} aria-hidden />}{a.label}</Button>;
}

function Mine({ text, at, onEdit }: { text: string; at?: string; onEdit?: (text: string) => void }) {
  return (
    <div className="reveal -mb-2.5 flex max-w-[88%] flex-col items-end gap-0.5 self-end">
      <p className="whitespace-pre-line rounded-[16px_16px_5px_16px] bg-accent-tint px-3.5 py-2 [overflow-wrap:anywhere]">{text}</p>
      {onEdit && <div className="row-actions flex items-center transition-opacity"><span className="mr-1 text-[12px] text-muted">{time(at)}</span><CopyButton text={() => text} hideLabel="sr-only" /><IconButton small label="Write it again, changed" onClick={() => onEdit(text)}><Pencil size={14} /></IconButton></div>}
    </div>
  );
}

function Message({ m, day, onEdit, onAgain }: { m: FinanceMessage; day?: string; onEdit: (text: string) => void; onAgain?: () => void }) {
  const { show, act, today } = useFinance();
  const entries = m.entries ?? [], gone = entries.length > 0 && entries.every((e) => e.gone), done = m.done ?? [];
  const words = [m.text, m.answer].filter(Boolean).join("\n\n");
  return (
    <>
      {day && <p className="flex items-center gap-3 text-[12px] text-muted before:h-px before:flex-1 before:bg-line after:h-px after:flex-1 after:bg-line">{day === today ? "Today" : dayName(day)}</p>}
      {m.me !== undefined ? <Mine text={m.me} at={m.at} onEdit={onEdit} /> : (
        <div className="reveal grid gap-2 [overflow-wrap:anywhere]">
          {entries.length > 0 && (
            <div className={cn("rounded-xl border border-line px-3", gone && "opacity-60")}>
              <div className="flex min-h-9 items-center justify-between gap-2 text-[13px] text-muted">{gone ? "Taken back" : entries.length === 1 ? "Written down" : `${entries.length} written down`}{!gone && !!m.change && <Undo onClick={() => act("undo", { change: m.change }, "Undone")} />}</div>
              <ul>
                {entries.map((e) => (
                  <li key={e.id} className={cn("flex items-center gap-2 border-t border-line py-2", e.gone && "line-through")}>
                    <div className="min-w-0 flex-1">{e.what}<p className="text-[13px] text-muted">{e.date === today ? "Today" : dayName(e.date)}{e.paid !== null && e.paid !== e.amount && `, your share of ${show(e.paid)}`}</p></div>
                    {!e.gone && e.kind !== "transfer" && <CategorySelect e={e} className="max-w-[7.5rem]" />}
                    <b className="shrink-0 font-semibold">{e.kind === "income" && "+"}{show(e.amount)}</b>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {done.length > 0 && (
            <ul className="rounded-xl border border-line px-3">
              {done.map((d, i) => (
                <li key={i} className={cn("flex items-start gap-2 border-t border-line py-2 first:border-0", d.undone && "opacity-60")}>
                  <Check size={16} className="mt-0.5 shrink-0 text-finance" aria-hidden /><span className={cn("min-w-0 flex-1", d.undone && "line-through")}>{d.text}</span>
                  {d.undone ? <span className="shrink-0 text-[13px] text-muted">Taken back</span> : !!d.change && <Undo onClick={() => act("undo", { change: d.change }, "Undone")} />}
                </li>
              ))}
            </ul>
          )}
          {words && !(gone && !m.answer) && <div className={cn(m.error && "text-danger", m.stopped && "text-muted")}><RichText text={gone ? m.answer! : words} /></div>}
          {m.offers && <div className="flex flex-wrap gap-1.5">{m.offers.map((a, i) => <ActButton key={i} act={a} id={`offer:${m.at ?? ""}:${m.id}:${i}`} />)}</div>}
          {m.error || m.stopped ? onAgain && <Button size="sm" className="justify-self-start" onClick={onAgain}><RotateCcw size={14} aria-hidden />Try again</Button>
            : <div className="row-actions -mb-2 -ml-2 -mt-1.5 flex items-center transition-opacity">{words && <CopyButton text={() => words.replace(/\*\*/g, "")} hideLabel="sr-only" />}{onAgain && <IconButton small label="Ask again" onClick={onAgain}><RotateCcw size={14} /></IconButton>}<span className="ml-1 text-[12px] text-muted">{time(m.at)}</span></div>}
        </div>
      )}
    </>
  );
}

function Undo({ onClick }: { onClick: () => Promise<unknown> }) {
  const [busy, setBusy] = useState(false);
  return <Button size="sm" variant="ghost" className="-my-1 -mr-2 shrink-0" disabled={busy} onClick={async () => { setBusy(true); await onClick(); setBusy(false); }}><Undo2 size={14} aria-hidden />Undo</Button>;
}
