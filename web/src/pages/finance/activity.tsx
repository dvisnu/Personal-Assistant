import { useEffect, useMemo, useState } from "react";
import { Plus, Search } from "lucide-react";
import type { MoneyEntry } from "../../api/types";
import { useApi } from "../../lib/context";
import { cn } from "../../lib/format";
import { useKept, useQuery } from "../../lib/query";
import { Button, inputClass, Spinner } from "../../components/ui";
import { Box, Chip, EntryRow, LinkButton, MonthSwitch, People, UnclearRow } from "./parts";
import { CHECK, dayName, FILTER, SEARCH, useFinance } from "./use";

export function ActivityTab() {
  const { api } = useApi();
  const { state, now, open, show } = useFinance();
  const [filter, setFilter] = useKept(FILTER, "");
  const [text, setText] = useKept(SEARCH, "");
  const [asked, setAsked] = useState(text.trim());
  useEffect(() => { const t = setTimeout(() => setAsked(text.trim()), 250); return () => clearTimeout(t); }, [text]);
  const searching = asked.length > 1, unclear = now.ai.unclear, checking = filter === CHECK && !searching;
  // The month's entries are part of the key: after a change here the search runs again.
  const found = useQuery(`finance.find:${asked}`, () => api.finance.find(asked), { on: searching, version: state.entries, keep: true });
  const all = searching ? found.data?.entries : state.entries;
  const shown = useMemo(() => (all ?? []).filter((e) => !filter || filter === CHECK || e.category === filter), [all, filter]);
  const [limit, setLimit] = useState(60);
  const byDay = useMemo(() => {
    const out: [string, MoneyEntry[]][] = [];
    for (const e of shown.slice(0, limit)) (out.at(-1)?.[0] === e.date ? out.at(-1)![1] : (out.push([e.date, []]), out.at(-1)![1])).push(e);
    return out;
  }, [shown, limit]);
  const names = state.overview.categories.filter((c) => c.spent > 0).map((c) => c.category);
  if (filter && filter !== CHECK && !names.includes(filter)) names.unshift(filter);
  const spent = shown.reduce((t, e) => t + (e.kind === "expense" ? e.amount : 0), 0);
  return (
    <>
      <Box aria-label="Entries">
        <div className="flex flex-wrap items-center justify-between gap-2"><MonthSwitch /><Button onClick={() => open({ kind: "entry" })}><Plus size={15} aria-hidden />Add by hand</Button></div>
        <div className="relative mt-3">
          <Search size={15} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted" aria-hidden />
          <input type="search" aria-label="Search the entries of every month" placeholder="Search every month" value={text} onChange={(e) => setText(e.target.value)} className={cn(inputClass, "pl-9")} />
        </div>
        <div className="mt-3 flex flex-wrap gap-1.5" role="group" aria-label="Show">
          <Chip aria-pressed={!filter} onClick={() => setFilter("")}>All</Chip>
          {unclear.length > 0 && <Chip aria-pressed={filter === CHECK} onClick={() => { setFilter(CHECK); setText(""); }}>To check ({unclear.length})</Chip>}
          {names.map((c) => <Chip key={c} aria-pressed={filter === c} onClick={() => setFilter(filter === c ? "" : c)}>{c}</Chip>)}
        </div>
        {checking ? (unclear.length ? <ul className="mt-2">{unclear.map((u) => <UnclearRow key={u.id} u={u} />)}</ul> : <p className="py-4 text-muted">All sorted. <LinkButton onClick={() => setFilter("")}>Show every entry</LinkButton></p>)
          : searching && !found.data ? <p className="py-4 text-muted">{found.error ?? <Spinner />}</p>
          : !shown.length ? <p className="py-4 text-muted">{searching ? `Nothing found for "${asked}"${filter ? ` in ${filter}` : ""}.` : filter ? `Nothing in ${filter} this month.` : "Nothing written down this month. Tell the assistant what you spent, or import a bank statement."}</p>
          : (
            <>
              <p className="mt-3 text-[13px] text-muted">{searching && found.data!.count > found.data!.entries.length ? `The newest ${found.data!.entries.length} of ${found.data!.count}` : `${shown.length} entr${shown.length === 1 ? "y" : "ies"}`}, {show(spent)} spent{searching && ", in every month"}</p>
              {byDay.map(([date, rows]) => (
                <section key={date}>
                  <h3 className="border-b border-line pb-1 pt-3 text-[13px] font-medium text-muted">{dayName(date)}{searching && ` ${date.slice(0, 4)}`}</h3>
                  <ul>{rows.map((e) => <EntryRow key={e.id} e={e} editable={!searching || state.entries.some((x) => x.id === e.id)} />)}</ul>
                </section>
              ))}
              {shown.length > limit && <Button className="mt-3" size="sm" onClick={() => setLimit(limit + 200)}>Show {Math.min(200, shown.length - limit)} more</Button>}
            </>
          )}
      </Box>
      <People />
    </>
  );
}
