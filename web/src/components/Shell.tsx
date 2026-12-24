import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link, Outlet, useLocation, useNavigate } from "react-router";
import { Cpu, Folder, Lock, Menu, MessageSquare, Plug, Plus, Search, SlidersHorizontal, X } from "lucide-react";
import type { ChatSummary } from "../api/types";
import { ChatStore, useActivity, type Activity } from "../chat/store";
import { useApi, useToast } from "../lib/context";
import { cn, errorText, formatAgo } from "../lib/format";
import { usePoll } from "../lib/query";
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
    const away = (id: string) => here.current !== `/chat/${id}`;
    const open = (id: string) => ({ label: "Open", run: () => void navigate(`/chat/${id}`) });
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
        if (reply.report?.done.length || d?.agent === "files" || d?.also?.includes("files")) storageChanged();
        void refresh();
        if (away(id)) toast({ title: reply.status === "error" ? "Argus couldn't finish" : "Argus answered", body: reply.error, tone: reply.status === "error" ? "error" : "default", action: open(id) });
      },
    };
  }, [store, navigate, toast, refresh, storageChanged]);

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
const scrolled = new Map<string, number>();

export function Page() {
  const { pathname } = useLocation();
  return <PageScroll key={pathname} name={pathname} />;
}

function PageScroll({ name }: { name: string }) {
  const box = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    const el = box.current!;
    el.scrollTop = scrolled.get(name) ?? 0;
    el.focus({ preventScroll: true }); // so PageDown and the arrow keys scroll it right away
  }, [name]);
  return (
    <main ref={box} tabIndex={-1} onScroll={(e) => { if (e.target === e.currentTarget) scrolled.set(name, e.currentTarget.scrollTop); }}
      className="min-h-0 flex-1 overflow-y-auto overscroll-contain outline-none [scrollbar-gutter:stable]">
      <Outlet />
    </main>
  );
}

// ---------- the eye logo ----------

export function Logo({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.6} strokeLinecap="round" strokeLinejoin="round" className={className} aria-hidden>
      <path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z" />
      <circle cx="12" cy="12" r="3" />
    </svg>
  );
}

const NAV = [
  { to: "/chat", label: "Chat", icon: MessageSquare },
  { to: "/files", label: "Files", icon: Folder },
  { to: "/knowledge", label: "Knowledge", icon: Search },
  { to: "/agents", label: "Agents", icon: Cpu },
  { to: "/models", label: "Models", icon: SlidersHorizontal },
  { to: "/connections", label: "Connections", icon: Plug },
];

function ActivityDot({ activity }: { activity?: Activity }) {
  if (!activity) return null;
  const waiting = activity === "waiting";
  return (
    <span className={cn("ml-auto flex shrink-0 items-center gap-1.5 text-[11px]", waiting ? "text-[#fbbf24]" : "text-[#9ca3af]")}>
      <span className={cn("h-2 w-2 animate-pulse-dot rounded-full", waiting ? "bg-[#f59e0b]" : "bg-[#60a5fa]")} aria-hidden />
      <span className={waiting ? undefined : "sr-only"}>{waiting ? "needs you" : "working"}</span>
    </span>
  );
}

const busiest = (all: Record<string, Activity>): Activity | undefined => {
  const list = Object.values(all);
  return list.includes("waiting") ? "waiting" : list[0];
};

