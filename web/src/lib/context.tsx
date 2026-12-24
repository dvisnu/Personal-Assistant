import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { connect, type Api } from "../api/client";
import type { SystemStatus } from "../api/types";
import { usePoll } from "./query";

// ---------- API ----------

interface ApiState {
  api: Api;
  status: SystemStatus;
  /** false while our own server (web/server.py) doesn't answer. */
  serverUp: boolean;
  /** Bumped after any change to storage/, so screens showing files reload. */
  storageVersion: number;
  storageChanged: () => void;
  /** Ask again now, e.g. after the last model was picked. */
  refreshStatus: () => Promise<void>;
}

const ApiContext = createContext<ApiState | null>(null);

export function ApiProvider({ children, fallback }: { children: ReactNode; fallback: ReactNode }) {
  const [api, setApi] = useState<Api | null>(null);
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [serverUp, setServerUp] = useState(true);
  const [storageVersion, setVersion] = useState(0);
  const storageChanged = useCallback(() => setVersion((v) => v + 1), []);

  const check = useCallback(async (a: Api) => {
    try {
      const next = await a.status();
      setServerUp(true);
      setStatus((s) => (s && s.mode === next.mode && s.hermes === next.hermes && s.model === next.model && s.ready === next.ready ? s : next));
    } catch {
      setServerUp(false);
      setStatus((s) => s ?? { mode: "live", hermes: "offline", model: "", ready: true });
    }
  }, []);

  useEffect(() => {
    let alive = true;
    void connect().then(async (a) => {
      await check(a);
      if (alive) setApi(a);
    });
    return () => { alive = false; };
  }, [check]);

  // Hermes can start or stop at any time: keep the light in the sidebar honest.
  const live = status?.mode === "live";
  usePoll(() => { if (api) void check(api); }, 10_000, live);
  useEffect(() => {
    if (!api || !live) return;
    const onShow = () => { if (!document.hidden) void check(api); };
    document.addEventListener("visibilitychange", onShow);
    return () => document.removeEventListener("visibilitychange", onShow);
  }, [api, live, check]);

  const refreshStatus = useCallback(async () => { if (api) await check(api); }, [api, check]);

  if (!api || !status) return <>{fallback}</>;
  return <ApiContext.Provider value={{ api, status, serverUp, storageVersion, storageChanged, refreshStatus }}>{children}</ApiContext.Provider>;
}

export function useApi(): ApiState {
  const ctx = useContext(ApiContext);
  if (!ctx) throw new Error("useApi outside ApiProvider");
  return ctx;
}

// ---------- Toasts ----------

export interface Toast {
  id: number;
  title: string;
  body?: string;
  tone?: "default" | "error";
  action?: { label: string; run: () => void };
}

const ToastContext = createContext<(t: Omit<Toast, "id">) => void>(() => {});

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const next = useRef(1);
  const dismiss = (id: number) => setToasts((ts) => ts.filter((t) => t.id !== id));
  const push = useCallback((t: Omit<Toast, "id">) => {
    const id = next.current++;
    setToasts((ts) => [...ts.slice(-2), { ...t, id }]);
    setTimeout(() => dismiss(id), t.action ? 8000 : 4500);
  }, []);

  // An open dialog is drawn above everything, whatever its z-index, and would dim an error about
  // itself. A popover is in that same top layer: showing it again puts it in front.
  const layer = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const el = layer.current;
    if (!el?.showPopover) return;
    if (el.matches(":popover-open")) {
      if (!document.querySelector("dialog:modal")) return;
      el.hidePopover();
    }
    el.showPopover();
  }, [toasts]);

  return (
    <ToastContext.Provider value={push}>
      {children}
      {/* top right on small screens: the bottom belongs to the message box */}
      <div ref={layer} popover="manual" aria-live="polite" className="pointer-events-none fixed inset-auto right-5 top-[4.5rem] m-0 flex w-[min(380px,calc(100vw-2.5rem))] flex-col gap-2 overflow-visible border-0 bg-transparent p-0 text-ink xl:bottom-5 xl:top-auto">
        {toasts.map((t) => (
          <div
            key={t.id}
            role={t.tone === "error" ? "alert" : "status"}
            className={`pointer-events-auto animate-rise rounded-xl border bg-surface px-4 py-3 shadow-lg shadow-black/5 ${t.tone === "error" ? "border-warn-line" : "border-line"}`}
          >
            <div className="flex items-start gap-3">
              <div className="min-w-0 flex-1">
                <div className={`font-semibold ${t.tone === "error" ? "text-danger" : ""}`}>{t.title}</div>
                {t.body && <div className="mt-0.5 break-words font-mono text-[12px] text-muted">{t.body}</div>}
              </div>
              {t.action && (
                <button
                  className="h-8 shrink-0 rounded-md border border-control px-3 text-[13px] font-medium hover:bg-ground"
                  onClick={() => { t.action!.run(); dismiss(t.id); }}
                >
                  {t.action.label}
                </button>
              )}
              <button aria-label="Dismiss" className="-mr-1 h-8 w-8 shrink-0 rounded-md text-faint hover:bg-ground" onClick={() => dismiss(t.id)}>×</button>
            </div>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

export const useToast = () => useContext(ToastContext);
