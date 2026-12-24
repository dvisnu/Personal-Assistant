import { createContext, useContext } from "react";
import type { FinanceState } from "../../api/types";

/** What every part of the Finance page needs. */
export interface Finance {
  state: FinanceState;
  /** 1250 -> "₹12.50" */
  show: (minor: number) => string;
  /** 1250 -> "12.50", for a field you can type in. */
  plain: (minor: number) => string;
  /** Without the small change, rounded down: 1299 -> 1200. */
  whole: (minor: number) => number;
  /** Does it, reloads the page's numbers and offers Undo. null = it failed, and a message said why. */
  act: <T = { change?: number }>(action: string, body: Record<string, unknown>, done?: string | ((result: T) => { title: string; body?: string })) => Promise<T | null>;
  open: (dialog: FinanceDialog) => void;
}

export type FinanceDialog =
  | { kind: "entry"; id?: number }
  | { kind: "budget" }
  | { kind: "bill"; id?: number; start?: { name: string; amount: number; category: string } }
  | { kind: "pay"; id: number }
  | { kind: "goal"; id?: number }
  | { kind: "save"; id: number }
  | { kind: "settle"; person: string }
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
  };
}

const day = (d: string) => new Date(`${d}T12:00:00`);
export const monthName = (m: string, style: "long" | "short" = "long") => day(`${m}-01`).toLocaleDateString("en-GB", style === "long" ? { month: "long", year: "numeric" } : { month: "short" });
export const dayName = (d: string) => day(d).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" });
export const shortDay = (d: string) => day(d).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
export const shiftMonth = (m: string, by: number) => {
  const n = Number(m.slice(0, 4)) * 12 + Number(m.slice(5)) - 1 + by;
  return `${Math.floor(n / 12)}-${String((n % 12) + 1).padStart(2, "0")}`;
};
/** Today on this PC, as the server writes it. */
export const today = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
