import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { connect, type Api } from "../api/client";
import type { SystemStatus } from "../api/types";

// ---------- API ----------

interface ApiState {
  api: Api;
  status: SystemStatus;
  /** Bumped after any change to storage/, so screens showing files reload. */
  storageVersion: number;
  storageChanged: () => void;
}

const ApiContext = createContext<ApiState | null>(null);

export function ApiProvider({ children, fallback }: { children: ReactNode; fallback: ReactNode }) {
  const [state, setState] = useState<{ api: Api; status: SystemStatus } | null>(null);
  const [storageVersion, setVersion] = useState(0);
  const storageChanged = useCallback(() => setVersion((v) => v + 1), []);

  useEffect(() => {
    let alive = true;
    connect()
      .then(async (api) => ({ api, status: await api.status() }))
      .then((s) => alive && setState(s));
    return () => { alive = false; };
  }, []);

  if (!state) return <>{fallback}</>;
  return <ApiContext.Provider value={{ ...state, storageVersion, storageChanged }}>{children}</ApiContext.Provider>;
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

  return (
    <ToastContext.Provider value={push}>
      {children}
      <div aria-live="polite" className="pointer-events-none fixed bottom-5 right-5 z-50 flex w-[min(380px,calc(100vw-2.5rem))] flex-col gap-2">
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
