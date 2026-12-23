import type { Approval, AssistantMessage, Delegation, RunEvent, TraceStep } from "./types";

// What each run event does to the reply on screen and to the trace. Pure functions: the same events
// always give the same result, so a reloaded page can rebuild a run by replaying them.

const isEnd = (e: RunEvent) => e.type === "run.completed" || e.type === "run.failed";

/** Hermes gives up on an unanswered approval without an event. But once the specialist is finished
 *  or Argus writes, nobody can be waiting for one any more. */
const expire = (list?: Approval[]) =>
  list?.some((a) => a.state === "pending") ? list.map((a) => (a.state === "pending" ? { ...a, state: "expired" as const, sending: false } : a)) : list;

const waitingOr = (d: Delegation | undefined, approvals: Approval[]): Delegation | undefined =>
  d && { ...d, status: approvals.some((a) => a.state === "pending") ? "waiting" : "running" };

export function applyToReply(m: AssistantMessage, e: RunEvent): AssistantMessage {
  switch (e.type) {
    case "delegation.start":
      return { ...m, delegation: { agent: e.agent, also: e.also, steps: 0, status: "running" } };
    case "approval.request": {
      const approvals = [...(m.approvals ?? []), { ...e.approval, state: "pending" as const }];
      return { ...m, approvals, delegation: waitingOr(m.delegation, approvals) };
    }
    case "approval.resolved": {
      const approvals = (m.approvals ?? []).map((a) => (a.id === e.approvalId ? { ...a, state: e.choice, sending: false } : a));
      return { ...m, approvals, delegation: waitingOr(m.delegation, approvals) };
    }
    case "delegation.complete":
      return { ...m, approvals: expire(m.approvals), delegation: { agent: e.agent, also: e.also, steps: e.steps, durationMs: e.durationMs, status: e.ok ? "done" : "failed" } };
    case "message.delta":
      return { ...m, status: "streaming", text: m.text + e.text, approvals: expire(m.approvals) };
    case "run.completed":
      return { ...m, status: "done", text: e.text || (e.report ? "" : m.text), citations: e.citations, report: e.report, approvals: expire(m.approvals), delegation: ended(m.delegation, "done") };
    case "run.failed":
      return { ...m, status: "error", error: e.error, approvals: expire(m.approvals), delegation: ended(m.delegation, "failed") };
    default:
      return m;
  }
}

const ended = (d: Delegation | undefined, status: "done" | "failed"): Delegation | undefined =>
  d && (d.status === "running" || d.status === "waiting") ? { ...d, status } : d;

export function applyToSteps(steps: TraceStep[], e: RunEvent): TraceStep[] {
  switch (e.type) {
    case "tool.started":
      return [...steps, e.step];
    case "tool.completed":
      return steps.map((s) => (s.id === e.stepId ? { ...s, status: e.status, durationMs: e.durationMs } : s));
    case "approval.request":
      return [...steps, { id: `ap-${e.approval.id}`, agent: e.approval.agent, tool: "approval", preview: `${e.approval.action} ${e.approval.path}: waiting for you`, status: "waiting" }];
    case "approval.resolved":
      return steps.map((s) => (s.id === `ap-${e.approvalId}` ? { ...s, status: e.choice === "approved" ? "done" : "error", preview: s.preview.replace(/waiting for you$/, e.choice) } : s));
    default: {
      const over = isEnd(e);
      if (!over && e.type !== "delegation.complete" && e.type !== "message.delta") return steps;
      // no spinner may outlive its run, no "waiting for you" its question
      if (!steps.some((s) => s.status === "waiting" || (over && s.status === "running"))) return steps;
      return steps.map((s) =>
        s.status === "waiting" ? { ...s, status: "error", preview: s.preview.replace(/waiting for you$/, "not answered in time") }
        : over && s.status === "running" ? { ...s, status: e.type === "run.completed" ? "done" : "error" } : s);
    }
  }
}
