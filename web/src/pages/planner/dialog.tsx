import { useState, type FormEvent } from "react";
import { Trash2 } from "lucide-react";
import type { Todo } from "../../api/types";
import { Button, Dialog, Field, inputClass, Spinner } from "../../components/ui";
import { addDays, LEADS, leadName, usePlanner } from "./use";

const NEW = "\n"; // no list has this name
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const REPEATS: [string, string][] = [["", "Doesn't repeat"], ["day", "Every day"], ["weekdays", "Monday to Friday"], ["week", "Every week"], ["days", "On certain days"], ["2 weeks", "Every 2 weeks"], ["month", "Every month"], ["3 months", "Every 3 months"], ["6 months", "Every 6 months"], ["year", "Every year"]];

/** Choosing a repeat, also on certain days. `value` is its short name (plugins/planner/dates.py). */
export function useRepeat(old: string) {
  const named = old.startsWith("days ");
  const [rep, setRep] = useState(named ? "days" : old);
  const [days, setDays] = useState<number[]>(named ? old.slice(5).split(",").map(Number) : []);
  const select = (id: string, disabled = false) => <Field id={id} label="Repeat"><select id={id} className={inputClass} value={rep} disabled={disabled} onChange={(e) => setRep(e.target.value)}>{REPEATS.map(([v, name]) => <option key={v} value={v}>{name}</option>)}</select></Field>;
  const picker = rep === "days" && (
    <div role="group" aria-label="On which days" className="flex flex-wrap gap-1.5">
      {DAYS.map((name, n) => <Button key={name} size="sm" variant={days.includes(n) ? "primary" : "outline"} aria-pressed={days.includes(n)} onClick={() => setDays(days.includes(n) ? days.filter((d) => d !== n) : [...days, n].sort())}>{name}</Button>)}
    </div>
  );
  return { value: rep === "days" ? `days ${days.join(",")}` : rep, ready: rep !== "days" || days.length > 0, select, picker, fields: (id: string) => <>{select(id)}{picker}</> };
}

/** Every detail of a to-do. Without an id it is a new one, filled in from what you typed. */
export function TodoDialog({ todo: old, onClose }: { todo: Partial<Todo>; onClose: () => void }) {
  const { state: s, act } = usePlanner();
  const [title, setTitle] = useState(old.title ?? "");
  const [date, setDate] = useState(old.date ?? "");
  const [time, setTime] = useState(old.time ?? "");
  const repeat = useRepeat(old.rep ?? "");
  const [remind, setRemind] = useState(old.id && old.date ? old.remind ?? null : old.date ? old.remind ?? null : 0);
  const [list, setList] = useState(old.list ?? "");
  const [own, setOwn] = useState("");
  const [note, setNote] = useState(old.note ?? "");
  const [busy, setBusy] = useState(false);
  const lists = list && list !== NEW && !s.lists.includes(list) ? [...s.lists, list] : s.lists;
  const leads = remind !== null && !LEADS.some(([m]) => m === remind) ? [...LEADS, [remind, leadName(remind)] as [number, string]].sort((a, b) => a[0] - b[0]) : LEADS;
  const ready = !!title.trim() && repeat.ready && !(list === NEW && !own.trim());

  async function save(e: FormEvent) {
    e.preventDefault();
    if (!ready || busy) return;
    setBusy(true);
    const body = { title, note, date: date || null, time: date ? time : "", rep: date ? repeat.value : "", remind: date ? remind : null, list: list === NEW ? own : list };
    const done = old.id ? await act("change", { id: old.id, ...body }, "Saved") : await act("add", body, (r) => ({ title: "Added", body: r.todos![0].title }));
    if (done) onClose();
    else setBusy(false);
  }
  return (
    <Dialog open onClose={onClose} title={old.id ? "To-do" : "New to-do"} width="max-w-lg">
      <form onSubmit={save} className="flex flex-col gap-4">
        <Field id="t-title" label="What is there to do?"><input id="t-title" className={inputClass} value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} autoComplete="off" /></Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field id="t-date" label="Day" hint={!date && <button type="button" className="underline underline-offset-3 hover:text-ink" onClick={() => setDate(addDays(s.today, 1))}>Tomorrow</button>}><input id="t-date" type="date" className={inputClass} value={date} min="2000-01-01" max="2099-12-31" onChange={(e) => setDate(e.target.value)} /></Field>
          <Field id="t-time" label="Time (optional)"><input id="t-time" type="time" className={inputClass} value={time} disabled={!date} onChange={(e) => setTime(e.target.value)} /></Field>
          {repeat.select("t-rep", !date)}
          <Field id="t-remind" label="Reminder" hint={date && !time && remind !== null ? "Without a time, it counts from 09:00." : undefined}>
            <select id="t-remind" className={inputClass} value={remind === null ? "" : remind} disabled={!date} onChange={(e) => setRemind(e.target.value === "" ? null : Number(e.target.value))}>
              <option value="">No reminder</option>{leads.map(([m, name]) => <option key={m} value={m}>{name}</option>)}
            </select>
          </Field>
        </div>
        {date && repeat.picker}
        <Field id="t-list" label="List">
          <select id="t-list" className={inputClass} value={list} onChange={(e) => setList(e.target.value)}><option value="">None</option>{lists.map((l) => <option key={l}>{l}</option>)}<option value={NEW}>New list…</option></select>
          {list === NEW && <input aria-label="Name of the new list" placeholder="Name of the new list" className={inputClass} value={own} maxLength={30} onChange={(e) => setOwn(e.target.value)} />}
        </Field>
        <Field id="t-note" label="Note"><textarea id="t-note" rows={3} maxLength={5000} className={`${inputClass} field-sizing-content h-auto max-h-60 min-h-20 py-2`} value={note} onChange={(e) => setNote(e.target.value)} /></Field>
        <div className="flex flex-wrap justify-end gap-2">
          {old.id && <Button variant="danger" className="mr-auto" onClick={async () => { if (await act("delete", { ids: [old.id] }, () => ({ title: "Deleted", body: old.title }))) onClose(); }}><Trash2 size={15} aria-hidden />Delete</Button>}
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={!ready || busy}>{busy && <Spinner className="h-3.5 w-3.5" />}{old.id ? "Save" : "Add"}</Button>
        </div>
      </form>
    </Dialog>
  );
}
