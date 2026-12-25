import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link, Outlet, useLocation, useNavigate } from "react-router";
import { motion } from "motion/react";
import { Cpu, Folder, ListTodo, Lock, Menu, MessageSquare, Monitor, Moon, PanelLeft, Plug, Plus, Search, SlidersHorizontal, Sun, Wallet, X } from "lucide-react";
import type { ChatSummary } from "../api/types";
import { ChatStore, useActivity, type Activity } from "../chat/store";
import { useApi, useToast } from "../lib/context";
import { cn, errorText, formatAgo } from "../lib/format";
import { usePoll, useStored } from "../lib/query";
import { useKeptScroll } from "../lib/scroll";
import { useTheme, type Theme } from "../lib/theme";
import { Logo } from "./Logo";
import { Palette } from "./Palette";
import { SetupGate } from "./SetupGate";

// ---------- chats list, shared by the sidebar and the chat screen ----------

interface ChatsState {
  chats: ChatSummary[] | null; // null = not loaded yet
  error: string | null;
  store: ChatStore;
  refresh: () => Promise<void>;
  /** An empty chat to type in: the one you already have, or a new one. */
  emptyChat: () => Promise<string>;
  newChat: () => Promise<void>;
}
const ChatsContext = createContext<ChatsState | null>(null);
export const useChats = () => useContext(ChatsContext)!;

function ChatsProvider({ children }: { children: ReactNode }) {
  const { api, status, serverUp, storageChanged } = useApi();
  const navigate = useNavigate();
  const toast = useToast();
  const { pathname } = useLocation();
  const here = useRef(pathname);
  here.current = pathname;
  const [store] = useState(() => new ChatStore(api));
  const [chats, setChats] = useState<ChatSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const known = useRef(chats);
  known.current = chats;

  const refresh = useCallback(async () => {
    if (!status.ready) return; // no chats before the models are picked
    try {
      const list = await api.chat.list();
      setError(null);
      setChats((old) => list.map((c) => {
        // the server names a chat a moment after its first message: keep our name until then
        const mine = c.title === "New chat" ? old?.find((o) => o.id === c.id)?.title : undefined;
        return mine ? { ...c, title: mine } : c;
      }));
    } catch (e) {
      setError(errorText(e));
    }
  }, [api, status.ready]);

  const creating = useRef<Promise<string> | null>(null);
  const emptyChat = useCallback(() => {
    const unused = known.current?.find((c) => store.isEmpty(c.id));
    if (unused) return Promise.resolve(unused.id);
    creating.current ??= api.chat.create().then((c) => { // two quick clicks make one chat
      store.created(c.id);
      setChats((old) => [c, ...(old ?? []).filter((o) => o.id !== c.id)]);
      return c.id;
    }).finally(() => { creating.current = null; });
    return creating.current;
  }, [api, store]);

  const newChat = useCallback(async () => {
    try {
      navigate(`/chat/${await emptyChat()}`);
    } catch (e) {
      toast({ title: "Couldn't start a chat", body: errorText(e), tone: "error" });
    }
  }, [emptyChat, navigate, toast]);

  // on start, and again when Hermes or the server comes back
  useEffect(() => { void refresh(); }, [refresh, status.hermes, serverUp]);

  // What a run does while you may be looking at something else.
  useEffect(() => {
    const away = (id: string) => here.current !== `/chat/${id}` && store.watched() !== id;
    const open = (id: string) => ({ label: "Open", run: () => void navigate(`/chat/${id}`) });
    /** To-dos are changed in chat without asking. So Undo is offered, wherever you are. */
    async function offerUndo(since: string) {
      const { changes } = await api.planner.act<{ changes: { id: number; label: string }[] }>("since", { at: since }).catch(() => ({ changes: [] }));
      if (!changes.length) return;
      toast({ title: changes.length === 1 ? changes[0].label : `${changes.length} changes in your Planner`, action: { label: "Undo", run: async () => {
        try {
          for (const c of changes) await api.planner.act("undo", { change: c.id });
          toast({ title: "Undone" });
        } catch (e) {
          toast({ title: "Couldn't undo it", body: errorText(e), tone: "error" });
        }
      } } });
    }
    store.hooks = {
      sent(id, text) {
        const title = text.length > 42 ? `${text.slice(0, 40).trimEnd()}…` : text;
        setChats((old) => {
          const c = old?.find((o) => o.id === id);
          return c ? [{ ...c, title: c.title === "New chat" ? title : c.title, updated: new Date().toISOString() }, ...old!.filter((o) => o !== c)] : old;
        });
      },
      asked(id, a) {
        if (away(id)) toast({ title: "Argus needs your approval", body: `${a.action} ${a.path}`, action: open(id) });
      },
      ended(id, reply) {
        const d = reply.delegation;
        if (reply.report?.done.length || [d?.agent, ...(d?.also ?? [])].some((a) => a === "files" || a === "finance")) storageChanged(); // finance: exports
        void refresh();
        if (store.get(id).run?.steps.some((s) => s.tool.startsWith("planner_"))) void offerUndo(reply.at);
        if (away(id)) toast({ title: reply.status === "error" ? "Argus couldn't finish" : "Argus answered", body: reply.error, tone: reply.status === "error" ? "error" : "default", action: open(id) });
      },
    };
  }, [api, store, navigate, toast, refresh, storageChanged]);

  const value = useMemo(() => ({ chats, error, store, refresh, emptyChat, newChat }), [chats, error, store, refresh, emptyChat, newChat]);
  return <ChatsContext.Provider value={value}>{children}</ChatsContext.Provider>;
}

