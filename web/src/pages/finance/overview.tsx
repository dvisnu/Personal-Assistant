import { useEffect, useRef, useState } from "react";
import { Check, Sparkles } from "lucide-react";
import type { FinanceState } from "../../api/types";
import { cn } from "../../lib/format";
import { Button, Field, inputClass, Spinner } from "../../components/ui";
import { Box, dueIn, Fold, Head, LimitLine, LinkButton, Meter, PayButton, PersonRow, Row, UnclearRow, when } from "./parts";
import { CHECK, dayName, monthName, monthOnly, ordinal, useFinance, type Tab } from "./use";

export const Mark = ({ className }: { className?: string }) => <span className={cn("bg-tint grid h-6 w-6 shrink-0 place-items-center rounded-lg text-(--c)", className)} aria-hidden><Sparkles size={14} /></span>;

export function Overview() {
  const { now, show, whole, go, open } = useFinance();
  const o = now.overview, p = o.pots;
  const limits = o.categories.filter((c) => c.limit).map((c) => ({ c, used: c.spent + dueIn(now, c.category), max: c.limit! + (c.extra ?? 0) })).filter((x) => x.used > 0 && x.used !== x.max)
    .map((x) => ({ c: x.c, share: (x.max - x.used) / x.max })).sort((a, b) => a.share - b.share).slice(0, 4);
  const over = limits.filter((x) => x.share < 0).length;
  const saved = o.goals.reduce((t, g) => t + g.saved, 0);
  return (
    <>
      {p.from ? <Hero /> : <Start />}
      {p.from && o.day > 1 && <Fold id="last" title={`Will it last until the ${ordinal(o.days)}?`} note="What's left to spend, day by day. Bills and savings are taken off from the start."
        short={p.leftAtEnd === null ? "It's too early in the month to say." : p.leftAtEnd >= 0 ? `Yes, about ${show(p.leftAtEnd)} is left over if you go on like this.` : `Not if you go on like this: about ${show(-p.leftAtEnd)} is missing.`}><Falling state={now} /></Fold>}
      <NeedsYou />
      <div className="grid items-start gap-4.5 @min-[640px]:grid-cols-2">
        <Fold id="limits" title="Tightest limits" action={<LinkButton onClick={() => go("plan")}>All limits</LinkButton>} note={!limits.length && "No limits yet, or nothing spent on them."} short={over ? `${over} over` : limits.length ? "None is over" : "No limits yet"}>
          {limits.length ? <ul className="pt-1">{limits.map(({ c }) => <Row key={c.category}><LimitLine c={c} state={now} /></Row>)}</ul> : <Button size="sm" className="mt-3" onClick={() => go("plan")}>Make a plan</Button>}
        </Fold>
        <Fold id="savings" title="Savings" action={<LinkButton onClick={() => go("savings")}>All goals</LinkButton>} short={`${show(saved)} in goals`}>
          <p className="mt-1 text-[30px] font-semibold leading-tight tracking-[-0.02em]">{show(saved)}</p>
          <p className="text-[13px] text-muted">{o.goals.length ? `in ${o.goals.length} goal${o.goals.length === 1 ? "" : "s"}` : "No goals yet"}{o.leftover.total > 0 && <>, and <b className="font-medium text-ink">{show(o.leftover.total)}</b> left over from earlier months</>}</p>
          {o.goals.length ? <ul className="pt-1">{o.goals.slice(0, 3).map((g) => (
            <Row key={g.id}><div className="grid w-full gap-1.5">
              <div className="flex justify-between gap-3"><span className="min-w-0 truncate font-medium">{g.name}</span><span className="shrink-0 text-[13px] text-muted">{!g.missing ? "you're there" : g.reached ? monthName(g.reached) : "no date yet"}</span></div>
              <Meter label={g.name} percent={g.percent} tone="goal" /><span className="text-[13px] text-muted">{show(g.saved)} of {show(g.target)}</span>
            </div></Row>))}</ul>
            : <Button size="sm" className="mt-3" onClick={() => go("savings")}>Add a goal</Button>}
        </Fold>
      </div>
    </>
  );

  function Hero() {
    const parts: { key: string; name: string; value: number; fill: string; to: Tab; sub: string }[] = [
      { key: "spent", name: "Spent", value: p.spent, fill: "bg-spent", to: "activity", sub: "See the entries" },
      { key: "bills", name: "Bills to come", value: p.bills, fill: "bg-hatch", to: "plan", sub: "Not paid yet" },
      { key: "savings", name: "Put aside", value: p.savings, fill: "bg-finance", to: "savings", sub: "See your goals" },
      { key: "left", name: "Left to spend", value: p.left, fill: "bg-accent", to: "plan", sub: "By category" },
      { key: "spare", name: "No job yet", value: p.spare, fill: "bg-gold", to: "plan", sub: "Not in your budget" },
    ];
    const shown = parts.filter((x) => x.value !== 0 || ["spent", "left"].includes(x.key));
    const total = shown.reduce((t, x) => t + Math.max(0, x.value), 0) || 1;
    const perDay = o.safe ? whole(o.safe.perDay) : 0;
    return (
      <Box aria-label="This month" className="py-6!">
        <p className="text-[13px] text-muted">{p.left >= 0 ? "Left to spend this month" : "Over for this month"}</p>
        <p className={cn("text-[clamp(38px,8cqw,56px)] font-semibold leading-[1.05] tracking-[-0.035em] [overflow-wrap:anywhere]", p.left < 0 && "text-danger")}>{show(Math.abs(p.left))}</p>
        <p className="mt-1 text-[17px] text-body">{p.left > 0 ? o.safe!.daysLeft > 1 ? `That's ${show(perDay)} a day until the ${ordinal(o.days)}.` : "That's for today, the last day of the month." : p.left === 0 ? "Everything that comes in is used or set aside." : "Bills still to come and what you put aside are already taken off."}</p>
        {now.ai.summary && <div className="mt-3.5 flex max-w-[64ch] gap-2.5"><Mark className="mt-px" /><p>{now.ai.summary}</p></div>}
        <div className="mt-5 flex h-[30px] gap-0.5 overflow-hidden rounded-[7px]">
          {shown.filter((x) => x.value > 0).map((x) => <button key={x.key} onClick={() => go(x.to)} title={`${x.name}: ${show(x.value)}`} aria-label={`${x.name}: ${show(x.value)}`} className={cn("min-w-1.5 transition-[width,filter] duration-300 hover:brightness-110", x.fill)} style={{ width: `${(x.value / total) * 100}%` }} />)}
        </div>
        <div className="mt-2 grid grid-cols-2 gap-1.5 @min-[560px]:grid-cols-[repeat(auto-fit,minmax(118px,1fr))]">
          {shown.map((x) => (
            <button key={x.key} onClick={() => go(x.to)} className="-ml-2 rounded-lg p-2 text-left hover:bg-subtle">
              <span className="flex items-center gap-1.5 text-[13px] text-muted"><i className={cn("h-[11px] w-[11px] shrink-0 rounded-[3px]", x.fill)} aria-hidden />{x.name}</span>
              <b className={cn("block text-[19px] font-semibold tracking-[-0.015em]", x.value < 0 && "text-danger")}>{show(x.value)}</b>
              <span className="text-[13px] text-muted">{x.sub}</span>
            </button>
          ))}
        </div>
        <p className="mt-2 text-[13px] text-muted">
          Together that's {o.income + (o.safe?.incomeToCome ?? 0) === 0 ? `your budget of ${show(p.comesIn)} for the month.` : `the ${show(p.comesIn)} that comes in this month${o.safe && o.safe.incomeToCome > (o.incomeOpen ?? 0) ? `, ${show(o.safe.incomeToCome - (o.incomeOpen ?? 0))} of it still to come` : ""}${o.incomeOpen ? ", going by your plan" : ""}.`}
          {!!p.fromBefore && ` ${show(p.fromBefore)} of it is left-over money from earlier months.`}{!!p.fromGoals && ` ${show(p.fromGoals)} of it comes out of your goals.`}
          {!!o.incomeOpen && p.from !== "budget" && <> <LinkButton onClick={() => open({ kind: "income", month: o.month })}>It came in, or it's another amount</LinkButton></>}
        </p>
      </Box>
    );
  }
}

/** Nothing known yet: two numbers are enough to begin. */
function Start() {
  const { now, act } = useFinance();
  const [income, setIncome] = useState(""), [save, setSave] = useState(""), [busy, setBusy] = useState(false);
  return (
    <Box aria-label="Start" className="py-6!">
      <h2 className="text-[22px] font-semibold tracking-[-0.02em]">How much comes in each month?</h2>
      <p className="mt-1 max-w-[60ch] text-body">With that, this page can say what you can still spend. A rough number is fine, and you can change it on the Plan tab.</p>
      <form className="mt-4 flex flex-wrap items-end gap-3" onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        await act("budgets", { budgets: [{ category: "income", amount: income }, ...(save.trim() ? [{ category: "put aside", amount: save }] : [])] }, "Saved");
        setBusy(false);
      }}>
        <div className="w-48"><Field id="st-in" label={`Comes in per month (${now.currency})`}><input id="st-in" inputMode="decimal" autoComplete="off" className={inputClass} value={income} onChange={(e) => setIncome(e.target.value)} /></Field></div>
        <div className="w-48"><Field id="st-save" label="Put aside (optional)"><input id="st-save" inputMode="decimal" autoComplete="off" className={inputClass} value={save} onChange={(e) => setSave(e.target.value)} /></Field></div>
        <Button type="submit" variant="primary" size="lg" className="h-10" disabled={!income.trim() || busy}>{busy ? <Spinner /> : "Start"}</Button>
      </form>
    </Box>
  );
}

