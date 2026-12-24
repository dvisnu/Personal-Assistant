import { useState } from "react";
import { Minus, Plus, Sparkles } from "lucide-react";
import type { PlanSuggestion } from "../../api/types";
import { cn } from "../../lib/format";
import { useKept } from "../../lib/query";
import { Button, inputClass, Spinner } from "../../components/ui";
import { Bills, Box, dueIn, Fold, LinkButton, Meter } from "./parts";
import { Mark } from "./overview";
import { DRAFT, IDEA, monthName, NO_DRAFT, THINKING, useFinance, type Draft } from "./use";

export function Plan() {
  const { now, show, plain, parse, whole, act, go, suggest } = useFinance();
  const o = now.overview;
  const [draft, setDraft] = useKept<Draft>(DRAFT, NO_DRAFT);
  const [idea, setIdea] = useKept<PlanSuggestion | null>(IDEA, null);
  const [thinking] = useKept(THINKING, false);
  const [wish, setWish] = useKept("finance.wish", "");
  const [saving, setSaving] = useState(false);

  const value = (text: string | undefined, saved: number) => (text === undefined ? saved : text.trim() ? (parse(text) ?? saved) : 0);
  const saved = Object.fromEntries(o.categories.filter((c) => c.limit !== null).map((c) => [c.category, c.limit!]));
  const income = value(draft.income, o.plan.income || o.income + (o.safe?.incomeToCome ?? 0));
  const goals = o.goals.reduce((t, g) => t + (g.perMonth ?? 0), 0);
  const aside = Math.max(value(draft.save, o.plan.save), goals);
  const limit = (c: string) => value(draft.limits[c], saved[c] ?? 0);
  const suggested = Object.fromEntries((idea?.lines ?? []).map((l) => [l.category, l]));
  const listed = now.categories.expense.filter((c) => c in saved || c in draft.limits || (suggested[c]?.limit ?? 0) > 0 || o.categories.some((x) => x.category === c && (x.spent > 0 || (x.usual ?? 0) > 0)));
  const limits = now.categories.expense.reduce((t, c) => t + limit(c), 0);
  const total = value(draft.total, o.budget?.limit ?? 0);
  // Rent without a limit is still money that is gone: spent, and bills to come, in what has no limit.
  // What a goal paid for didn't come out of this month.
  const open = Math.max(0, now.categories.expense.filter((c) => !limit(c)).reduce((t, c) => t + (o.categories.find((x) => x.category === c)?.spent ?? 0) + dueIn(now, c), 0) - (o.pots.fromGoals ?? 0));
  const free = income - aside - limits - open;
  const changed = draft.income !== undefined || draft.save !== undefined || draft.total !== undefined || Object.keys(draft.limits).some((c) => limit(c) !== (saved[c] ?? 0));
  const setLimit = (c: string, text: string) => setDraft((d) => ({ ...d, limits: { ...d.limits, [c]: text } }));

  async function save() {
    const budgets = [
      ...(draft.income !== undefined ? [{ category: "income", amount: draft.income.trim() || 0 }] : []), ...(draft.save !== undefined ? [{ category: "put aside", amount: draft.save.trim() || 0 }] : []),
      ...(draft.total !== undefined ? [{ category: "total", amount: draft.total.trim() || 0 }] : []),
      ...Object.entries(draft.limits).filter(([c]) => limit(c) !== (saved[c] ?? 0) || parse(draft.limits[c]) === null).map(([category, text]) => ({ category, amount: text.trim() || 0 })),
    ];
    setSaving(true);
    if (await act("budgets", { budgets }, "Plan saved. It counts from this month on")) setDraft(NO_DRAFT);
    setSaving(false);
  }
  function takeAll() {
    if (!idea) return;
    setDraft((d) => ({
      ...d, ...(o.plan.income || draft.income !== undefined ? {} : { income: plain(idea.income) }), save: plain(idea.save),
      limits: { ...d.limits, ...Object.fromEntries(idea.lines.map((l) => [l.category, plain(l.limit)])) }, ...(o.budget ? { total: plain(idea.limit) } : {}),
    }));
    setIdea(null);
  }
  const changes = (idea?.lines ?? []).filter((l) => l.limit !== limit(l.category)).length + (idea && idea.save !== aside ? 1 : 0);

  const line = (c: string) => {
    const x = o.categories.find((y) => y.category === c), spent = x?.spent ?? 0, due = dueIn(now, c), max = limit(c), extra = x?.extra ?? 0, left = max + extra - spent - due, s = suggested[c];
    const step = Math.max(1, 10 ** (Math.floor(Math.log10(Math.max(10, max / 10 ** now.decimals))) - 1)) * 10 ** now.decimals;
    const usual = x?.usual ?? s?.usual ?? null;
    return (
      <div key={c} className="grid grid-cols-[minmax(0,1fr)_152px] items-center gap-x-4 gap-y-2 border-t border-line py-3 first:border-0">
        <div className="grid gap-1.5">
          <div className="flex justify-between gap-3"><label htmlFor={`l-${c}`} className="min-w-0 truncate font-medium">{c}</label><span className={cn("shrink-0 text-[13px] text-muted", max > 0 && left < 0 && "text-danger")}>{max ? `${show(Math.abs(left))} ${left < 0 ? "over" : "left"}` : "No limit"}</span></div>
          {max > 0 && <Meter label={`${c} limit`} percent={((spent + due) * 100) / (max + extra)} tone={left < 0 ? "over" : left > 0 && (spent + due) * 10 >= (max + extra) * 8 ? "warn" : "plain"} />}
          <span className="text-[13px] text-muted">{show(spent)} spent{due > 0 && `, ${show(due)} of bills to come`}.{max > 0 && extra > 0 && ` ${show(extra)} extra this month for ${x!.extraFor!.join(" and ")}.`}{usual !== null && ` Usually ${show(whole(usual))}`}</span>
        </div>
        <div className="flex h-10 overflow-hidden rounded-[10px] border border-control bg-surface focus-within:border-accent">
          <button type="button" aria-label={`${c}: ${show(step)} less`} disabled={!max} onClick={() => setLimit(c, plain(Math.max(0, max - step)))} className="grid w-9 place-items-center bg-subtle hover:bg-line disabled:opacity-40"><Minus size={14} /></button>
          <input id={`l-${c}`} inputMode="decimal" autoComplete="off" placeholder="None" value={draft.limits[c] ?? (saved[c] ? plain(saved[c]) : "")} onChange={(e) => setLimit(c, e.target.value)} className="min-w-0 flex-1 bg-transparent text-center text-[15px] font-semibold placeholder:font-normal placeholder:text-muted focus:outline-none" />
          <button type="button" aria-label={`${c}: ${show(step)} more`} onClick={() => setLimit(c, plain(max + step))} className="grid w-9 place-items-center bg-subtle hover:bg-line"><Plus size={14} /></button>
        </div>
        {s && s.limit !== max && <Why><b className="font-semibold">{max ? `${show(max)} to ${show(s.limit)}.` : `${show(s.limit)}.`}</b> {s.why}<Button size="sm" className="ml-auto" onClick={() => setLimit(c, plain(s.limit))}>Use it</Button></Why>}
      </div>
    );
  };
  const rest = now.categories.expense.filter((c) => !listed.includes(c));
  const field = (id: "income" | "save", label: string, value_: string, hint: string, placeholder: string) => (
    <div className="grid grid-cols-[minmax(0,1fr)_152px] items-center gap-4 border-t border-line py-3 first:border-0">
      <div><label htmlFor={`p-${id}`} className="font-medium">{label}</label><p className="text-[13px] text-muted">{hint}</p></div>
      <input id={`p-${id}`} inputMode="decimal" autoComplete="off" placeholder={placeholder} value={value_} onChange={(e) => setDraft((d) => ({ ...d, [id]: e.target.value, typed: { ...d.typed, [id]: !!e.target.value.trim() } }))} className={cn(inputClass, "text-center text-[15px]! font-semibold")} />
    </div>
  );
  return (
    <>
      <div className="sticky top-0 z-10 -my-2 bg-ground py-2">
        <Box aria-label="The plan adds up" className="flex flex-wrap items-center justify-between gap-3 py-3!">
          <div className="min-w-0">
            <p className={cn("text-[17px] font-semibold", free < 0 && "text-danger")}>{!income ? "What comes in each month?" : free === 0 ? "All your money has a job" : free > 0 ? `${show(free)} has no job yet` : `${show(-free)} more than comes in`}</p>
            <p className="text-[13px] text-muted">{income ? `${show(income)} in = ${show(aside)} put aside + ${show(limits)} in limits${open ? ` + ${show(open)} used without a limit` : ""}${free > 0 ? ` + ${show(free)} without a job` : free < 0 ? `, but that's ${show(-free)} too much` : ""}` : "Fill it in below, or ask for a suggestion."}</p>
          </div>
          <div className="flex gap-2">
            {changed ? <><Button variant="ghost" onClick={() => setDraft(NO_DRAFT)}>Discard</Button><Button variant="primary" disabled={saving} onClick={() => void save()}>{saving && <Spinner className="h-3.5 w-3.5" />}Save plan</Button></>
              : !idea && <Button variant="primary" disabled={thinking} onClick={() => void suggest(wish)}>{thinking ? <Spinner className="h-3.5 w-3.5" /> : <Sparkles size={15} aria-hidden />}{thinking ? "Thinking about it" : "Suggest a better plan"}</Button>}
          </div>
        </Box>
      </div>

      {(idea || thinking || changed) && <Box aria-label="Suggestion" className="bg-tint border-transparent!">
        {thinking ? <p className="flex items-center gap-2.5" role="status"><Spinner />Looking at your last months. You can keep using the page.</p>
          : idea ? <div className="flex flex-wrap items-start gap-3">
              <div className="min-w-[14rem] flex-1">
                <p className="flex items-center gap-2 font-semibold"><Mark />{changes ? `${changes} change${changes === 1 ? "" : "s"} suggested` : "Nothing left to change"}</p>
                <p className="mt-1">Based on {idea.basedOn}. {show(idea.income)} comes in: {show(idea.save)} put aside, {show(idea.limit)} to spend{idea.left ? idea.left > 0 ? `, ${show(idea.left)} left over` : `, ${show(-idea.left)} more than comes in` : ""}.</p>
                {idea.notes.map((n) => <p key={n} className="mt-1">{n}</p>)}
              </div>
              <div className="flex gap-2"><Button variant="ghost" onClick={() => setIdea(null)}>Dismiss</Button>{changes > 0 && <Button variant="primary" onClick={takeAll}>Use all</Button>}</div>
            </div>
          : <p>You have changes that aren't saved yet. Nothing counts until you press <b className="font-semibold">Save plan</b>. <LinkButton onClick={() => void suggest(wish)}>Suggest the rest</LinkButton></p>}
      </Box>}

      <Fold id="first" title="First things first" short={income ? `${show(income)} comes in, ${show(aside)} put aside` : "Not filled in yet"}>
        <div className="pt-1">
          {field("income", "Comes in per month", draft.income ?? (o.plan.income ? plain(o.plan.income) : ""), o.plan.income || draft.income !== undefined ? "What normally comes in, like your salary." : income ? "Taken from your entries and bills. Write a number to fix it." : "Your salary, pocket money, anything regular.", income ? plain(income) : "Amount")}
          {field("save", "Put aside per month", draft.save ?? (o.plan.save ? plain(o.plan.save) : ""), goals ? `Your goals take ${show(goals)} of it.` : "Taken off before you spend anything.", goals ? plain(goals) : "Amount")}
          {idea && idea.save !== aside && <Why><b className="font-semibold">{show(aside)} to {show(idea.save)}.</b> Put aside first, before spending.<Button size="sm" className="ml-auto" onClick={() => setDraft((d) => ({ ...d, save: plain(idea.save) }))}>Use it</Button></Why>}
        </div>
        {o.goals.length > 0 ? <ul className="mt-1 border-t border-line pt-2 text-[13px]">{o.goals.map((g) => <li key={g.id} className="flex justify-between gap-3 py-1"><span className="min-w-0 truncate">{g.name}</span><span className="shrink-0 text-muted">{g.perMonth ? <><b className="font-semibold text-ink">{show(g.perMonth)}</b> a month</> : "no amount yet"}{g.reached && `, ${monthName(g.reached)}`}</span></li>)}</ul> : null}
        <LinkButton className="mt-2" onClick={() => go("savings")}>{o.goals.length ? "Change your goals" : "Give it a goal"}</LinkButton>
        <div className="mt-3 border-t border-line pt-3"><label htmlFor="wish" className="text-[13px] font-medium">Something a suggestion should keep in mind? (optional)</label>
          <input id="wish" value={wish} onChange={(e) => setWish(e.target.value)} maxLength={300} autoComplete="off" placeholder="I want to go out less and travel in May" className={cn(inputClass, "mt-1.5")} /></div>
      </Fold>

      {([["Needs", true], ["Wants", false]] as const).map(([title, need]) => {
        const mine = listed.filter((c) => now.needs.includes(c) === need);
        const left = (c: string) => { const x = o.categories.find((y) => y.category === c); return limit(c) + (x?.extra ?? 0) - (x?.spent ?? 0) - dueIn(now, c); };
        const over = mine.filter((c) => limit(c) > 0 && left(c) < 0), sum = mine.reduce((t, c) => t + limit(c), 0);
        return mine.length > 0 && <Fold key={title} id={title.toLowerCase()} title={title} note={need ? "Hard to change from one month to the next." : "Where you have a choice."} short={`${show(sum)} in limits${over.length ? `. Over: ${over.join(", ")}` : ""}`}><div className="pt-1">{mine.map(line)}</div></Fold>;
      })}
      <Fold id="more" title="Other limits" closed={!total} short={total ? `${show(total)} for the whole month` : "Another category, or the whole month"} note="Another category, or the whole month">
        {rest.length > 0 && <div className="mt-3 flex flex-wrap items-center justify-between gap-3"><label htmlFor="more" className="font-medium">Add a limit for something else</label>
          <select id="more" value="" onChange={(e) => setLimit(e.target.value, "")} className={cn(inputClass, "w-44!")}><option value="" disabled>Choose</option>{rest.map((c) => <option key={c}>{c}</option>)}</select></div>}
        <div className={cn("grid grid-cols-[minmax(0,1fr)_152px] items-center gap-4", rest.length > 0 && "mt-3 border-t border-line pt-3")}>
          <div><label htmlFor="p-total" className="font-medium">Most to spend in the whole month</label><p className="text-[13px] text-muted">Optional. It covers everything, also what has no limit of its own.</p></div>
          <input id="p-total" inputMode="decimal" autoComplete="off" placeholder="No limit" value={draft.total ?? (o.budget ? plain(o.budget.limit) : "")} onChange={(e) => setDraft((d) => ({ ...d, total: e.target.value }))} className={cn(inputClass, "text-center text-[15px]! font-semibold")} />
        </div>
        {total > 0 && limits > total && <p className="mt-2 text-[13px] text-danger">Your limits add up to {show(limits)}, which is more. <LinkButton className="text-danger!" onClick={() => setDraft((d) => ({ ...d, total: plain(limits) }))}>Make it {show(limits)}</LinkButton></p>}
      </Fold>
      <Bills />
    </>
  );
}

const Why = ({ children }: { children: React.ReactNode }) => <div className="bg-tint col-span-full flex flex-wrap items-center gap-x-1.5 gap-y-1 rounded-[10px] py-1.5 pl-2.5 pr-1.5 text-[13px]"><Mark className="mr-1" />{children}</div>;
