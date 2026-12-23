import { useCallback, useEffect, useLayoutEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";
import { ArrowUp, ListTree, Plus, Square } from "lucide-react";
import type { AssistantMessage, Message, RunEvent, TraceStep } from "../api/types";
import { useApi, useToast } from "../lib/context";
import { errorText } from "../lib/format";
import { useChats } from "../components/Shell";
import { Button, Dialog, Skeleton } from "../components/ui";
import { AssistantBlock, UserBubble } from "./Message";
import { TracePanel } from "./TracePanel";

const SUGGESTIONS = [
  "When does my passport expire?",
  "Add milk to my shopping list",
  "Delete the old spike note",
  "What's the latest Hermes Agent release?",
];

interface RunState {
  runId: string | null;
  stop: () => void;
  question: string;
  steps: TraceStep[];
  running: boolean;
}

/** /chat with no id: open the newest chat (or a new one). /chat?ask=... starts a new chat with that question typed in. */
export function ChatIndex() {
  const { chats, refresh } = useChats();
  const { api } = useApi();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const ask = params.get("ask");
  const started = useRef(false);

  useEffect(() => {
    if (started.current) return;
    if (ask) {
      started.current = true;
      void api.chat.create().then(async (c) => { await refresh(); navigate(`/chat/${c.id}?ask=${encodeURIComponent(ask)}`, { replace: true }); });
    } else if (chats.length) {
      started.current = true;
      navigate(`/chat/${chats[0].id}`, { replace: true });
    }
  }, [ask, chats, api, navigate, refresh]);

  return <div className="p-8"><Skeleton className="h-6 w-56" /></div>;
}

export function ChatPage() {
  const { chatId = "" } = useParams();
  const { api, storageChanged } = useApi();
  const toast = useToast();
  const { chats, refresh, newChat } = useChats();
  const [params, setParams] = useSearchParams();
  const [messages, setMessages] = useState<Message[] | null>(null);
  const [run, setRun] = useState<RunState | null>(null);
  const [draft, setDraft] = useState("");
  const [approving, setApproving] = useState(false);
  const [traceOpen, setTraceOpen] = useState(false);
  const bottom = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const runRef = useRef<RunState | null>(null);
  runRef.current = run;

  const chat = chats.find((c) => c.id === chatId);

  // load history when the chat changes; detach from any run of the previous chat
  useEffect(() => {
    let alive = true;
    runRef.current?.stop();
    setRun(null);
    setMessages(null);
    api.chat.history(chatId).then((h) => alive && setMessages(h)).catch((e) => toast({ title: "Couldn't load this chat", body: errorText(e), tone: "error" }));
    return () => { alive = false; };
  }, [api, chatId, toast]);

  // ?ask=... from the Knowledge screen: type the question in, don't send it
  useEffect(() => {
    const ask = params.get("ask");
    if (ask) {
      setDraft(ask);
      setParams({}, { replace: true });
      input.current?.focus();
    }
  }, [params, setParams]);

  useLayoutEffect(() => {
    bottom.current?.scrollIntoView({ block: "end" });
  }, [messages]);

  // textarea grows with its content
  useLayoutEffect(() => {
    const el = input.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`;
  }, [draft]);

  const updateReply = useCallback((fn: (m: AssistantMessage) => AssistantMessage) => {
    setMessages((ms) => {
      if (!ms) return ms;
      const i = ms.map((m) => m.role).lastIndexOf("assistant");
      if (i < 0) return ms;
      const copy = ms.slice();
      copy[i] = fn(copy[i] as AssistantMessage);
      return copy;
    });
  }, []);

  const onEvent = useCallback((e: RunEvent) => {
    switch (e.type) {
      case "delegation.start":
        updateReply((m) => ({ ...m, delegation: { agent: e.agent, also: e.also, steps: 0, status: "running" } }));
        break;
      case "tool.started":
        setRun((r) => r && { ...r, steps: [...r.steps, e.step] });
        break;
      case "tool.completed":
        setRun((r) => r && { ...r, steps: r.steps.map((s) => (s.id === e.stepId ? { ...s, status: e.status, durationMs: e.durationMs } : s)) });
        break;
      case "approval.request":
        updateReply((m) => ({ ...m, approval: { ...e.approval, state: "pending" }, delegation: m.delegation && { ...m.delegation, status: "waiting" } }));
        setRun((r) => r && { ...r, steps: [...r.steps, { id: `ap-${e.approval.id}`, agent: e.approval.agent, tool: "approval", preview: `${e.approval.action} ${e.approval.path}: waiting for you`, status: "waiting" }] });
        break;
      case "approval.resolved":
        updateReply((m) => ({ ...m, approval: m.approval && { ...m.approval, state: e.choice }, delegation: m.delegation && { ...m.delegation, status: "running" } }));
        setRun((r) => r && { ...r, steps: r.steps.map((s) => (s.id === `ap-${e.approvalId}` ? { ...s, status: e.choice === "approved" ? "done" : "error", preview: s.preview.replace("waiting for you", e.choice) } : s)) });
        break;
      case "delegation.complete":
        updateReply((m) => ({ ...m, delegation: { agent: e.agent, also: e.also, steps: e.steps, durationMs: e.durationMs, status: e.ok ? "done" : "failed" } }));
        break;
      case "message.delta":
        updateReply((m) => ({ ...m, status: "streaming", text: m.text + e.text }));
        break;
      case "run.completed":
        updateReply((m) => ({ ...m, status: "done", text: e.text, citations: e.citations, report: e.report }));
        setRun((r) => r && { ...r, running: false });
        if (e.report?.done.length) storageChanged();
        void refresh();
        break;
      case "run.failed":
        updateReply((m) => ({ ...m, status: "error", text: e.error }));
        setRun((r) => r && { ...r, running: false });
        break;
    }
  }, [refresh, storageChanged, updateReply]);

  async function send(text: string) {
    const t = text.trim();
    if (!t || run?.running || !messages) return;
    setDraft("");
    const now = new Date().toISOString();
    setMessages((ms) => [
      ...(ms ?? []),
      { id: `u-${now}`, role: "user", text: t, at: now },
      { id: `a-${now}`, role: "assistant", status: "thinking", text: "", at: now },
    ]);
    setRun({ runId: null, stop: () => {}, question: t, steps: [], running: true });
    try {
      const { runId, stop } = await api.chat.send(chatId, t, onEvent);
      setRun((r) => r && { ...r, runId, stop });
    } catch (e) {
      onEvent({ type: "run.failed", error: errorText(e) });
    }
  }

  async function decide(choice: "approved" | "denied") {
    if (!run?.runId) return;
    const pending = messages?.findLast((m): m is AssistantMessage => m.role === "assistant")?.approval;
    if (!pending) return;
    setApproving(true);
    try {
      await api.chat.respond(run.runId, pending.id, choice);
    } catch (e) {
      toast({ title: "Couldn't send your answer", body: errorText(e), tone: "error" });
    } finally {
      setApproving(false);
    }
  }

  function stop() {
    run?.stop();
    setRun((r) => r && { ...r, running: false });
    updateReply((m) => (m.status === "done" ? m : { ...m, status: "error", text: "Stopped. Argus may still finish this in the background." }));
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    void send(draft);
  }

  function onKey(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      void send(draft);
    }
  }

  const liveSteps = run?.steps.filter((s) => s.agent !== "argus" && s.tool !== "approval").length ?? 0;
  const lastAssistant = messages?.findLast((m) => m.role === "assistant");
  const specialists = new Set(messages?.flatMap((m) => (m.role === "assistant" && m.delegation ? [m.delegation.agent, ...(m.delegation.also ?? [])] : [])));
  const requests = messages?.filter((m) => m.role === "user").length ?? 0;
  const trace = <TracePanel question={run?.question ?? null} steps={run?.steps ?? []} running={!!run?.running} />;

  return (
    <div className="flex min-h-0 flex-1">
      <section aria-label="Conversation" className="flex min-w-0 flex-1 flex-col border-line bg-surface xl:border-r">
        <header className="sticky top-14 z-10 flex flex-wrap items-center justify-between gap-3 border-b border-line bg-surface/95 px-5 py-3.5 backdrop-blur sm:px-7 lg:top-0">
          <div className="min-w-0">
            <h1 className="truncate font-display text-[18px] font-semibold">{chat?.title ?? "Chat"}</h1>
            <div className="text-[12px] text-muted">
              {requests === 0 ? "No messages yet" : `${requests} request${requests === 1 ? "" : "s"} · ${specialists.size} specialist${specialists.size === 1 ? "" : "s"} used`}
            </div>
          </div>
          <div className="flex gap-2">
            <Button className="xl:hidden" onClick={() => setTraceOpen(true)}><ListTree size={16} aria-hidden />Trace</Button>
            <Button onClick={() => void newChat()}><Plus size={16} aria-hidden />New chat</Button>
          </div>
        </header>

        <div className="mx-auto flex w-full max-w-[780px] flex-1 flex-col gap-6 px-5 py-7 sm:px-7">
          {!messages ? (
            <div className="flex flex-col gap-4"><Skeleton className="ml-auto h-10 w-64" /><Skeleton className="h-16 w-full" /><Skeleton className="ml-auto h-10 w-48" /></div>
          ) : messages.length === 0 ? (
            <div className="flex flex-1 flex-col items-center justify-center gap-5 py-10 text-center">
              <div>
                <h2 className="font-display text-[24px] font-semibold">What can I do for you?</h2>
                <p className="mt-1 text-muted">I answer from your notes, change files in storage/, and look things up on the web.</p>
              </div>
              <div className="grid w-full max-w-[560px] gap-2 sm:grid-cols-2">
                {SUGGESTIONS.map((s) => (
                  <button key={s} onClick={() => void send(s)} className="rounded-xl border border-line bg-surface px-4 py-3 text-left text-[13px] transition-colors hover:border-control hover:bg-subtle">
                    {s}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            messages.map((m) => (m.role === "user"
              ? <UserBubble key={m.id} m={m} />
              : <AssistantBlock key={m.id} m={m} liveSteps={m === lastAssistant ? liveSteps : 0} onApprove={decide} busyApproval={approving} />))
          )}
          <div ref={bottom} />
        </div>

        <form onSubmit={onSubmit} className="sticky bottom-0 border-t border-line bg-surface/95 px-5 pb-5 pt-3.5 backdrop-blur sm:px-7">
          <div className="mx-auto flex max-w-[780px] flex-col gap-1.5">
            <label htmlFor="msg" className="sr-only">Message Argus</label>
            <div className="flex items-end gap-2 rounded-2xl border border-control bg-surface p-1.5 pl-3.5 transition-shadow focus-within:border-accent focus-within:ring-2 focus-within:ring-accent/20">
              <textarea
                id="msg"
                ref={input}
                rows={1}
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                onKeyDown={onKey}
                placeholder="Ask, search your notes, or change a file…"
                className="max-h-[200px] min-h-[40px] flex-1 resize-none bg-transparent py-2 text-[14px] leading-6 placeholder:text-faint focus:outline-none"
              />
              {run?.running ? (
                <Button variant="outline" size="lg" className="w-11 px-0" aria-label="Stop" onClick={stop}><Square size={14} fill="currentColor" /></Button>
              ) : (
                <Button type="submit" variant="primary" size="lg" className="w-11 px-0" aria-label="Send" disabled={!draft.trim() || !messages}><ArrowUp size={18} /></Button>
              )}
            </div>
            <div className="px-1 text-[11px] text-faint">Enter to send · Shift+Enter for a new line · deletes and overwrites always ask you first</div>
          </div>
        </form>
      </section>

      <aside className="sticky top-0 hidden max-h-screen self-start w-[340px] shrink-0 overflow-y-auto bg-ground px-5 py-5 xl:block">{trace}</aside>
      <Dialog open={traceOpen} onClose={() => setTraceOpen(false)} title="Trace" width="max-w-lg">{trace}</Dialog>
    </div>
  );
}