// ---------- where you were in each section, so its menu item takes you back there ----------

const section = (pathname: string) => `/${pathname.split("/")[1]}`;

function usePlaces(): Record<string, string> {
  const { pathname, search } = useLocation();
  const [places, setPlaces] = useState<Record<string, string>>({});
  useEffect(() => {
    if (pathname === "/" || pathname === "/chat") return; // only a stop on the way to a chat
    setPlaces((p) => ({ ...p, [section(pathname)]: pathname + search }));
  }, [pathname, search]);
  return places;
}

/** A scrolling page. Each one keeps its own scroll position, and a new one starts at the top. */
export function Page() {
  const { pathname } = useLocation();
  return <PageScroll key={pathname} name={pathname} />;
}

function PageScroll({ name }: { name: string }) {
  const { ref, onScroll } = useKeptScroll<HTMLElement>(name);
  useEffect(() => ref.current?.focus({ preventScroll: true }), [ref]); // so PageDown and the arrow keys scroll it right away
  return (
    <main ref={ref} tabIndex={-1} onScroll={onScroll} className="min-h-0 flex-1 animate-fade overflow-y-auto overscroll-contain outline-none [scrollbar-gutter:stable]">
      <Outlet />
    </main>
  );
}

// ---------- the menu ----------

export const NAV = [
  { to: "/chat", label: "Chat", icon: MessageSquare },
  { to: "/planner", label: "Planner", icon: ListTodo },
  { to: "/files", label: "Files", icon: Folder },
  { to: "/knowledge", label: "Knowledge", icon: Search },
  { to: "/finance", label: "Finance", icon: Wallet },
  { to: "/agents", label: "Agents", icon: Cpu },
  { to: "/models", label: "Models", icon: SlidersHorizontal },
  { to: "/connections", label: "Connections", icon: Plug },
];

function ActivityDot({ activity }: { activity?: Activity }) {
  if (!activity) return null;
  const waiting = activity === "waiting";
  return (
    <span className="flex shrink-0 items-center gap-1.5 text-[13px]">
      <span className={cn("h-2 w-2 animate-pulse-dot rounded-full", waiting ? "bg-gold" : "bg-ok")} aria-hidden />
      {waiting ? "needs you" : "working"}
    </span>
  );
}

const busiest = (all: Record<string, Activity>): Activity | undefined => {
  const list = Object.values(all);
  return list.includes("waiting") ? "waiting" : list[0];
};

