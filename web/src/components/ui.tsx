import { forwardRef, useEffect, useId, useRef, useState, type ButtonHTMLAttributes, type CSSProperties, type ReactNode } from "react";
import {
  AlertTriangle, BookOpen, CalendarDays, Check, CloudSun, Copy, FilePen, Globe, HardDrive, Mail, Newspaper, Wallet, X, type LucideIcon,
} from "lucide-react";
import type { AgentId } from "../api/types";
import { useToast } from "../lib/context";
import { copyText } from "../lib/copy";
import { cn } from "../lib/format";
import { Logo } from "./Logo";

// ---------- Buttons ----------

type Variant = "primary" | "outline" | "ghost" | "danger";
type Size = "sm" | "md" | "lg" | "icon";

const VARIANTS: Record<Variant, string> = {
  primary: "border border-accent bg-accent text-on-accent hover:bg-accent/85 font-semibold",
  outline: "border border-control bg-surface text-ink hover:bg-subtle hover:border-muted font-medium",
  ghost: "text-muted hover:bg-ink/7 hover:text-ink font-medium",
  danger: "border border-control bg-surface text-danger hover:bg-danger/8 hover:border-danger/50 font-medium",
};
const SIZES: Record<Size, string> = {
  sm: "h-8 px-2.5 text-[13px] rounded-lg gap-1.5",
  md: "h-[38px] px-3.5 text-[13px] rounded-[9px] gap-2",
  lg: "h-11 px-5 text-[14px] rounded-[10px] gap-2",
  icon: "h-[42px] w-[42px] rounded-xl", // no side padding: it would squash the icon
};

export const Button = forwardRef<HTMLButtonElement, ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: Size }>(
  function Button({ variant = "outline", size = "md", className, type = "button", ...rest }, ref) {
    return (
      <button
        ref={ref}
        type={type}
        className={cn(
          "inline-flex shrink-0 items-center justify-center whitespace-nowrap transition-[background-color,border-color,color,scale] duration-200 ease-spring enabled:active:scale-[0.96] disabled:cursor-not-allowed disabled:opacity-45",
          VARIANTS[variant], SIZES[size], className,
        )}
        {...rest}
      />
    );
  },
);

/** A square button with only an icon. The label is its name for screen readers, and its tooltip. */
export const IconButton = forwardRef<HTMLButtonElement, ButtonHTMLAttributes<HTMLButtonElement> & { label: string; danger?: boolean; small?: boolean }>(
  function IconButton({ label, danger, small, className, type = "button", ...rest }, ref) {
    return (
      <button ref={ref} type={type} aria-label={label} title={label}
        className={cn("grid shrink-0 place-items-center rounded-lg text-muted transition-[background-color,color,scale] duration-200 ease-spring hover:bg-ink/8 active:scale-[0.88] disabled:opacity-45",
          small ? "h-[26px] w-[26px]" : "h-8 w-8 max-nav:h-10 max-nav:w-10", danger ? "hover:text-danger" : "hover:text-ink", className)}
        {...rest} />
    );
  },
);

/** Copies `text()` and says so on the button itself. */
export function CopyButton({ text, label = "Copy", icon = 15, className, variant = "ghost", size = "sm", disabled, hideLabel }: {
  text: () => string; label?: string; icon?: number; className?: string; variant?: Variant; size?: Size; disabled?: boolean; hideLabel?: string;
}) {
  const toast = useToast();
  const [copied, setCopied] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);
  return (
    <Button variant={variant} size={size} disabled={disabled} className={cn(copied && "text-ok!", className)} onClick={async () => {
      if (!(await copyText(text()))) return toast({ title: "Couldn't copy", body: "Your browser blocked the clipboard. Select the text and press Ctrl+C.", tone: "error" });
      setCopied(true);
      clearTimeout(timer.current);
      timer.current = setTimeout(() => setCopied(false), 1600);
    }}>
      {copied ? <Check size={icon} className="animate-pop" aria-hidden /> : <Copy size={icon} aria-hidden />}
      <span className={hideLabel} role="status">{copied ? "Copied" : label}</span>
    </Button>
  );
}

// ---------- Agents ----------

/** Sets --c to an agent's colour: text-(--c), bg-(--c) and bg-tint then use it. */
export const agentColor = (id: AgentId) => ({ "--c": `var(--color-${id})` }) as CSSProperties;

const AGENT_ICON: Record<Exclude<AgentId, "argus">, LucideIcon> = {
  research: Globe, news: Newspaper, weather: CloudSun, knowledge: BookOpen, files: FilePen, drive: HardDrive, calendar: CalendarDays, email: Mail, finance: Wallet,
};

export function AgentTile({ agent, size = 34, className }: { agent: AgentId; size?: number; className?: string }) {
  const box = { ...agentColor(agent), width: size, height: size, borderRadius: size * 0.3 };
  if (agent === "argus") return <span className="shrink-0" style={box}><Logo className="h-full w-full" /></span>;
  const Icon = AGENT_ICON[agent];
  return <span style={box} className={cn("bg-tint grid shrink-0 place-items-center text-(--c)", className)}><Icon size={Math.round(size * 0.52)} strokeWidth={1.8} aria-hidden /></span>;
}