function NeedsYou() {
  const { now, show, act, go } = useFinance();
  const o = now.overview, unclear = now.ai.unclear;
  const { open } = useFinance();
  const due = o.due.filter((d) => d.first && d.days <= 7), there = o.goals.filter((g) => !g.missing), toPut = o.goals.filter((g) => g.toPut > 0), sum = toPut.reduce((t, g) => t + g.toPut, 0);
  const n = o.missed.length + there.length + due.length + unclear.length + (toPut.length ? 1 : 0) + o.people.length;
  if (!n) return now.entries.length ? <Box aria-label="Needs you"><Head title="Nothing needs you">Every entry is sorted, and no bill is due this week.</Head></Box> : null;
  return (
    <Box aria-label="Needs you">
      <Head title="Needs you" />
      <ul className="pt-1">
        {o.missed.map((d) => (
          <Row key={`m${d.bill}`} className="flex-wrap">
            <div className="min-w-[12rem] flex-1"><b className="font-medium">{d.name}: {d.dates.length === 1 ? `nothing written down for ${dayName(d.dates[0])}` : `${d.dates.length} payments aren't written down`}</b>
              <p className="text-[13px] text-muted">{d.dates.length > 1 && `${d.dates.map((x) => monthOnly(x.slice(0, 7))).filter((x, i, all) => all.indexOf(x) === i).join(", ")}. `}{show(d.amount)} each time. It isn't counted until you say.</p></div>
            <span className="flex gap-1.5"><Button size="sm" onClick={() => void act("bill-catch-up", { id: d.bill, paid: true }, `Wrote down ${d.name}`)}>{d.kind === "income" ? "It came in" : d.dates.length > 1 ? "I paid them" : "I paid it"}</Button><Button size="sm" variant="ghost" onClick={() => void act("bill-catch-up", { id: d.bill, paid: false }, `Passed over ${d.name}`)}>I didn't</Button></span>
          </Row>
        ))}
        {due.map((d) => d.maybe?.length ? (
          <Row key={d.bill} className="flex-wrap">
            <div className="min-w-[12rem] flex-1"><b className="font-medium">Was {d.maybe[0].what}, {show(d.maybe[0].amount)}, your {d.name}?</b><p className="text-[13px] text-muted">You paid it on {dayName(d.maybe[0].date)}. {d.name}, {show(d.amount)}, is due {dayName(d.due)}.</p></div>
            <span className="flex gap-1.5"><Button size="sm" onClick={() => void act("bill-match", { id: d.bill, entry: d.maybe![0].id }, `${d.name} is paid`)}><Check size={14} aria-hidden />That's it</Button><Button size="sm" variant="ghost" onClick={() => void act("bill-not", { id: d.bill, entry: d.maybe![0].id })}>No</Button></span>
          </Row>
        ) : (
          <Row key={d.bill} className="flex-wrap">
            <div className="min-w-[12rem] flex-1"><b className="font-medium">{d.name}, {show(d.amount)}</b><p className={cn("text-[13px] text-muted", d.days < 0 && "text-danger")}>{d.kind === "income" ? "Expected" : "Due"} {dayName(d.due)}, {when(d.days)}.{d.kind === "expense" && d.due.slice(0, 7) <= o.month && " It's already taken off what you can spend."}</p></div>
            <PayButton id={d.bill} name={d.name} income={d.kind === "income"} />
          </Row>
        ))}
        {there.map((g) => (
          <Row key={`g${g.id}`} className="flex-wrap">
            <div className="min-w-[12rem] flex-1"><b className="font-medium">You have all of {g.name}</b><p className="text-[13px] text-muted">{show(g.saved)} is saved. Tell me when you've bought it: it's paid from the goal, not from this month.</p></div>
            <Button size="sm" onClick={() => open({ kind: "buy", id: g.id })}>I bought it</Button>
          </Row>
        ))}
        {unclear.slice(0, 3).map((u) => <UnclearRow key={u.id} u={u} />)}
        {unclear.length > 3 && <Row><span className="flex-1 text-muted">{unclear.length - 3} more names to sort</span><Button size="sm" onClick={() => go("activity", { filter: CHECK })}>Sort them</Button></Row>}
        {toPut.length > 0 && (
          <Row className="flex-wrap">
            <div className="min-w-[12rem] flex-1"><b className="font-medium">{show(sum)} for {toPut.length === 1 ? toPut[0].name : `your ${toPut.length} goals`} this month</b><p className="text-[13px] text-muted">It's already taken off what you can spend. Press this once you've moved the money.</p></div>
            <Button size="sm" onClick={() => void act("goals-put", {}, `${show(sum)} put into your goals`)}>I put it aside</Button>
          </Row>
        )}
        {o.people.map((x) => <PersonRow key={x.person} {...x} />)}
      </ul>
    </Box>
  );
}