const THEMES: { id: Theme; label: string; icon: typeof Sun }[] = [
  { id: "light", label: "Light", icon: Sun }, { id: "dark", label: "Dark", icon: Moon }, { id: "", label: "Same as Windows", icon: Monitor },
];

function ThemeSwitch() {
  const { theme, setTheme } = useTheme();
  return (
    <div role="radiogroup" aria-label="Colours" className="flex w-fit rounded-lg bg-rail-raised/70 p-0.5">
      {THEMES.map(({ id, label, icon: Icon }) => (
        <button key={id} role="radio" aria-checked={theme === id} aria-label={label} title={label} onClick={() => setTheme(id)}
          className={cn("grid h-7 w-8 place-items-center rounded-md transition-colors", theme === id ? "bg-surface text-ink shadow-sm" : "text-rail-muted hover:text-rail-text")}>
          <Icon size={15} aria-hidden />
        </button>
      ))}
    </div>
  );
}

const railButton = "grid h-8 w-8 shrink-0 place-items-center rounded-lg text-rail-muted transition-colors enabled:hover:bg-rail-raised enabled:hover:text-rail-text disabled:cursor-not-allowed disabled:opacity-45";

/** slim: icons only. */
function Sidebar({ places, slim, onSlim, onSearch, onNavigate }: {
  places: Record<string, string>; slim?: boolean; onSlim?: () => void; onSearch: () => void; onNavigate?: () => void;
}) {
  const { status, serverUp } = useApi();
  const { chats, error, store, refresh, newChat } = useChats();
  const activity = useActivity(store);
  const { pathname } = useLocation();
  const live = serverUp && status.mode === "live" && status.hermes === "connected";
  const [, tick] = useState(0);
  usePoll(() => tick((n) => n + 1), 30_000); // "5 min ago" has to move on
  const pill = onSlim ? "pill" : "pill-phone"; // both menus can be on the page for a moment
  const state = live ? "Hermes connected" : status.mode === "demo" ? "Demo mode" : serverUp ? "Hermes offline" : "Server offline";
  const detail = live ? status.model : status.mode === "demo" ? "Sample data, no models called" : serverUp ? "Start the gateway to chat" : "Run start.cmd again";

  return (
    <div className="flex h-full flex-col gap-4.5 px-3 py-4 text-rail-text">
      {/* on a phone the logo is already in the top bar */}
      {onSlim && <div className={cn("flex shrink-0 items-center", slim ? "flex-col gap-3" : "h-10 justify-between pl-1")}>
          <Link to={places["/chat"] ?? "/chat"} onClick={onNavigate} aria-label="Argus" className="rounded-md">
            {slim ? <Logo className="h-[34px] w-[34px]" /> : <Logo kind="word" className="h-auto w-[118px]" />}
          </Link>
          <button aria-label={slim ? "Widen the menu" : "Shrink the menu"} title={slim ? "Widen the menu" : "Shrink the menu"} onClick={onSlim} className={railButton}><PanelLeft size={18} /></button>
        </div>}

      <button onClick={() => { onNavigate?.(); onSearch(); }} aria-label="Search or jump to" title={slim ? "Search or jump to (Ctrl+K)" : undefined}
        className="flex h-[38px] shrink-0 items-center gap-2.5 overflow-hidden whitespace-nowrap rounded-[10px] border border-rail-text/20 px-2.5 text-rail-muted transition-colors hover:border-rail-text/40 hover:text-rail-text">
        <Search size={18} className="shrink-0" aria-hidden />{!slim && <><span>Search or jump to</span><kbd className="ml-auto font-sans text-[12px] font-medium">Ctrl K</kbd></>}
      </button>

      <nav aria-label="Main" className="flex shrink-0 flex-col">
        {NAV.map(({ to, label, icon: Icon }) => {
          const active = section(pathname) === to;
          const busy = to === "/chat" && !active ? busiest(activity) : undefined;
          // From elsewhere: back to where you were. Already there: to its start (a chat stays open).
          const target = active && to !== "/chat" ? to : places[to] ?? to;
          if (!status.ready && to !== "/models") return (
            <span key={to} aria-disabled title={slim ? `${label}: finish the Models page first` : "Finish the Models page first"} className="flex h-[42px] cursor-not-allowed items-center gap-2.5 whitespace-nowrap rounded-[10px] px-2.5 opacity-45">
              <Icon size={19} strokeWidth={1.8} className="shrink-0" aria-hidden />
              {slim ? <span className="sr-only">{label}</span> : <><span className="mr-auto">{label}</span><Lock size={14} className="shrink-0" aria-hidden /></>}
            </span>
          );
          return (
            <Link
              key={to}
              to={target}
              onClick={onNavigate}
              aria-current={active ? "page" : undefined}
              aria-label={slim ? label : undefined}
              title={slim ? label : undefined}
              className={cn("group relative flex h-[42px] items-center gap-2.5 whitespace-nowrap rounded-[10px] px-2.5 transition-opacity", active ? "font-semibold" : "opacity-85 hover:opacity-100")}
            >
              {active && <motion.span layoutId={pill} className="absolute inset-0 rounded-[10px] bg-rail-raised" transition={{ type: "spring", bounce: 0.2, visualDuration: 0.4 }} aria-hidden />}
              <Icon size={19} strokeWidth={1.8} className="relative shrink-0 transition-[scale] duration-300 ease-spring group-hover:scale-[1.14]" aria-hidden />
              {!slim && <span className="relative mr-auto">{label}</span>}
              {busy && (slim ? <span className={cn("absolute right-1.5 top-1.5 h-2 w-2 animate-pulse-dot rounded-full", busy === "waiting" ? "bg-gold" : "bg-ok")} aria-hidden /> : <span className="relative"><ActivityDot activity={busy} /></span>)}
            </Link>
          );
        })}
      </nav>

      {slim ? (
        <button aria-label="New chat" title="New chat" disabled={!status.ready} onClick={() => void newChat()} className={cn(railButton, "mx-auto h-[38px] w-[38px]")}><Plus size={18} /></button>
      ) : (
        <div className="flex min-h-0 flex-1 flex-col gap-1">
          <div className="flex items-center justify-between pl-2.5">
            <h2 className="text-[13px] font-semibold text-rail-muted">Recent chats</h2>
            <button aria-label="New chat" title="New chat" disabled={!status.ready} onClick={() => { void newChat(); onNavigate?.(); }} className={railButton}><Plus size={17} /></button>
          </div>
          <div className="-mx-1 flex min-h-0 flex-col gap-0.5 overflow-y-auto overscroll-contain px-1">
            {error && !chats?.length && (
              <div className="px-2.5 text-[13px] text-rail-muted">
                Couldn't load your chats. <button className="text-rail-text underline underline-offset-2" onClick={() => void refresh()}>Try again</button>
              </div>
            )}
            {chats?.map((c) => {
              const active = pathname === `/chat/${c.id}`;
              return (
                <Link
                  key={c.id}
                  to={`/chat/${c.id}`}
                  onClick={onNavigate}
                  aria-current={active ? "page" : undefined}
                  className={cn("shrink-0 rounded-[9px] px-2.5 py-1.5 transition-colors", active ? "bg-rail-raised" : "hover:bg-rail-raised/60")}
                >
                  <div className="truncate">{c.title}</div>
                  <div className="text-[13px] text-rail-muted">{activity[c.id] ? <ActivityDot activity={activity[c.id]} /> : formatAgo(c.updated)}</div>
                </Link>
              );
            })}
          </div>
        </div>
      )}

      <div className={cn("mt-auto flex shrink-0 flex-col gap-3 border-t border-rail-text/15 pt-3 text-[13px]", slim ? "items-center" : "pl-2.5")}>
        <div className="flex min-w-0 items-start gap-2.5" title={slim ? `${state}. ${detail}` : undefined}>
          <span className={cn("mt-1.5 h-2 w-2 shrink-0 rounded-full", live ? "bg-ok" : "bg-gold")} aria-hidden />
          {slim ? <span className="sr-only">{state}</span> : <div className="min-w-0"><div>{state}</div><div className="line-clamp-2 text-rail-muted" title={detail}>{detail}</div></div>}
        </div>
        {!slim && <div className="-ml-1"><ThemeSwitch /></div>}
      </div>
    </div>
  );
}

