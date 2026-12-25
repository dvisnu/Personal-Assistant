import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent, type ReactNode } from "react";
import { Link } from "react-router";
import { ArrowDown, ArrowUp, Maximize2, MessageSquare, Minimize2, Plus, Square, X } from "lucide-react";
import { useToast } from "../lib/context";
import { cn, errorText } from "../lib/format";
import { useKept, useStored } from "../lib/query";
import { useFollowEnd } from "../lib/scroll";
import { useChats } from "../components/Shell";
import { Logo } from "../components/Logo";
import { Button, IconButton, LoadError, Spinner } from "../components/ui";
import { AssistantBlock, UserBubble } from "./Message";
import { useChat } from "./store";

/** A chat with Argus beside a page. It is a normal chat: the same one is in your chat list, and it can do the same things.
 *  On a narrow page it is a sheet at the bottom. */
export function SideChat({ name, title, hint, placeholder, ideas, intro, ask, onAnswered }: {
  /** Keeps this page's chat apart from others. */
  name: string; title: string; hint: string; placeholder: string; ideas: string[]; intro: ReactNode;
  /** Words another part of the page puts into the box. `n` goes up each time. */
  ask: { text: string; n: number };
  onAnswered: () => void;
}) {
  const { store, emptyChat, refresh } = useChats();
  const toast = useToast();
  const [chatId, setChatId] = useStored(`${name}.chat`, "");
  const [text, setText] = useKept(`${name}.ask`, "");
  const [sheet, setSheet] = useKept(`${name}.sheet`, false);
  const [wide, setWide] = useStored(`${name}.wide`, false);
  const [starting, setStarting] = useState(false);
  const { messages, loadError, run } = useChat(store, chatId);
  const talked = !!chatId && (messages === null || messages.length > 0), working = starting || !!run?.running;
  const panel = useRef<HTMLElement>(null), input = useRef<HTMLTextAreaElement>(null);
  const { box, content, atEnd, toEnd } = useFollowEnd({ ready: !!messages });

  useEffect(() => { if (chatId) void store.open(chatId); }, [store, chatId]);
  useEffect(() => { // messages for this chat need no pop-up while you can see it
    if (!chatId) return;
    store.watched = () => (panel.current?.offsetHeight ?? 0) > 200 ? chatId : "";
    return () => { store.watched = () => ""; };
  }, [store, chatId]);

  const was = useRef(false);
  useEffect(() => { if (was.current && !run?.running) onAnswered(); was.current = !!run?.running; }, [run?.running, onAnswered]);

  const asked = useRef(ask.n);
  useEffect(() => {
    if (ask.n === asked.current) return;
    asked.current = ask.n;
    setText(ask.text);
    setSheet(true);
    setTimeout(() => { const el = input.current; el?.focus(); el?.setSelectionRange(el.value.length, el.value.length); });
  }, [ask, setText, setSheet]);

  async function send(message: string) {
    if (!message.trim() || working) return;
    const typed = message === text;
    setSheet(true);
    setStarting(true);
    if (typed) setText("");
    try {
      let id = chatId;
      if (!id || loadError) { id = await emptyChat(); setChatId(id); }
      if (!store.get(id).messages) await store.open(id);
      toEnd();
      void store.send(id, message);
    } catch (e) {
      if (typed) setText((t) => t || message);
      toast({ title: "Couldn't start a chat", body: errorText(e), tone: "error" });
    } finally {
      setStarting(false);
    }
  }
  const submit = (e: FormEvent) => { e.preventDefault(); void send(text); };
  const last = messages?.findLast((m) => m.role === "user")?.text;
  const key = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void send(text); }
    if (e.key === "ArrowUp" && !text && last) { e.preventDefault(); setText(last); }
  };
  async function decide(approvalId: string, choice: "approved" | "denied") {
    const problem = await store.decide(chatId, approvalId, choice);
    if (problem) toast({ title: "Your answer didn't arrive", body: problem, tone: "error" });
  }
  const lastReply = messages?.findLast((m) => m.role === "assistant");
  const waiting = !!run?.running && !!lastReply?.approvals?.some((a) => a.state === "pending");
  const steps = run?.steps.filter((s) => s.agent !== "argus" && s.tool !== "approval").length ?? 0;

  return (
    <aside ref={panel} aria-label={title} className={cn("money-panel absolute inset-x-0 bottom-0 z-20 flex flex-col rounded-t-[18px] border-t border-line bg-surface shadow-[0_-8px_30px_#0002]", sheet && "h-[82%]", wide && "is-wide",
      "@min-[1000px]:static @min-[1000px]:h-auto @min-[1000px]:shrink-0 @min-[1000px]:rounded-none @min-[1000px]:border-l @min-[1000px]:border-t-0 @min-[1000px]:shadow-none", wide ? "@min-[1000px]:w-[min(520px,46%)]" : "@min-[1000px]:w-[360px]")}
      onKeyDown={(e) => { if (e.key === "Escape") setSheet(false); }}>
      <header className={cn("shrink-0 items-center gap-1 border-b border-line py-3 pl-4 pr-2 @min-[1000px]:flex", sheet ? "flex" : "hidden")}>
        <Logo className="mr-1.5 h-[30px] w-[30px]" />
        <div className="min-w-0 flex-1"><h2 className="font-semibold">{title}</h2><p className="truncate text-[13px] text-muted">{hint}</p></div>
        {talked && <>
          <IconButton label="Start a new chat here" disabled={working} onClick={() => { setChatId(""); void refresh(); input.current?.focus(); }}><Plus size={18} /></IconButton>
          <Link to={`/chat/${chatId}`} aria-label="Open it on the Chat page" title="Open it on the Chat page" className="grid h-11 w-11 shrink-0 place-items-center rounded-lg text-muted transition-colors hover:bg-hover hover:text-ink"><MessageSquare size={17} /></Link>
        </>}
        <IconButton label={wide ? "Make the chat narrower" : "Make the chat wider"} aria-pressed={wide} className="hidden! @min-[1000px]:grid!" onClick={() => setWide(!wide)}>{wide ? <Minimize2 size={16} /> : <Maximize2 size={16} />}</IconButton>
        <IconButton label="Close" className="@min-[1000px]:hidden" onClick={() => setSheet(false)}><X size={18} /></IconButton>
      </header>

      <div className={cn("relative min-h-0 flex-1 @min-[1000px]:block", !sheet && "hidden")}>
        <div ref={box} role="log" aria-label={`Chat: ${title}`} className="h-full overflow-y-auto overscroll-contain px-4 py-3.5">
          <div ref={content} className={cn("flex min-h-full flex-col gap-5", talked && "justify-end")}>
            {!talked ? <div className="text-muted">{intro}</div>
              : loadError ? <LoadError title="Couldn't load this chat" error={loadError} onRetry={() => void store.open(chatId)} />
              : !messages ? <Spinner className="self-center text-muted" />
              : messages.map((m, i) => {
                  if (m.role === "user") return <UserBubble key={m.id} m={m} isNew={false} onEdit={(t) => { setText(t); input.current?.focus(); }} />;
                  const q = messages[i - 1];
                  return <AssistantBlock key={m.id} m={m} isNew={false} liveSteps={m === lastReply ? steps : 0} onDecide={decide} question={q?.role === "user" ? q.text : undefined} onAgain={(t) => void send(t)} />;
                })}
          </div>
        </div>
        {talked && !atEnd && <Button size="sm" variant={waiting ? "primary" : "outline"} className="absolute! bottom-2 left-1/2 -translate-x-1/2 rounded-full! shadow-md" onClick={() => toEnd(true)}><ArrowDown size={14} aria-hidden />{waiting ? "Needs your yes" : "Newest"}</Button>}
      </div>

      <form onSubmit={submit} className={cn("grid shrink-0 gap-2.5 px-3 pb-3.5 pt-2.5 @min-[1000px]:border-t @min-[1000px]:border-line", sheet && "border-t border-line")}>
        {!text && !talked && <div className={cn("flex-wrap gap-1.5 @min-[1000px]:flex", sheet ? "flex" : "hidden")}>{ideas.map((t) => <button key={t} type="button" onClick={() => { setText(t); input.current?.focus(); }} className="rounded-2xl border border-line px-3 py-1.5 text-left text-[13px] text-body transition-colors hover:border-accent hover:bg-accent-tint">{t}</button>)}</div>}
        <div className="flex items-end gap-1 rounded-[14px] border border-control bg-surface p-1 pl-3 focus-within:border-accent focus-within:ring-3 focus-within:ring-accent/18">
          <textarea ref={input} rows={1} value={text} onChange={(e) => setText(e.target.value)} onKeyDown={key} onFocus={() => setSheet(true)} aria-label={placeholder} placeholder={placeholder}
            className="field-sizing-content max-h-40 min-h-10 min-w-0 flex-1 resize-none bg-transparent py-2 text-[16px] leading-6 placeholder:text-muted focus:outline-none" />
          {run?.running ? <Button variant="outline" size="icon" className="h-10! w-10! rounded-[10px]!" aria-label={run.stopping ? "Stopping" : "Stop"} disabled={run.stopping} onClick={() => store.stop(chatId)}>{run.stopping ? <Spinner /> : <Square size={14} fill="currentColor" />}</Button>
            : <Button type="submit" variant="primary" size="icon" className="h-10! w-10! rounded-[10px]!" aria-label="Send" disabled={!text.trim() || starting}>{starting ? <Spinner /> : <ArrowUp size={18} />}</Button>}
        </div>
      </form>
    </aside>
  );
}
