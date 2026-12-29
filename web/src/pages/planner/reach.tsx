import { useState, type FormEvent, type ReactNode } from "react";
import { ExternalLink, KeyRound, Mail, Monitor, Power, type LucideIcon } from "lucide-react";
import type { Reach } from "../../api/types";
import { useApi, useToast } from "../../lib/context";
import { cn, errorText } from "../../lib/format";
import { Button, Dialog, Field, inputClass, Notice, Spinner } from "../../components/ui";
import { usePlanner } from "./use";

function Switch({ label, on, busy, onChange }: { label: string; on: boolean; busy: boolean; onChange: (on: boolean) => void }) {
  return (
    <button type="button" role="switch" aria-checked={on} aria-label={label} disabled={busy} onClick={() => onChange(!on)} className={cn("h-6 w-[42px] shrink-0 rounded-full p-[3px] transition-colors disabled:opacity-60", on ? "bg-ok" : "bg-control")}>
      <span className={cn("block h-[18px] w-[18px] rounded-full bg-surface transition-transform", on && "translate-x-[18px]")} />
    </button>
  );
}

function Way({ icon: Icon, title, children, on, busy, onChange }: { icon: LucideIcon; title: string; children: ReactNode; on: boolean; busy: boolean; onChange: (on: boolean) => void }) {
  return (
    <li className="flex items-start gap-3 border-t border-line py-3.5 first:border-0">
      <Icon size={19} className="mt-0.5 shrink-0 text-muted" aria-hidden />
      <div className="min-w-0 flex-1"><b className="font-semibold">{title}</b><div className="flex flex-col items-start gap-2 text-[13px] text-muted">{children}</div></div>
      <Switch label={title} on={on} busy={busy} onChange={onChange} />
    </li>
  );
}

/** How reminders get to you: a notification, an email, and Argus running at all. */
export function ReachDialog({ onClose }: { onClose: () => void }) {
  const { state: { reach: r }, reload } = usePlanner();
  const { api } = useApi();
  const toast = useToast();
  const [busy, setBusy] = useState<string | null>(null);
  const [form, setForm] = useState(false);
  const [refused, setRefused] = useState<string | null>(null); // why the key wasn't saved: stays until the next try

  async function act(name: string, body: Record<string, unknown>, done?: (r: Reach & { sent?: string[] }) => { title: string; body?: string; tone?: "error" }) {
    setBusy(name);
    setRefused(null);
    try {
      const next = await api.planner.act<Reach & { sent?: string[] }>(name, body);
      await reload();
      if (done) toast(done(next));
      return true;
    } catch (e) {
      if (name === "mail-connect") setRefused(errorText(e));
      else toast({ title: "That didn't work", body: errorText(e), tone: "error" });
      return false;
    } finally {
      setBusy(null);
    }
  }
  const test = () => act("test", {}, (n) => n.sent!.length
    ? { title: "Sent a test", body: n.sent!.map((s) => (s === "pc" ? "A notification on this PC" : "An email")).join(" and ") }
    : { title: "Nothing was sent", body: Object.values(n.problems)[0] ?? "Switch on at least one way.", tone: "error" });

  return (
    <Dialog open onClose={onClose} title="How I'm reminded" description="For every to-do with a reminder. No AI is involved, so this costs nothing." width="max-w-lg">
      <ul className="-my-2">
        <Way icon={Monitor} title="Notification on this PC" on={r.pc} busy={!!busy} onChange={(pc) => void act("ways", { pc })}>
          <span>With Snooze. If the PC was off, it comes once when the PC is back.</span>
          {r.pc && r.problems.pc && <Notice role="alert" className="w-full text-ink">{r.problems.pc}</Notice>}
        </Way>
        <Way icon={Mail} title="Email" on={r.email} busy={!!busy} onChange={(email) => void act("ways", { email })}>
          {r.resend ? <span>From Argus, through Resend, to <b className="font-medium text-ink [overflow-wrap:anywhere]">{r.to}</b>. {r.ahead === false ? "Sent at their time, so this PC must be on: Resend couldn't cancel a waiting email in the first check." : r.waiting > 0 ? `${r.waiting} waiting there, so they arrive with the PC off too.` : "Handed over a week ahead, so they arrive with the PC off too."}</span>
            : <span>Without a Resend key, your own Gmail sends it to yourself, only while this PC is on, and only if Gmail is connected.</span>}
          {r.email && r.problems.email && <Notice role="alert" className="w-full text-ink">{r.problems.email}</Notice>}
          {form ? <KeyForm first={!r.resend} to={r.to} busy={busy === "mail-connect"} problem={refused} onCancel={() => { setForm(false); setRefused(null); }} onSave={async (key, to) => { if (await act("mail-connect", { key, to }, () => ({ title: "Connected", body: `A first email is on its way to ${to}` }))) setForm(false); }} />
            : <span className="flex flex-wrap gap-2">
                <Button size="sm" disabled={!!busy} onClick={() => setForm(true)}><KeyRound size={14} aria-hidden />{r.resend ? "Change key or address" : "Add a Resend key"}</Button>
                {r.resend && <Button size="sm" variant="danger" disabled={!!busy} onClick={() => void act("mail-disconnect", {}, () => ({ title: "Key removed", body: "Emails that were waiting at Resend are cancelled." }))}>{busy === "mail-disconnect" && <Spinner className="h-3.5 w-3.5" />}Remove key</Button>}
              </span>}
        </Way>
        <Way icon={Power} title="Start Argus with Windows" on={r.autostart} busy={!!busy} onChange={(autostart) => void act("ways", { autostart })}>
          <span>In the background, without a window, when you sign in. Without it, notifications only come while the Argus window is open.</span>
        </Way>
      </ul>
      <div className="flex flex-wrap justify-end gap-2"><Button disabled={!!busy || !(r.pc || r.email)} onClick={() => void test()}>{busy === "test" && <Spinner className="h-3.5 w-3.5" />}Send me a test</Button><Button variant="primary" onClick={onClose}>Done</Button></div>
    </Dialog>
  );
}

