import { useCallback, useEffect, useLayoutEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";
import { ArrowDown, ArrowUp, ListTree, Plus, Square } from "lucide-react";
import { useToast } from "../lib/context";
import { errorText } from "../lib/format";
import { useFollowEnd, useMounted } from "../lib/scroll";
import { useChats } from "../components/Shell";
import { Button, Dialog, LoadError, Skeleton, Spinner } from "../components/ui";
import { AssistantBlock, UserBubble } from "./Message";
import { useChat } from "./store";
import { TracePanel } from "./TracePanel";

const SUGGESTIONS = [
  "When does my passport expire?",
  "Add milk to my shopping list",
  "Delete the old spike note",
  "What's the latest Hermes Agent release?",
];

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
  const [traceOpen, setTraceOpen] = useState(false);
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
    <div className="flex min-h-0 flex-1">
      <section aria-label="Conversation" className="flex min-h-0 min-w-0 flex-1 flex-col border-line bg-surface xl:border-r">
        <header className="flex shrink-0 items-center justify-between gap-3 border-b border-line px-5 py-3.5 sm:px-7">
          <div className="min-w-0">
            <h1 className="truncate font-display text-[18px] font-semibold">{chat?.title ?? "Chat"}</h1>
            <div className="text-[12px] text-muted">
              {!messages ? "Loading…" : requests === 0 ? "No messages yet" : `${requests} request${requests === 1 ? "" : "s"} · ${specialists.size} specialist${specialists.size === 1 ? "" : "s"} used`}
            </div>
          </div>
          <div className="flex shrink-0 gap-2">
            <Button className="xl:hidden" onClick={() => setTraceOpen(true)}>{run?.running ? <Spinner className="h-3.5 w-3.5 text-accent" /> : <ListTree size={16} aria-hidden />}Trace</Button>
            <Button onClick={() => void newChat()}><Plus size={16} aria-hidden />New chat</Button>
          </div>
        </header>

        <div className="relative min-h-0 flex-1">
          <div ref={box} data-testid="messages" className="h-full overflow-y-auto overscroll-contain [scrollbar-gutter:stable]">
            <div ref={content} className="mx-auto flex min-h-full w-full max-w-[780px] flex-col gap-6 px-5 py-7 sm:px-7">
              {!messages ? (
                loadError ? <LoadError title="Couldn't load this chat" error={loadError} onRetry={() => void store.open(chatId)} />
                : <div className="flex flex-col gap-4"><Skeleton className="ml-auto h-10 w-64" /><Skeleton className="h-16 w-full" /><Skeleton className="ml-auto h-10 w-48" /></div>
              ) : messages.length === 0 ? (
                <div className="flex flex-1 flex-col items-center justify-center gap-5 py-10 text-center">
                  <div>
                    <h2 className="font-display text-[24px] font-semibold">What can I do for you?</h2>
                    <p className="mt-1 text-muted">I answer from your notes, change files in storage/, and look things up on the web.</p>
                  </div>
                  <div className="grid w-full max-w-[560px] gap-2 sm:grid-cols-2">
                    {SUGGESTIONS.map((s) => (
                      <button key={s} onClick={() => send(s)} className="rounded-xl border border-line bg-surface px-4 py-3 text-left text-[13px] transition-colors hover:border-control hover:bg-subtle">
                        {s}
                      </button>
                    ))}
                  </div>
                </div>
              ) : (
                messages.map((m) => (m.role === "user"
                  ? <UserBubble key={m.id} m={m} isNew={!seen.current?.has(m.id)} />
                  : <AssistantBlock key={m.id} m={m} isNew={!seen.current?.has(m.id)} liveSteps={m === lastReply ? liveSteps : 0} onDecide={decide} />))
              )}
            </div>
          </div>
          {messages && !atEnd && (
            <Button size="sm" variant={waiting ? "dark" : "outline"} onClick={() => toEnd(true)}
              className="absolute bottom-3 left-1/2 -translate-x-1/2 animate-fade rounded-full! shadow-md shadow-black/10">
              <ArrowDown size={14} aria-hidden />{waiting ? "Argus needs your approval" : "Latest"}
            </Button>
          )}
        </div>

        <form onSubmit={onSubmit} className="shrink-0 border-t border-line px-5 pb-5 pt-3.5 sm:px-7">
          <div className="mx-auto flex max-w-[780px] flex-col gap-1.5">
            <label htmlFor="msg" className="sr-only">Message Argus</label>
            <div className="flex items-end gap-2 rounded-2xl border border-control bg-surface p-1.5 pl-3.5 transition-shadow focus-within:border-accent focus-within:ring-2 focus-within:ring-accent/20">
              <textarea
                id="msg"
                ref={input}
                rows={1}
                value={draft}
                onChange={(e) => store.setDraft(chatId, e.target.value)}
                onKeyDown={onKey}
                placeholder="Ask, search your notes, or change a file…"
                className="max-h-[200px] min-h-[40px] min-w-0 flex-1 resize-none bg-transparent py-2 text-[14px] leading-6 placeholder:text-faint focus:outline-none"
              />
              {run?.running ? (
                <Button key="stop" variant="outline" size="icon" aria-label={run.stopping ? "Stopping" : "Stop"} disabled={run.stopping} onClick={() => store.stop(chatId)}>
                  {run.stopping ? <Spinner /> : <Square size={14} fill="currentColor" />}
                </Button>
              ) : (
                <Button key="send" type="submit" variant="primary" size="icon" aria-label="Send" disabled={!draft.trim() || !messages}><ArrowUp size={18} /></Button>
              )}
            </div>
            <div className="px-1 text-[11px] text-faint">Enter to send · Shift+Enter for a new line · deletes and overwrites always ask you first</div>
          </div>
        </form>
      </section>

      <aside aria-label="Trace" className="hidden min-h-0 w-[340px] shrink-0 bg-ground px-5 py-5 xl:block"><TracePanel {...trace} /></aside>
      <Dialog open={traceOpen} onClose={() => setTraceOpen(false)} title="Trace" width="max-w-lg"><TracePanel {...trace} inDialog /></Dialog>
    </div>
  );
}