function Sidebar({ places, onNavigate }: { places: Record<string, string>; onNavigate?: () => void }) {
  const { status, serverUp } = useApi();
  const { chats, error, store, refresh, newChat } = useChats();
  const activity = useActivity(store);
  const { pathname } = useLocation();
  const live = serverUp && status.mode === "live" && status.hermes === "connected";
  const [, tick] = useState(0);
  usePoll(() => tick((n) => n + 1), 30_000); // "5 min ago" has to move on

  return (
    <div className="flex h-full flex-col gap-6 px-3.5 py-5 text-rail-text">
      <div className="flex items-center gap-2.5 px-2 text-[#e8eaee]">
        <Logo className="h-[26px] w-[26px]" />
        <span className="font-display text-[20px] font-semibold tracking-[-0.01em]">Argus</span>
      </div>

      <nav aria-label="Main" className="flex flex-col gap-0.5">
        {NAV.map(({ to, label, icon: Icon }) => {
          const active = section(pathname) === to;
          // From elsewhere: back to where you were. Already there: to its start (a chat stays open).
          const target = active && to !== "/chat" ? to : places[to] ?? to;
          if (!status.ready && to !== "/models") return (
            <span key={to} aria-disabled title="Finish the Models page first" className="flex h-11 cursor-not-allowed items-center gap-2.5 rounded-lg px-2.5 opacity-45">
              <Icon size={18} strokeWidth={1.8} aria-hidden />{label}<Lock size={13} className="ml-auto" aria-hidden />
            </span>
          );
          return (
            <Link
              key={to}
              to={target}
              onClick={onNavigate}
              aria-current={active ? "page" : undefined}
              className={cn(
                "flex h-11 items-center gap-2.5 rounded-lg px-2.5 transition-colors",
                active ? "bg-rail-raised text-white" : "hover:bg-rail-hover hover:text-white",
              )}
            >
              <Icon size={18} strokeWidth={1.8} aria-hidden />
              {label}
              {to === "/chat" && !active && <ActivityDot activity={busiest(activity)} />}
            </Link>
          );
        })}
      </nav>

      <div className="flex min-h-0 flex-1 flex-col gap-1">
        <div className="flex items-center justify-between px-2.5 pb-1">
          <span className="text-[11px] font-semibold uppercase tracking-[0.08em] text-[#9ca3af]">Recent chats</span>
          <button aria-label="New chat" disabled={!status.ready} onClick={() => { void newChat(); onNavigate?.(); }} className="grid h-7 w-7 place-items-center rounded-md enabled:hover:bg-rail-hover enabled:hover:text-white disabled:cursor-not-allowed disabled:opacity-45">
            <Plus size={16} />
          </button>
        </div>
        <div className="-mx-1 flex min-h-0 flex-col gap-0.5 overflow-y-auto overscroll-contain px-1 [scrollbar-color:#3a3f4b_transparent]">
          {error && !chats?.length && (
            <div className="px-2.5 text-[12px] text-[#9ca3af]">
              Couldn't load your chats. <button className="text-white underline underline-offset-2" onClick={() => void refresh()}>Try again</button>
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
                className={cn("group shrink-0 rounded-lg px-2.5 py-2 text-[13px] transition-colors", active ? "bg-[#1e2128] text-white" : "hover:bg-rail-hover hover:text-white")}
              >
                <div className="truncate">{c.title}</div>
                <div className="flex items-center text-[11px] text-[#9ca3af]">{formatAgo(c.updated)}<ActivityDot activity={activity[c.id]} /></div>
              </Link>
            );
          })}
        </div>
      </div>

      <div className="flex flex-col gap-1.5 border-t border-rail-line px-2.5 pt-3.5 text-[12px] text-[#9ca3af]">
        <div className="flex items-center gap-2">
          <span className={cn("h-2 w-2 rounded-full", live ? "bg-ok" : "bg-[#f59e0b]")} aria-hidden />
          <span className="text-[#e8eaee]">{live ? "Hermes connected" : status.mode === "demo" ? "Demo mode" : serverUp ? "Hermes offline" : "Server offline"}</span>
        </div>
        <div>{live ? status.model : status.mode === "demo" ? "Sample data, no models called" : serverUp ? "Start the gateway to chat" : "Start web/server.py again"}</div>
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
  const { status } = useApi();
  const { store } = useChats();
  const waiting = busiest(useActivity(store)) === "waiting";
  const places = usePlaces();
  const { pathname } = useLocation();
  useEffect(() => setOpen(false), [pathname]);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  return (
    <div className="flex h-dvh flex-col overflow-hidden lg:flex-row">
      {/* phone / tablet top bar */}
      <div className="z-30 flex h-14 shrink-0 items-center justify-between bg-rail px-3 text-white lg:hidden">
        <div className="flex items-center gap-2 px-1"><Logo className="h-6 w-6" /><span className="font-display text-[18px] font-semibold">Argus</span></div>
        <button aria-label={open ? "Close menu" : waiting ? "Open menu, Argus needs your approval" : "Open menu"} aria-expanded={open} onClick={() => setOpen((o) => !o)} className="relative grid h-11 w-11 place-items-center rounded-lg hover:bg-rail-hover">
          {open ? <X size={20} /> : <Menu size={20} />}
          {waiting && !open && <span className="absolute right-2 top-2 h-2.5 w-2.5 animate-pulse-dot rounded-full bg-[#f59e0b]" aria-hidden />}
        </button>
      </div>
      {open && (
        <div className="fixed inset-0 top-14 z-20 animate-fade bg-rail lg:hidden">
          <Sidebar places={places} onNavigate={() => setOpen(false)} />
        </div>
      )}

      <aside className="hidden w-[248px] shrink-0 bg-rail lg:block">
        <Sidebar places={places} />
      </aside>

      <div className="flex min-h-0 min-w-0 flex-1 flex-col">
        {status.mode === "demo" && (
          <div className="shrink-0 border-b border-warn-line bg-warn-bg px-4 py-2 text-center text-[12px] text-files">
            <b>Demo mode:</b> the backend isn't running, so this uses a copy of your sample files and nothing on disk changes.
          </div>
        )}
        <SetupGate><Outlet /></SetupGate>
      </div>
    </div>
  );
}