export function AgentBadge({ agent, children, live }: { agent: AgentId; children: ReactNode; live?: boolean }) {
  return (
    <span style={agentColor(agent)} className="bg-tint inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[13px] font-medium text-(--c)">
      {live && <span className="h-2 w-2 animate-pulse-dot rounded-full bg-(--c)" aria-hidden />}
      {children}
    </span>
  );
}

// ---------- Small pieces ----------

const TAGS = { plain: "border-line bg-subtle text-body", ok: "border-transparent bg-ok/10 text-ok", warn: "border-warn-line bg-warn-bg text-ink" };

export function Tag({ tone = "plain", children, ...rest }: { tone?: keyof typeof TAGS; children: ReactNode } & React.HTMLAttributes<HTMLElement>) {
  return <span className={cn("inline-block whitespace-nowrap rounded-full border px-2.5 py-px text-[13px] font-medium", TAGS[tone])} {...rest}>{children}</span>;
}

/** Something to know before going on. */
export function Notice({ icon: Icon = AlertTriangle, children, className, ...rest }: { icon?: LucideIcon; children: ReactNode } & React.HTMLAttributes<HTMLElement>) {
  return (
    <div className={cn("flex items-start gap-2.5 rounded-[10px] border border-warn-line bg-warn-bg px-3.5 py-2.5 text-[13px]", className)} {...rest}>
      <Icon size={17} className="mt-px shrink-0 text-gold" aria-hidden /><div className="min-w-0 flex-1 [overflow-wrap:anywhere]">{children}</div>
    </div>
  );
}

export function Code({ children }: { children: ReactNode }) {
  return <code className="rounded-[5px] border border-line bg-subtle px-1 py-px font-mono text-[0.9em] [overflow-wrap:anywhere]">{children}</code>;
}

export function Card({ className, children, ...rest }: React.HTMLAttributes<HTMLElement>) {
  return <section className={cn("rounded-[14px] border border-line bg-surface", className)} {...rest}>{children}</section>;
}

export function CardTitle({ children, className }: { children: ReactNode; className?: string }) {
  return <h2 className={cn("text-[16px] font-semibold tracking-[-0.005em]", className)}>{children}</h2>;
}

export function PageHeader({ title, description }: { title: string; description?: ReactNode }) {
  return (
    <header className="min-w-0">
      <h1 className="text-[24px] font-semibold leading-tight tracking-[-0.02em]">{title}</h1>
      {description && <p className="mt-1 max-w-[75ch] text-muted">{description}</p>}
    </header>
  );
}

// ---------- Meter ----------

export function Meter({ label, used, limit, unit, }: { label: string; used: number; limit: number; unit: string }) {
  const pct = Math.min(100, (used / limit) * 100);
  const hot = pct >= 80;
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex justify-between gap-2 text-[13px]">
        <span>{label}</span>
        <span className={cn("shrink-0 whitespace-nowrap font-semibold", hot && "font-semibold text-danger")}>{used} / {limit} {unit}</span>
      </div>
      <div className="h-1.5 rounded-full bg-line" role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={limit} aria-valuenow={used}>
        <div className={cn("h-1.5 rounded-full transition-[width] duration-500", hot ? "bg-danger" : "bg-accent")} style={{ width: `${Math.max(pct, used > 0 ? 2 : 0)}%` }} />
      </div>
    </div>
  );
}

// ---------- Spinner / skeleton / empty ----------

export function Spinner({ className }: { className?: string }) {
  return <span className={cn("inline-block h-4 w-4 animate-spin rounded-full border-2 border-current border-r-transparent", className)} aria-hidden />;
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cn("animate-pulse rounded-md bg-line", className)} />;
}

export function Empty({ icon, title, children }: { icon?: ReactNode; title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 px-6 py-12 text-center">
      {icon && <div className="text-muted">{icon}</div>}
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
      className={cn("m-auto w-[calc(100vw-2rem)] rounded-[17px] border border-line bg-surface p-0 text-ink shadow-2xl shadow-black/30 open:animate-rise", width)}
      aria-labelledby={titleId}
    >
      <div className="flex flex-col gap-4 p-5">
        <div className="flex items-start justify-between gap-4">
          <div>
            <h2 id={titleId} className="text-[18px] font-semibold">{title}</h2>
            {description && <div className="mt-1 text-[13px] text-muted">{description}</div>}
          </div>
          <IconButton label="Close" onClick={onClose} className="-m-1"><X size={18} /></IconButton>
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
      {error ? <div className="text-[13px] text-danger" role="alert">{error}</div> : hint && <div className="text-[13px] text-muted">{hint}</div>}
    </div>
  );
}

export const inputClass =
  "h-10 w-full min-w-0 rounded-lg border border-control bg-surface px-3 text-[14px] text-ink placeholder:text-muted focus:border-accent focus:outline-none focus:ring-3 focus:ring-accent/20";
