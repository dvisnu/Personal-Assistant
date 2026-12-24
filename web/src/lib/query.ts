import { useCallback, useEffect, useRef, useSyncExternalStore } from "react";
import { errorText } from "./format";

// Server data that outlives the screen showing it. Coming back to a page shows what it had at once
// and refreshes behind it, instead of starting from grey boxes every time.

interface Entry {
  data?: unknown;
  error?: string;
  version?: unknown; // what `data` was loaded for
  loading?: number; // id of the newest request; an older answer arriving late is dropped
  loadingVersion?: unknown;
}

const entries = new Map<string, Entry>();
const listeners = new Set<() => void>();
let requests = 0;

function put(key: string, patch: Entry) {
  entries.set(key, { ...entries.get(key), ...patch });
  listeners.forEach((l) => l());
}
const subscribe = (l: () => void) => { listeners.add(l); return () => { listeners.delete(l); }; };

async function load(key: string, fn: () => Promise<unknown>, version: unknown): Promise<void> {
  const id = ++requests;
  put(key, { loading: id, loadingVersion: version });
  const current = () => entries.get(key)?.loading === id;
  try {
    const data = await fn();
    if (current()) put(key, { data, error: undefined, version, loading: undefined });
  } catch (e) {
    if (current()) put(key, { error: errorText(e), loading: undefined });
  }
}

/** Put a value in directly (an action's answer). Requests still on their way are ignored. */
export const setQuery = (key: string, data: unknown) => put(key, { data, error: undefined, loading: undefined });

export interface Query<T> {
  data: T | undefined;
  error: string | undefined;
  loading: boolean;
  /** `data` is the previous key's, shown while this one loads (option `keep`). */
  stale: boolean;
  reload: () => Promise<void>;
}

/** version: load again when it changes. once: data already loaded for this version is good enough.
 *  on: false = wait, the key isn't final yet. */
export function useQuery<T>(key: string, fn: () => Promise<T>, { version = 0 as unknown, once = false, keep = false, on = true } = {}): Query<T> {
  const entry = useSyncExternalStore(subscribe, () => entries.get(key));
  const latest = useRef(fn);
  latest.current = fn;
  const reload = useCallback(() => load(key, () => latest.current(), version), [key, version]);

  useEffect(() => {
    if (!on) return;
    const e = entries.get(key);
    if (e?.loading && e.loadingVersion === version) return;
    if (once && e?.data !== undefined && e.version === version) return;
    void reload();
  }, [key, version, once, on, reload]);

  const previous = useRef<T | undefined>(undefined);
  const own = entry?.data as T | undefined;
  if (own !== undefined) previous.current = own;
  const data = own ?? (keep && !entry?.error ? previous.current : undefined);
  return { data, error: entry?.error, loading: !!entry?.loading, stale: own === undefined && data !== undefined, reload };
}

/** What is kept under a key right now, for code outside a component. */
export const peek = <T,>(key: string) => entries.get(key)?.data as T | undefined;

type Update<T> = T | ((old: T) => T);

/** useState that survives leaving the screen. */
export function useKept<T>(key: string, initial: T): [T, (v: Update<T>) => void] {
  const entry = useSyncExternalStore(subscribe, () => entries.get(key));
  const first = useRef(initial);
  const set = useCallback((v: Update<T>) => {
    const old = entries.has(key) ? (entries.get(key)!.data as T) : first.current;
    setQuery(key, typeof v === "function" ? (v as (old: T) => T)(old) : v);
  }, [key]);
  return [entry ? (entry.data as T) : initial, set];
}

/** useKept that also survives a reload: for how you like the app, never for your data. */
export function useStored<T>(key: string, initial: T): [T, (v: Update<T>) => void] {
  if (!entries.has(key)) {
    let saved: T | undefined;
    try { saved = JSON.parse(localStorage.getItem(key) ?? "null") ?? undefined; } catch { /* unreadable: use the default */ }
    entries.set(key, { data: saved ?? initial });
  }
  const [value, set] = useKept<T>(key, initial);
  const store = useCallback((v: Update<T>) => {
    set(v);
    try { localStorage.setItem(key, JSON.stringify(peek<T>(key))); } catch { /* storage blocked: lasts until you close the tab */ }
  }, [key, set]);
  return [value, store];
}

/** Calls fn every ms while `on`, but not while the browser tab is hidden. */
export function usePoll(fn: () => unknown, ms: number, on = true) {
  const latest = useRef(fn);
  latest.current = fn;
  useEffect(() => {
    if (!on) return;
    const t = setInterval(() => { if (!document.hidden) latest.current(); }, ms);
    return () => clearInterval(t);
  }, [ms, on]);
}
