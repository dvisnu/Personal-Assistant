import { forwardRef, useEffect, useId, useRef, type ButtonHTMLAttributes, type ReactNode } from "react";
import { AlertTriangle, X } from "lucide-react";
import type { AgentId } from "../api/types";
import { cn } from "../lib/format";

// ---------- Button ----------

type Variant = "primary" | "dark" | "outline" | "ghost" | "danger";
type Size = "sm" | "md" | "lg" | "icon";

const VARIANTS: Record<Variant, string> = {
  primary: "bg-accent text-white hover:bg-accent-strong font-semibold",
  dark: "bg-ink text-white hover:bg-black font-semibold",
  outline: "border border-control bg-surface text-ink hover:bg-subtle hover:border-[#c3c7cf] font-medium",
  ghost: "text-body hover:bg-ink/5 font-medium",
  danger: "border border-control bg-surface text-danger hover:bg-files-tint hover:border-warn-line font-medium",
};
const SIZES: Record<Size, string> = {
  sm: "h-8 px-2.5 text-[12px] rounded-md gap-1.5",
  md: "h-10 px-3.5 text-[13px] rounded-lg gap-2",
  lg: "h-11 px-5 text-[14px] rounded-[10px] gap-2",
  icon: "h-11 w-11 rounded-[10px]", // no side padding: it would squash the icon
};

export const Button = forwardRef<HTMLButtonElement, ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: Size }>(
  function Button({ variant = "outline", size = "md", className, type = "button", ...rest }, ref) {
    return (
      <button
        ref={ref}
        type={type}
        className={cn(
          "inline-flex shrink-0 items-center justify-center whitespace-nowrap transition-colors disabled:cursor-not-allowed disabled:opacity-50",
          VARIANTS[variant], SIZES[size], className,
        )}
        {...rest}
      />
    );
  },
);

// ---------- Agent badge ----------

const AGENT_STYLE: Record<AgentId, string> = {
  argus: "bg-argus-tint text-argus",
  research: "bg-research-tint text-research",
  knowledge: "bg-knowledge-tint text-knowledge",
  files: "bg-files-tint text-files",
  news: "bg-news-tint text-news",
  weather: "bg-weather-tint text-weather",
  drive: "bg-drive-tint text-drive",
  calendar: "bg-calendar-tint text-calendar",
  email: "bg-email-tint text-email",
};
export const AGENT_TEXT: Record<AgentId, string> = {
  argus: "text-argus", research: "text-research", knowledge: "text-knowledge", files: "text-files", news: "text-news", weather: "text-weather", drive: "text-drive", calendar: "text-calendar", email: "text-email",
};
export const AGENT_DOT: Record<AgentId, string> = {
  argus: "bg-ink", research: "bg-accent", knowledge: "bg-knowledge-solid", files: "bg-files", news: "bg-news", weather: "bg-weather", drive: "bg-drive", calendar: "bg-calendar", email: "bg-email",
};

export function AgentBadge({ agent, children, live }: { agent: AgentId; children: ReactNode; live?: boolean }) {
  return (
    <span className={cn("inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[12px] font-medium", AGENT_STYLE[agent])}>
      {live && <span className={cn("h-1.5 w-1.5 animate-pulse-dot rounded-full", AGENT_DOT[agent])} aria-hidden />}
      {children}
    </span>
  );
}

// ---------- Card, headings ----------

export function Card({ className, children, ...rest }: React.HTMLAttributes<HTMLElement>) {
  return <section className={cn("rounded-xl border border-line bg-surface", className)} {...rest}>{children}</section>;
}

export function CardTitle({ children, className }: { children: ReactNode; className?: string }) {
  return <h2 className={cn("font-display text-[15px] font-semibold", className)}>{children}</h2>;
}