export function Shell() {
  // A file dropped beside the upload area would make the browser leave the app and open the file.
  useEffect(() => {
    const block = (e: DragEvent) => {
      if (e.defaultPrevented || !e.dataTransfer?.types.includes("Files")) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = "none";
    };
    window.addEventListener("dragover", block);
    window.addEventListener("drop", block);
    return () => { window.removeEventListener("dragover", block); window.removeEventListener("drop", block); };
  }, []);

  return <ChatsProvider><Frame /></ChatsProvider>;
}

/** The window itself never scrolls: the menu, the page and the trace each scroll on their own. */
function Frame() {
  const [open, setOpen] = useState(false);
  const [searching, setSearching] = useState(false);
  const [slim, setSlim] = useStored("argus.slim", false);
  const { status } = useApi();
  const { store } = useChats();
  const waiting = busiest(useActivity(store)) === "waiting";
  const places = usePlaces();
  const { pathname } = useLocation();
  useEffect(() => setOpen(false), [pathname]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "k") {
        e.preventDefault(); // the browser would go to its address bar
        if (!document.querySelector("dialog:modal")) setSearching(true);
      } else if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <div className="flex h-dvh flex-col overflow-hidden nav:flex-row">
      {/* phone / tablet top bar */}
      <div className="z-30 flex h-14 shrink-0 items-center gap-1 bg-rail px-3 text-rail-text nav:hidden">
        <Logo kind="word" className="mr-auto h-auto w-[104px]" />
        <button aria-label="Search or jump to" onClick={() => { setOpen(false); setSearching(true); }} className="grid h-11 w-11 place-items-center rounded-lg hover:bg-rail-raised"><Search size={20} /></button>
        <button aria-label={open ? "Close menu" : waiting ? "Open menu, Argus needs your approval" : "Open menu"} aria-expanded={open} onClick={() => setOpen((o) => !o)} className="relative grid h-11 w-11 place-items-center rounded-lg hover:bg-rail-raised">
          {open ? <X size={21} /> : <Menu size={21} />}
          {waiting && !open && <span className="absolute right-2 top-2 h-2.5 w-2.5 animate-pulse-dot rounded-full bg-gold" aria-hidden />}
        </button>
      </div>
      <div inert={!open} className={cn("fixed inset-0 top-14 z-20 transition-[visibility] duration-300 nav:hidden", open ? "visible" : "invisible")}>
        <div onClick={() => setOpen(false)} className={cn("absolute inset-0 bg-black/50 transition-opacity duration-300", !open && "opacity-0")} />
        <div className={cn("relative h-full w-[min(300px,84vw)] bg-rail transition-[translate] duration-400 ease-spring", !open && "-translate-x-[102%]")}>
          <Sidebar places={places} onSearch={() => setSearching(true)} onNavigate={() => setOpen(false)} />
        </div>
      </div>

      <aside className={cn("hidden shrink-0 overflow-hidden border-r border-rail-text/12 bg-rail transition-[width] duration-400 ease-spring nav:block", slim ? "w-[62px]" : "w-[236px]")}>
        <div className={cn("h-full", slim ? "w-[61px]" : "w-[235px]")}><Sidebar places={places} slim={slim} onSlim={() => setSlim(!slim)} onSearch={() => setSearching(true)} /></div>
      </aside>

      <div className="flex min-h-0 min-w-0 flex-1 flex-col">
        {status.mode === "demo" && (
          <div className="shrink-0 border-b border-warn-line bg-warn-bg px-4 py-1.5 text-center text-[13px]">
            <b>Demo mode:</b> the backend isn't running, so this uses a copy of your sample files and nothing on disk changes.
          </div>
        )}
        <SetupGate><Outlet /></SetupGate>
      </div>
      <Palette open={searching} onClose={() => setSearching(false)} />
    </div>
  );
}
