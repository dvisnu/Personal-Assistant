import { useCallback, useSyncExternalStore } from "react";
import type { Api } from "../api/client";
import { ApiError } from "../api/client";
import { applyToReply, applyToSteps } from "../api/reduce";
import type { AgentId, Approval, AssistantMessage, LatestRun, Message, RunEvent, TraceStep } from "../api/types";
import { errorText } from "../lib/format";

// Chats live here, not in the chat screen. A screen disappears when you open another one; a run
// (its live trace, a permission card waiting for you) must not. The screen only shows a chat's state.

export interface ChatRun {
  runId: string | null; // null until the server answers
  question: string;
  steps: TraceStep[];
  running: boolean;
  stopping: boolean;
}

export interface ChatState {
  messages: Message[] | null; // null = not loaded yet
  loadError: string | null;
  run: ChatRun | null; // the newest run, also after it ended ("last trace")
  draft: string;
}

export type Activity = "running" | "waiting";

export interface ChatHooks {
  sent(chatId: string, text: string): void;
  asked(chatId: string, approval: Approval): void;
  ended(chatId: string, reply: AssistantMessage): void;
}

const EMPTY: ChatState = { messages: null, loadError: null, run: null, draft: "" };
const STOP_PATIENCE = 10_000;

const userCount = (ms: Message[]) => ms.filter((m) => m.role === "user" && !m.unsent).length;
const isReply = (m: Message): m is AssistantMessage => m.role === "assistant";
let ids = 0;
const uid = (p: string) => `${p}-local-${++ids}`;

export class ChatStore {
  hooks: ChatHooks = { sent() {}, asked() {}, ended() {} };
  /** The chat shown beside a page right now, or "". */
  watched: () => string = () => "";
  private chats = new Map<string, ChatState>();
  private listeners = new Set<() => void>();
  private unfollow = new Map<string, () => void>();
  private activity: Record<string, Activity> = {};
  private loading = new Set<string>();
  /** Where each conversation was scrolled to. null = following the newest message. */
  readonly scroll = new Map<string, number | null>();

  constructor(private api: Api) {}

  subscribe = (l: () => void) => { this.listeners.add(l); return () => { this.listeners.delete(l); }; };
  get = (id: string): ChatState => this.chats.get(id) ?? EMPTY;
  getActivity = () => this.activity;

  /** Agents at work right now, in any chat: "files,news". Text, so an unchanged answer is the same value. */
  getWorking = () => {
    const at = new Set<string>();
    for (const { run, messages } of this.chats.values()) {
      if (!run?.running) continue;
      at.add("argus");
      const d = messages?.findLast(isReply)?.delegation;
      if (d && (d.status === "running" || d.status === "waiting")) for (const a of [d.agent, ...(d.also ?? [])]) at.add(a);
    }
    return [...at].join();
  };

  private set(id: string, patch: Partial<ChatState>) {
    this.chats.set(id, { ...this.get(id), ...patch });
    this.updateActivity(id);
    this.listeners.forEach((l) => l());
  }

  private updateActivity(id: string) {
    const { run, messages } = this.get(id);
    const waiting = run?.running && messages?.findLast(isReply)?.approvals?.some((a) => a.state === "pending");
    const now = waiting ? "waiting" : run?.running ? "running" : undefined;
    if (this.activity[id] === now) return; // keep the same object, so the sidebar doesn't redraw on every word
    const { [id]: _, ...rest } = this.activity;
    this.activity = now ? { ...rest, [id]: now } : rest;
  }

  setDraft(id: string, draft: string) { this.set(id, { draft }); }

  isEmpty(id: string) {
    const { messages, run, draft } = this.get(id);
    return messages?.length === 0 && !run && !draft;
  }

  created(id: string) { this.set(id, { messages: [] }); }

  /** Called whenever a chat is opened. Known chats show at once; this only adds what changed elsewhere. */
  async open(id: string): Promise<void> {
    if (this.loading.has(id) || this.get(id).run?.running) return;
    this.loading.add(id);
    if (this.get(id).loadError) this.set(id, { loadError: null });
    try {
      const [history, latest] = await Promise.all([this.api.chat.history(id), this.api.chat.latestRun(id).catch(() => null)]);
      const { messages, run } = this.get(id);
      if (run?.running) return; // you sent something meanwhile: this answer is already old
      if (latest && latest.runId !== run?.runId && this.resume(id, history, latest)) return;
      if (!messages || userCount(history) > userCount(messages)) this.set(id, { messages: history });
    } catch (e) {
      if (!this.get(id).messages) this.set(id, { loadError: errorText(e) });
    } finally {
      this.loading.delete(id);
    }
  }

  /** The page was reloaded: rebuild the newest run from its events, then follow it if it still runs. */
  private resume(id: string, history: Message[], latest: LatestRun): boolean {
    const i = history.findLastIndex((m) => m.role === "user");
    const saved = i >= 0 && history[i].text.trim() === latest.text.trim()
      && (latest.done || Date.parse(history[i].at) >= Date.parse(latest.startedAt) - 5000);
    if (latest.done && !saved) return false; // the chat went on without this run
    const question: Message = saved ? history[i] : { id: uid("u"), role: "user", text: latest.text, at: latest.startedAt };
    let reply: AssistantMessage = { id: uid("a"), role: "assistant", status: "thinking", text: "", at: latest.startedAt };
    let steps: TraceStep[] = [];
    for (const e of latest.events) {
      reply = applyToReply(reply, e);
      steps = applyToSteps(steps, e);
    }
    this.set(id, {
      messages: [...(saved ? history.slice(0, i) : history), question, reply],
      run: { runId: latest.runId, question: latest.text, steps, running: !latest.done, stopping: false },
    });
    if (!latest.done) this.follow(id, latest.runId, latest.events.length);
    return true;
  }

