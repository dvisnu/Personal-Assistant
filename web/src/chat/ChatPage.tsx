import { useCallback, useEffect, useLayoutEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";
import { ArrowDown, ArrowUp, PanelRight, Plus, Square } from "lucide-react";
import { useToast } from "../lib/context";
import { cn, errorText } from "../lib/format";
import { useFollowEnd, useMounted } from "../lib/scroll";
import { useStored } from "../lib/query";
import { useChats } from "../components/Shell";
import { Logo } from "../components/Logo";
import { agentColor, Button, CopyButton, Dialog, LoadError, Skeleton, Spinner } from "../components/ui";
import type { AgentId } from "../api/types";
import { AssistantBlock, plainText, UserBubble } from "./Message";
import { useChat } from "./store";
import { TracePanel } from "./TracePanel";

const SUGGESTIONS: [AgentId, string][] = [
  ["knowledge", "When does my passport expire?"],
  ["files", "Add milk to my shopping list"],
  ["calendar", "What's on this week?"],
  ["research", "What's the latest Hermes Agent release?"],
];
const WIDE = "(width >= 80rem)"; // room for the trace beside the chat (Tailwind's xl)

/** /chat with no id: open the newest chat, or a new one if there is none.
 *  /chat?ask=... (from Files and Knowledge): an empty chat with that question typed in, not sent. */
export function ChatIndex() {
  const { chats, error, store, refresh, emptyChat } = useChats();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const ask = params.get("ask");
  const [failed, setFailed] = useState<string | null>(null);
  const started = useRef(false);
  const mounted = useMounted();

  const start = useCallback(() => {
    setFailed(null);
    emptyChat().then((id) => {
      if (ask) store.setDraft(id, ask);
      if (mounted.current) void navigate(`/chat/${id}`, { replace: true });
    }).catch((e) => setFailed(errorText(e)));
  }, [ask, emptyChat, mounted, navigate, store]);

  useEffect(() => {
    if (started.current || (!ask && !chats)) return;
    started.current = true;
    if (!ask && chats?.length) void navigate(`/chat/${chats[0].id}`, { replace: true });
    else start();
  }, [ask, chats, navigate, start]);

  if (failed) return <LoadError title="Couldn't start a chat" error={failed} onRetry={start} />;
  if (error && !chats && !ask) return <LoadError title="Couldn't load your chats" error={error} onRetry={() => void refresh()} />;
  return <div className="p-8"><Skeleton className="h-6 w-56" /></div>;
}

export function ChatPage() {
  const { chatId = "" } = useParams();
  return <Conversation key={chatId} chatId={chatId} />;
}

function Conversation({ chatId }: { chatId: string }) {
  const toast = useToast();
  const { chats, store, newChat } = useChats();
  const { messages, loadError, run, draft } = useChat(store, chatId);
  const [traceOpen, setTraceOpen] = useState(false); // on small screens: in a dialog
  const [docked, setDocked] = useStored("argus.trace", true); // on big ones: beside the chat
  const input = useRef<HTMLTextAreaElement>(null);
  const { box, content, atEnd, toEnd } = useFollowEnd({
    ready: !!messages,
    start: store.scroll.get(chatId) ?? null,
    onLeave: (top) => store.scroll.set(chatId, top),
  });

  const chat = chats?.find((c) => c.id === chatId);

  useEffect(() => { void store.open(chatId); }, [store, chatId]);

  // Ready to type, except on touch screens, where it would push up the keyboard.
  useEffect(() => { if (matchMedia("(hover: hover)").matches) input.current?.focus({ preventScroll: true }); }, []);

  // Only messages that arrive while you watch slide in, not the whole history on every visit.
  const seen = useRef<Set<string> | null>(null);
  if (messages && !seen.current) seen.current = new Set(messages.map((m) => m.id));

  // textarea grows with its content
  useLayoutEffect(() => {
    const el = input.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`;
  }, [draft]);

  function send(text: string) {
    if (!text.trim() || run?.running || !messages) return;
    if (text === draft) store.setDraft(chatId, "");
    toEnd();
    void store.send(chatId, text);
  }

  const decide = useCallback(async (approvalId: string, choice: "approved" | "denied") => {
    const problem = await store.decide(chatId, approvalId, choice);
    if (problem) toast({ title: "Your answer didn't arrive", body: problem, tone: "error" });
  }, [store, chatId, toast]);

  /** Puts an old message back in the box, to change and send again. */
  const edit = useCallback((text: string) => {
    const before = store.get(chatId).draft;
    store.setDraft(chatId, text);
    if (before.trim() && before !== text) toast({ title: "What you were typing was replaced", action: { label: "Undo", run: () => store.setDraft(chatId, before) } });
    input.current?.focus();
  }, [store, chatId, toast]);

  const again = useCallback((question: string) => {
    if (store.get(chatId).run?.running) return toast({ title: "Argus is still working", body: "Wait for the answer, or stop it first." });
    toEnd();
    void store.send(chatId, question);
  }, [store, chatId, toast, toEnd]);

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    send(draft);
  }

  function onKey(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      send(draft);
    }
  }

  const liveSteps = run?.steps.filter((s) => s.agent !== "argus" && s.tool !== "approval").length ?? 0;
  const lastReply = messages?.findLast((m) => m.role === "assistant");
  const waiting = !!run?.running && !!lastReply?.approvals?.some((a) => a.state === "pending");
  const specialists = new Set(messages?.flatMap((m) => (m.role === "assistant" && m.delegation ? [m.delegation.agent, ...(m.delegation.also ?? [])] : [])));
  const requests = messages?.filter((m) => m.role === "user").length ?? 0;
  const trace = { question: run?.question ?? null, steps: run?.steps ?? [], running: !!run?.running };

  return (
    <main className="flex min-h-0 flex-1 animate-fade">
      <section aria-label="Conversation" className="flex min-h-0 min-w-0 flex-1 flex-col bg-surface">
        <header className="flex shrink-0 items-center justify-between gap-3 border-b border-line px-4 py-3 sm:px-6">
          <div className="min-w-0">
            <h1 className="truncate text-[18px] font-semibold leading-tight tracking-[-0.01em]">{chat?.title ?? "Chat"}</h1>
            <div className="truncate text-[13px] text-muted">
              {!messages ? "Loading…" : requests === 0 ? "No messages yet" : `${requests} request${requests === 1 ? "" : "s"}, ${specialists.size} specialist${specialists.size === 1 ? "" : "s"} used`}
            </div>
          </div>
          <div className="flex shrink-0 gap-2">
            <CopyButton variant="outline" size="md" icon={16} label="Copy chat" hideLabel="max-nav:sr-only" disabled={!messages?.length}
              text={() => messages!.map((m) => `${m.role === "user" ? "You" : "Argus"}: ${plainText(m) || "(no answer yet)"}`).join("\n\n")} />
            <Button aria-pressed={docked} onClick={() => (matchMedia(WIDE).matches ? setDocked(!docked) : setTraceOpen(true))}>
              {run?.running && !docked ? <Spinner /> : <PanelRight size={16} aria-hidden />}<span className="max-nav:sr-only">Trace</span>
            </Button>
            <Button onClick={() => void newChat()}><Plus size={16} aria-hidden /><span className="max-nav:sr-only">New chat</span></Button>
          </div>
        </header>

        <div className="relative min-h-0 flex-1">
          <div ref={box} data-testid="messages" className="h-full overflow-y-auto overscroll-contain [scrollbar-gutter:stable]">
            <div ref={content} className="mx-auto flex min-h-full w-full max-w-[780px] flex-col gap-6 px-4 py-6 sm:px-6">
              {!messages ? (
                loadError ? <LoadError title="Couldn't load this chat" error={loadError} onRetry={() => void store.open(chatId)} />
                : <div className="flex flex-col gap-4"><Skeleton className="ml-auto h-10 w-64" /><Skeleton className="h-16 w-full" /><Skeleton className="ml-auto h-10 w-48" /></div>
              ) : messages.length === 0 ? (
                <div className="flex flex-1 flex-col items-center justify-center gap-4 py-6 text-center">
                  <Logo kind="full" className="h-auto w-[min(430px,78vw)]" />
                  <div>
                    <h2 className="text-[27px] font-semibold leading-tight tracking-[-0.02em]">What can I do for you?</h2>
                    <p className="mt-1 text-muted">I answer from your notes, change files, and look things up.</p>
                  </div>
                  <div className="mt-2 grid w-full max-w-[600px] gap-2 sm:grid-cols-2">
                    {SUGGESTIONS.map(([agent, s]) => (
                      <button key={s} style={agentColor(agent)} onClick={() => send(s)} className="flex flex-col gap-0.5 rounded-xl border border-line px-4 py-3 text-left transition-[background-color,border-color,translate] duration-300 ease-spring hover:-translate-y-0.5 hover:border-(--c) hover:bg-(--c)/7">
                        <span className="text-[13px] font-medium capitalize text-(--c)">{agent}</span>{s}
                      </button>
                    ))}
                  </div>
                </div>
              ) : (
                messages.map((m, i) => {
                  if (m.role === "user") return <UserBubble key={m.id} m={m} isNew={!seen.current?.has(m.id)} onEdit={edit} />;
                  const asked = messages[i - 1];
                  return <AssistantBlock key={m.id} m={m} isNew={!seen.current?.has(m.id)} liveSteps={m === lastReply ? liveSteps : 0} onDecide={decide} question={asked?.role === "user" ? asked.text : undefined} onAgain={again} />;
                })
              )}
            </div>
          </div>
          {messages && !atEnd && (
            <Button size="sm" variant={waiting ? "primary" : "outline"} onClick={() => toEnd(true)}
              className="absolute! bottom-3 left-1/2 -translate-x-1/2 animate-fade rounded-full! shadow-lg shadow-black/15">
              <ArrowDown size={14} aria-hidden />{waiting ? "Argus needs your approval" : "Latest"}
            </Button>
          )}
        </div>

        <form onSubmit={onSubmit} className="bottom-bar shrink-0 px-3 pb-4 pt-2 sm:px-6">
          <div className="mx-auto flex max-w-[780px] flex-col gap-1.5">
            <label htmlFor="msg" className="sr-only">Message Argus</label>
            <div className="flex items-end gap-2 rounded-[17px] border border-control bg-surface p-1.5 pl-4 transition-[border-color,box-shadow] focus-within:border-accent focus-within:ring-3 focus-within:ring-accent/18">
              <textarea
                id="msg"
                ref={input}
                rows={1}
                value={draft}
                onChange={(e) => store.setDraft(chatId, e.target.value)}
                onKeyDown={onKey}
                placeholder={matchMedia("(width < 40rem)").matches ? "Message Argus…" : "Ask, search your notes, or change a file…"}
                className="max-h-[200px] min-h-[42px] min-w-0 flex-1 resize-none bg-transparent py-[9px] text-[16px] leading-6 placeholder:text-muted focus:outline-none"
              />
              {run?.running ? (
                <Button key="stop" variant="outline" size="icon" aria-label={run.stopping ? "Stopping" : "Stop"} disabled={run.stopping} onClick={() => store.stop(chatId)}>
                  {run.stopping ? <Spinner /> : <Square size={14} fill="currentColor" />}
                </Button>
              ) : (
                <Button key="send" type="submit" variant="primary" size="icon" aria-label="Send" disabled={!draft.trim() || !messages}><ArrowUp size={19} /></Button>
              )}
            </div>
            <div className="px-1 text-[13px] text-muted">Enter to send. Deletes and overwrites always ask you first.</div>
          </div>
        </form>
      </section>

      <aside aria-label="Trace" inert={!docked} className={cn("hidden min-h-0 shrink-0 overflow-hidden border-l transition-[width,visibility] duration-400 ease-spring xl:block", docked ? "w-[320px] border-line" : "invisible w-0 border-transparent")}>
        <div className="h-full w-[319px] px-5 py-4"><TracePanel {...trace} onHide={() => setDocked(false)} /></div>
      </aside>
      <Dialog open={traceOpen} onClose={() => setTraceOpen(false)} title={trace.running ? "Live trace" : "Last trace"} width="max-w-lg"><TracePanel {...trace} inDialog /></Dialog>
    </main>
  );
}
