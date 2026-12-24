import { createContext, useContext } from "react";
import type { BillStart, FinanceState, NoteAct } from "../../api/types";

export const TABS = { overview: "Overview", plan: "Plan", savings: "Savings", activity: "Activity", lookback: "Look back" };
export type Tab = keyof typeof TABS;

/** What every part of the Finance page needs. */
export interface Finance {
  /** The month on screen. */
  state: FinanceState;
  /** This month, also while you look at an earlier one. */
  now: FinanceState;
  /** YYYY-MM-DD, the notebook's day. */
  today: string;
  /** 1250 -> "₹12.50" */
  show: (minor: number) => string;
  /** 1250 -> "12.50", for a field you can type in. */
  plain: (minor: number) => string;
  /** Without the small change, rounded down: 1299 -> 1200. */
  whole: (minor: number) => number;
  /** "12,000.50" -> 1200050. null: not an amount. Only for what the page shows: the server reads the text itself. */
  parse: (text: string) => number | null;
  /** Does it, reloads the page's numbers and offers Undo. null = it failed, and a message said why. */
  act: <T = { change?: number }>(action: string, body: Record<string, unknown>, done?: string | ((result: T) => { title: string; body?: string })) => Promise<T | null>;
  open: (dialog: FinanceDialog) => void;
  go: (tab: Tab, where?: { month?: string; filter?: string; text?: string }) => void;
  /** Presses a button of the assistant. false = it didn't work, or it only opened something. */
  press: (act: NoteAct) => Promise<boolean>;
  /** Asks for a better plan and shows it on the Plan tab. */
  suggest: (wish?: string) => Promise<void>;
}

// kept while you are on another tab or another page
export const FILTER = "finance.category", SEARCH = "finance.search", DRAFT = "finance.draft", IDEA = "finance.idea", THINKING = "finance.thinking", SHEET = "finance.sheet";
/** The filter that shows only entries nobody could sort. No category has this name. */
export const CHECK = "\n";

/** Changes to the plan you haven't saved. income and save: `typed` says if you wrote them, or a suggestion did. */
export interface Draft { income?: string; save?: string; total?: string; limits: Record<string, string>; typed: { income?: boolean; save?: boolean } }
export const NO_DRAFT: Draft = { limits: {}, typed: {} };

export type FinanceDialog =
  | { kind: "entry"; id?: number }
  | { kind: "bill"; id?: number; start?: BillStart }
  | { kind: "pay"; id: number }
  | { kind: "goal"; id?: number }
  | { kind: "save"; id: number }
  | { kind: "buy"; id: number }
  | { kind: "income"; month: string }
  | { kind: "leftover"; way: "use" | "set" }
  | { kind: "settle"; person: string }
  | { kind: "remind"; person: string }
  | { kind: "lend" }
  | { kind: "statement" }
  | { kind: "currency" };

export const FinanceContext = createContext<Finance | null>(null);
export const useFinance = () => useContext(FinanceContext)!;

export function moneyFormat(currency: string, decimals: number) {
  const unit = 10 ** decimals;
  const make = (digits: number) => {
    const locale = currency === "INR" ? "en-IN" : "en-US"; // lakhs for rupees
    return new Intl.NumberFormat(locale, { style: "currency", currency, currencyDisplay: "narrowSymbol", minimumFractionDigits: digits, maximumFractionDigits: digits });
  };
  const whole = make(0), exact = make(decimals);
  return {
    show: (minor: number) => (minor % unit ? exact : whole).format(minor / unit),
    plain: (minor: number) => (minor % unit ? (minor / unit).toFixed(decimals) : String(minor / unit)),
    whole: (minor: number) => Math.floor(minor / unit) * unit,
    parse: (text: string) => {
      const t = text.replace(/[^\d.,]/g, "");
      const n = Number(/^\d+,\d{1,2}$/.test(t) ? t.replace(",", ".") : t.replace(/,/g, ""));
      return t && Number.isFinite(n) ? Math.round(n * unit) : null;
    },
  };
}

const day = (d: string) => new Date(`${d}T12:00:00`);
export const monthName = (m: string, style: "long" | "short" = "long") => day(`${m}-01`).toLocaleDateString("en-GB", style === "long" ? { month: "long", year: "numeric" } : { month: "short" });
export const monthOnly = (m: string) => day(`${m}-01`).toLocaleDateString("en-GB", { month: "long" });
export const weekday = (d: string) => day(d).getDay();
export const ordinal = (n: number) => `${n}${[, "st", "nd", "rd"][n % 100 > 10 && n % 100 < 14 ? 0 : n % 10] ?? "th"}`;
export const dayName = (d: string) => day(d).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" });
export const shortDay = (d: string) => day(d).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
export const shiftMonth = (m: string, by: number) => {
  const n = Number(m.slice(0, 4)) * 12 + Number(m.slice(5)) - 1 + by;
  return `${Math.floor(n / 12)}-${String((n % 12) + 1).padStart(2, "0")}`;
};