// ---------------------------------------------------------------- the falling line

const H = 210, L = 4, R = 8, T = 16, B = 26;

/** What is left to spend after each day, and where it goes at this pace. */
function Falling({ state }: { state: FinanceState }) {
  const { show, whole } = useFinance();
  const box = useRef<HTMLDivElement>(null);
  const [W, setW] = useState(0), [at, setAt] = useState<number | null>(null);
  useEffect(() => {
    const ro = new ResizeObserver(([e]) => setW(e.contentRect.width));
    ro.observe(box.current!);
    return () => ro.disconnect();
  }, []);
  const o = state.overview, p = o.pots, month = monthOnly(o.month).slice(0, 3);
  const loose = state.entries.filter((e) => e.kind === "expense" && !e.billId);
  const start = p.left + loose.reduce((t, e) => t + e.amount, 0);
  const left = Array.from({ length: o.day + 1 }, (_, d) => start - loose.filter((e) => Number(e.date.slice(8)) <= d).reduce((t, e) => t + e.amount, 0));
  const end = p.leftAtEnd, top = Math.max(start, 1), low = Math.min(0, p.left, end ?? 0);
  const x = (d: number) => L + (d / o.days) * (W - L - R), y = (v: number) => T + ((top - v) / (top - low)) * (H - T - B);
  const line = left.map((v, d) => `${x(d).toFixed(1)} ${y(v).toFixed(1)}`).join("L"), small = W < 520, mid = small ? 10 : 8;
  const nowX = x(o.day), late = nowX > W * 0.6, endY = end === null ? 0 : y(end);
  const pick = at === null ? [] : loose.filter((e) => Number(e.date.slice(8)) === at);
  if (start <= 0) return <div ref={box} className="pt-2 text-muted">Bills and savings already take all that comes in, so there is nothing to spread over the month.</div>;
  return (
    <div ref={box} className="relative mt-2.5">
      {W > 0 && (
        <svg width={W} height={H} role="img" className="block overflow-visible text-[12.5px]"
          aria-label={`What is left falls from ${show(start)} on the 1st to ${show(p.left)} today${end === null ? "" : `, and to about ${show(end)} on the ${ordinal(o.days)}`}`}
          onPointerMove={(e) => setAt(Math.max(1, Math.min(o.day, Math.round(((e.clientX - e.currentTarget.getBoundingClientRect().left - L) / (W - L - R)) * o.days))))} onPointerLeave={() => setAt(null)}>
          <line x1={L} x2={W - R} y1={y(0)} y2={y(0)} className="stroke-line" />
          <line x1={x(0)} y1={y(start)} x2={x(o.days)} y2={y(0)} className="stroke-control" strokeWidth={1.5} />
          {o.day > mid + 2 && <text x={x(mid)} y={y(start * (1 - mid / o.days)) + 26} textAnchor="end" className="fill-muted">Even pace</text>}
          <path d={`M${line}L${nowX} ${y(0)}L${x(0)} ${y(0)}Z`} className="fill-ink" opacity={0.06} />
          <path d={`M${line}`} fill="none" className="stroke-accent" strokeWidth={2.5} strokeLinejoin="round" />
          {end !== null && <><path d={`M${nowX} ${y(p.left)}L${x(o.days)} ${endY}`} className="stroke-accent" strokeWidth={2} strokeDasharray="3 5" strokeLinecap="round" /><circle cx={x(o.days)} cy={endY} r={4} className="fill-surface stroke-accent" strokeWidth={2} /></>}
          <circle cx={nowX} cy={y(p.left)} r={5} className="fill-accent stroke-surface" strokeWidth={2} />
          <text x={nowX + (late ? (small ? 14 : 6) : 8)} y={y(p.left) - 14} textAnchor={late && small ? "end" : "start"} className="fill-ink stroke-surface font-semibold [paint-order:stroke]" strokeWidth={4}>Today {show(p.left)}</text>
          {end !== null && o.days - o.day > 2 && <text x={W - R} y={y(low) - endY > 44 ? endY + 22 : Math.max(T, endY - 24)} textAnchor="end" className="fill-ink stroke-surface font-semibold [paint-order:stroke]" strokeWidth={4}>{small ? "" : "About "}{show(end)}</text>}
          {[1, 8, 15, 22, o.days].map((d) => <text key={d} x={x(d)} y={H - 5} textAnchor={d === o.days ? "end" : d === 1 ? "start" : "middle"} className="fill-muted">{d}{d === 1 && ` ${month}`}</text>)}
          {at !== null && <><line x1={x(at)} x2={x(at)} y1={T} y2={y(low)} className="stroke-control" /><circle cx={x(at)} cy={y(left[at])} r={5} className="fill-accent" /></>}
        </svg>
      )}
      {at !== null && (
        <div className="pointer-events-none absolute z-10 w-max max-w-[210px] -translate-x-1/2 -translate-y-full rounded-lg bg-accent px-2.5 py-1.5 text-[13px] text-on-accent" style={{ left: Math.max(105, Math.min(W - 105, x(at))), top: Math.max(60, y(left[at]) - 12) }}>
          <b className="font-semibold">{at} {month}: {show(whole(left[at]))} left</b>
          {pick.length ? pick.slice(0, 5).map((e) => <div key={e.id} className="truncate">{e.what} {show(e.amount)}</div>) : <div>Nothing spent</div>}
          {pick.length > 5 && <div>and {pick.length - 5} more</div>}
        </div>
      )}
    </div>
  );
}

