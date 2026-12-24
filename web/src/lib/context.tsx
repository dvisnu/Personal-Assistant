import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { AnimatePresence, motion } from "motion/react";
import { AlertTriangle, X } from "lucide-react";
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
      <div ref={layer} popover="manual" aria-live="polite" className="toasts pointer-events-none fixed inset-auto right-5 top-[4.5rem] m-0 flex w-[min(360px,calc(100vw-2.5rem))] flex-col gap-2 overflow-visible border-0 bg-transparent p-0 text-ink xl:bottom-5 xl:top-auto">
        <AnimatePresence mode="popLayout">
          {toasts.map((t) => {
            const bad = t.tone === "error";
            return (
              <motion.div
                key={t.id} layout
                initial={{ opacity: 0, y: 18, scale: 0.96 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, x: 30, transition: { duration: 0.18 } }}
                transition={{ type: "spring", bounce: 0.18, visualDuration: 0.34 }}
                role={bad ? "alert" : "status"}
                className={`pointer-events-auto flex items-start gap-2.5 rounded-[13px] px-4 py-3 shadow-xl shadow-black/20 ${bad ? "border border-danger/50 bg-surface text-ink" : "bg-ink text-ground"}`}
              >
                {bad && <AlertTriangle size={17} className="mt-0.5 shrink-0 text-danger" aria-hidden />}
                <div className="min-w-0 flex-1 [overflow-wrap:anywhere]">
                  <div className="font-semibold">{t.title}</div>
                  {t.body && <div className={bad ? "text-muted" : "opacity-85"}>{t.body}</div>}
                </div>
                {t.action && (
                  <button className="-my-1 h-8 shrink-0 rounded-md px-1.5 font-semibold underline underline-offset-3 outline-current" onClick={() => { t.action!.run(); dismiss(t.id); }}>
                    {t.action.label}
                  </button>
                )}
                <button aria-label="Dismiss" className="-my-1 -mr-1.5 grid h-8 w-8 shrink-0 place-items-center rounded-md opacity-70 outline-current hover:opacity-100" onClick={() => dismiss(t.id)}><X size={16} /></button>
              </motion.div>
            );
          })}
        </AnimatePresence>
      </div>
    </ToastContext.Provider>
  );
}

export const useToast = () => useContext(ToastContext);
