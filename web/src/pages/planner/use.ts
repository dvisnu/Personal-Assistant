import { createContext, useContext } from "react";
import type { PlannerDone, PlannerState, Todo, TodoFields } from "../../api/types";

/** A message, and the action that takes it back if the notebook's own undo doesn't. */
export interface Said { title: string; body?: string; undo?: [action: string, body: Record<string, unknown>] }

/** What every part of the Planner page needs. */
export interface Planner {
  state: PlannerState;
  /** Does it, reloads the page and offers Undo. null = it failed, and a message said why. */
  act: (action: string, body: Record<string, unknown>, done?: string | Said | ((r: PlannerDone) => Said)) => Promise<PlannerDone | null>;
  /** Opens a to-do to change it. A new one without id. */
  edit: (todo: Partial<Todo>) => void;
  reload: () => Promise<void>;
  /** Puts words into the chat beside the page. */
  say: (text: string) => void;
}
export const PlannerContext = createContext<Planner | null>(null);
export const usePlanner = () => useContext(PlannerContext)!;

const at = (d: string) => new Date(`${d}T12:00:00`);
export const addDays = (d: string, n: number) => {
  const x = at(d);
  x.setDate(x.getDate() + n);
  return `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, "0")}-${String(x.getDate()).padStart(2, "0")}`;
};
/** "Today", "Tomorrow", "Mon 28 Dec", "3 Mar 2028" */
export function dayName(d: string, today: string): string {
  if (d === today) return "Today";
  if (d === addDays(today, 1)) return "Tomorrow";
  if (d === addDays(today, -1)) return "Yesterday";
  const far = Math.abs(at(d).getTime() - at(today).getTime()) > 300 * 86_400_000;
  return at(d).toLocaleDateString("en-GB", far ? { day: "numeric", month: "short", year: "numeric" } : { weekday: "short", day: "numeric", month: "short" }).replace(",", "");
}
export const longDay = (d: string) => at(d).toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" }).replace(",", "");

export const LEADS: [number, string][] = [[0, "At that time"], [10, "10 minutes before"], [30, "30 minutes before"], [60, "1 hour before"], [1440, "1 day before"], [10080, "1 week before"]];
export function leadName(minutes: number): string {
  const known = LEADS.find(([m]) => m === minutes);
  if (known) return known[1];
  const [n, unit] = minutes % 1440 === 0 ? [minutes / 1440, "day"] : minutes % 60 === 0 ? [minutes / 60, "hour"] : [minutes, "minute"];
  return `${n} ${unit}${n === 1 ? "" : "s"} before`;
}
/** When the bell rings, in words, or null. */
export function bellName(t: TodoFields, today: string): string | null {
  if (!t.remindAt || new Date(t.remindAt).getTime() < Date.now()) return null; // over: it won't ring any more
  const [d, time] = t.remindAt.split("T");
  return d === t.date ? time : `${dayName(d, today)}, ${time}`;
}