export function PageHeader({ title, description, actions, eyebrow }: { title: string; description?: ReactNode; actions?: ReactNode; eyebrow?: ReactNode }) {
  return (
    <header className="flex flex-wrap items-end justify-between gap-3">
      <div className="min-w-0">
        {eyebrow}
        <h1 className="font-display text-[26px] font-semibold tracking-[-0.01em]">{title}</h1>
        {description && <p className="text-muted">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </header>
  );
}

// ---------- Meter ----------

export function Meter({ label, used, limit, unit, tone = "bg-accent" }: { label: string; used: number; limit: number; unit: string; tone?: string }) {
  const pct = Math.min(100, (used / limit) * 100);
  const hot = pct >= 80;
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex justify-between gap-2 text-[12px]">
        <span>{label}</span>
        <span className={cn("shrink-0 whitespace-nowrap font-mono", hot && "font-semibold text-danger")}>{used} / {limit} {unit}</span>
      </div>
      <div className="h-1.5 rounded-full bg-[#e9ebef]" role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={limit} aria-valuenow={used}>
        <div className={cn("h-1.5 rounded-full transition-[width] duration-500", hot ? "bg-danger" : tone)} style={{ width: `${Math.max(pct, used > 0 ? 2 : 0)}%` }} />
      </div>
    </div>
  );
}

// ---------- Spinner / skeleton / empty ----------

export function Spinner({ className }: { className?: string }) {
  return <span className={cn("inline-block h-4 w-4 animate-spin rounded-full border-2 border-current border-r-transparent", className)} aria-hidden />;
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cn("animate-pulse rounded-md bg-[#e9ebef]", className)} />;
}

export function Empty({ icon, title, children }: { icon?: ReactNode; title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 px-6 py-12 text-center">
      {icon && <div className="text-faint">{icon}</div>}
      <div className="font-medium">{title}</div>
      {children && <div className="max-w-sm text-[13px] text-muted">{children}</div>}
    </div>
  );
}

/** Loading failed: say why and offer another try, instead of grey boxes forever. */
export function LoadError({ title, error, onRetry }: { title: string; error: string; onRetry: () => void }) {
  return (
    <div role="alert">
      <Empty icon={<AlertTriangle size={26} />} title={title}>
        <p className="break-words">{error}</p>
        <Button className="mt-3" onClick={onRetry}>Try again</Button>
      </Empty>
    </div>
  );
}

// ---------- Dialog (native <dialog>: focus trap, Esc and backdrop for free) ----------

export function Dialog({ open, onClose, title, description, children, footer, width = "max-w-md" }: {
  open: boolean; onClose: () => void; title: string; description?: ReactNode; children?: ReactNode; footer?: ReactNode; width?: string;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  // Close on a press AND release outside. Selecting text and letting go outside the box also ends
  // in a "click" on the backdrop, which used to throw away what you were typing.
  const pressedOutside = useRef(false);
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) {
      d.showModal(); // puts the focus on the first button, which is Close: prefer the first field
      d.querySelector<HTMLElement>("input, textarea")?.focus();
    }
    if (!open && d.open) d.close();
  }, [open]);
  return (
    <dialog
      ref={ref}
      onClose={onClose}
      onMouseDown={(e) => { pressedOutside.current = e.target === ref.current; }}
      onClick={(e) => { if (e.target === ref.current && pressedOutside.current) onClose(); }}
      className={cn("m-auto w-[calc(100vw-2rem)] rounded-2xl border border-line bg-surface p-0 text-ink shadow-2xl open:animate-rise", width)}
      aria-labelledby={titleId}
    >
      <div className="flex flex-col gap-4 p-5">
        <div className="flex items-start justify-between gap-4">
          <div>
            <h2 id={titleId} className="font-display text-[18px] font-semibold">{title}</h2>
            {description && <div className="mt-1 text-[13px] text-muted">{description}</div>}
          </div>
          <button aria-label="Close" onClick={onClose} className="-m-1 grid h-9 w-9 place-items-center rounded-lg text-faint hover:bg-ground hover:text-ink">
            <X size={18} />
          </button>
        </div>
        {open && children}
        {footer && <div className="flex flex-wrap justify-end gap-2 pt-1">{footer}</div>}
      </div>
    </dialog>
  );
}

// ---------- Form field ----------

export function Field({ label, hint, error, children, id }: { label: string; hint?: ReactNode; error?: string | null; children: ReactNode; id: string }) {
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={id} className="text-[13px] font-medium">{label}</label>
      {children}
      {error ? <div className="text-[12px] text-danger" role="alert">{error}</div> : hint && <div className="text-[12px] text-muted">{hint}</div>}
    </div>
  );
}

export const inputClass =
  "h-10 w-full min-w-0 rounded-lg border border-control bg-surface px-3 text-[14px] text-ink placeholder:text-faint focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/20";