function KeyForm({ first, to: old, busy, problem, onSave, onCancel }: { first: boolean; to: string; busy: boolean; problem: string | null; onSave: (key: string, to: string) => void; onCancel: () => void }) {
  const [key, setKey] = useState(""); // only here: a key has no business outliving this form
  const [to, setTo] = useState(old);
  const ready = (!first || !!key.trim()) && to.includes("@");
  return (
    <form className="flex w-full flex-col gap-3 rounded-lg border border-line bg-subtle p-3.5 text-ink" onSubmit={(e: FormEvent) => { e.preventDefault(); if (ready && !busy) onSave(key, to); }}>
      {first && (
        <ol className="flex list-decimal flex-col gap-1 pl-5">
          <li>Make a free account at Resend, with the address where you want your reminders.</li>
          <li>There, create an API key with <b>Full access</b>, so Argus can also cancel a reminder.</li>
          <li>Paste it here. Argus sends you a first email to check it.</li>
        </ol>
      )}
      {first && <a href="https://resend.com/api-keys" target="_blank" rel="noreferrer" className="inline-flex w-fit items-center gap-1 font-medium underline underline-offset-3">Open Resend<ExternalLink size={12} aria-hidden /></a>}
      <Field id="r-key" label="Resend API key" hint={first ? "Kept only on this PC." : "Leave it empty to keep the key you have."}><input id="r-key" type="password" autoComplete="off" spellCheck={false} className={inputClass} value={key} disabled={busy} onChange={(e) => setKey(e.target.value)} /></Field>
      <Field id="r-to" label="Address of your Resend account" hint="Your reminders go to this address. You don't need a web domain."><input id="r-to" type="email" autoComplete="email" className={inputClass} value={to} disabled={busy} onChange={(e) => setTo(e.target.value)} /></Field>
      {problem && <Notice role="alert"><b className="font-semibold">Not saved.</b> {problem}</Notice>}
      <div className="flex gap-2"><Button type="submit" variant="primary" disabled={!ready || busy}>{busy && <Spinner className="h-3.5 w-3.5" />}{busy ? "Checking…" : "Check and save"}</Button><Button disabled={busy} onClick={onCancel}>Cancel</Button></div>
    </form>
  );
}