  async send(id: string, text: string): Promise<void> {
    const t = text.trim();
    const { messages, run } = this.get(id);
    if (!t || !messages || run?.running) return;
    const at = new Date().toISOString();
    const lost = messages.findIndex((m) => m.role === "user" && m.unsent);
    const question: Message = { id: uid("u"), role: "user", text: t, at };
    this.set(id, {
      messages: [...(lost < 0 ? messages : messages.slice(0, lost)), question, { id: uid("a"), role: "assistant", status: "thinking", text: "", at }],
      run: { runId: null, question: t, steps: [], running: true, stopping: false },
    });
    this.hooks.sent(id, t);
    try {
      const { runId } = await this.api.chat.send(id, t);
      this.patchRun(id, { runId });
      this.follow(id, runId, 0);
      if (this.get(id).run?.stopping) this.requestStop(id, runId); // Stop was pressed before the run had an id
    } catch (e) {
      // It never reached Argus: keep the reason on screen and hand the text back for another try.
      const s = this.get(id);
      this.set(id, { messages: s.messages!.map((m) => (m.id === question.id ? { ...m, unsent: true } as Message : m)), draft: s.draft || t });
      this.onEvent(id, { type: "run.failed", error: errorText(e) });
    }
  }

  async decide(id: string, approvalId: string, choice: "approved" | "denied"): Promise<string | null> {
    const runId = this.get(id).run?.runId;
    if (!runId) return "This request isn't waiting any more.";
    this.patchApproval(id, approvalId, { sending: true });
    try {
      await this.api.chat.respond(runId, approvalId, choice);
      return null; // approval.resolved follows on the event stream
    } catch (e) {
      const gone = e instanceof ApiError && (e.status === 409 || e.status === 404);
      this.patchApproval(id, approvalId, gone ? { sending: false, state: "expired" } : { sending: false });
      return gone ? "Argus stopped waiting for this answer. Ask again if you still want it." : errorText(e);
    }
  }

  stop(id: string) {
    const run = this.get(id).run;
    if (!run?.running || run.stopping) return;
    this.patchRun(id, { stopping: true });
    if (run.runId) this.requestStop(id, run.runId);
  }

  private requestStop(id: string, runId: string) {
    const giveUp = () => {
      const run = this.get(id).run;
      if (run?.runId === runId && run.running) this.onEvent(id, { type: "run.failed", error: "Stopped here. Argus may still finish this in the background." });
    };
    this.api.chat.stop(runId).then(() => setTimeout(giveUp, STOP_PATIENCE), giveUp);
  }

  private follow(id: string, runId: string, after: number) {
    this.unfollow.get(id)?.();
    this.unfollow.set(id, this.api.chat.follow(runId, after, (e) => { if (this.get(id).run?.runId === runId) this.onEvent(id, e); }));
  }

  private onEvent(id: string, e: RunEvent) {
    const { messages, run } = this.get(id);
    if (!messages || !run?.running) return;
    const over = e.type === "run.completed" || e.type === "run.failed";
    const i = messages.findLastIndex(isReply);
    const reply = applyToReply(messages[i] as AssistantMessage, e);
    this.set(id, {
      messages: reply === messages[i] ? messages : messages.with(i, reply),
      run: { ...run, steps: applyToSteps(run.steps, e), running: !over, stopping: run.stopping && !over },
    });
    if (over) {
      this.unfollow.get(id)?.();
      this.unfollow.delete(id);
      this.hooks.ended(id, reply);
    }
    if (e.type === "approval.request") this.hooks.asked(id, reply.approvals!.at(-1)!);
  }

  private patchRun(id: string, patch: Partial<ChatRun>) {
    const run = this.get(id).run;
    if (run) this.set(id, { run: { ...run, ...patch } });
  }

  private patchApproval(id: string, approvalId: string, patch: Partial<Approval>) {
    const messages = this.get(id).messages;
    if (!messages) return;
    this.set(id, { messages: messages.map((m) => (isReply(m) && m.approvals?.some((a) => a.id === approvalId)
      ? { ...m, approvals: m.approvals.map((a) => (a.id === approvalId && a.state === "pending" ? { ...a, ...patch } : a)) } : m)) });
  }
}

export const useChat = (store: ChatStore, id: string): ChatState =>
  useSyncExternalStore(store.subscribe, useCallback(() => store.get(id), [store, id]));

export const useActivity = (store: ChatStore): Record<string, Activity> => useSyncExternalStore(store.subscribe, store.getActivity);

export const useWorking = (store: ChatStore): AgentId[] => {
  const names = useSyncExternalStore(store.subscribe, store.getWorking);
  return names ? (names.split(",") as AgentId[]) : [];
};
