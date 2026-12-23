import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router";
import { Cpu, Folder, Menu, MessageSquare, Plug, Plus, Search, X } from "lucide-react";
import type { ChatSummary } from "../api/types";
import { useApi } from "../lib/context";
import { cn, formatAgo } from "../lib/format";

// ---------- chats list, shared by the sidebar and the chat screen ----------

interface ChatsState {
  chats: ChatSummary[];
  refresh: () => Promise<void>;
  newChat: () => Promise<void>;
}
const ChatsContext = createContext<ChatsState | null>(null);
export const useChats = () => useContext(ChatsContext)!;

function ChatsProvider({ children }: { children: ReactNode }) {
  const { api } = useApi();
  const navigate = useNavigate();
  const [chats, setChats] = useState<ChatSummary[]>([]);
  const refresh = useCallback(async () => setChats(await api.chat.list()), [api]);
  const newChat = useCallback(async () => {
    const c = await api.chat.create();
    await refresh();
    navigate(`/chat/${c.id}`);
  }, [api, navigate, refresh]);
  useEffect(() => { void refresh(); }, [refresh]);
  return <ChatsContext.Provider value={{ chats, refresh, newChat }}>{children}</ChatsContext.Provider>;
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
  { to: "/connections", label: "Connections", icon: Plug },
];

function Sidebar({ onNavigate }: { onNavigate?: () => void }) {
  const { status } = useApi();
  const { chats, newChat } = useChats();
  const { pathname } = useLocation();
  const live = status.mode === "live" && status.hermes === "connected";

  return (
    <div className="flex h-full flex-col gap-6 px-3.5 py-5 text-rail-text">
      <div className="flex items-center gap-2.5 px-2 text-[#e8eaee]">
        <Logo className="h-[26px] w-[26px]" />
        <span className="font-display text-[20px] font-semibold tracking-[-0.01em]">Argus</span>
      </div>

      <nav aria-label="Main" className="flex flex-col gap-0.5">
        {NAV.map(({ to, label, icon: Icon }) => (
          <NavLink
            key={to}
            to={to}
            onClick={onNavigate}
            className={({ isActive }) => cn(
              "flex h-11 items-center gap-2.5 rounded-lg px-2.5 transition-colors",
              isActive ? "bg-rail-raised text-white" : "hover:bg-rail-hover hover:text-white",
            )}
          >
            <Icon size={18} strokeWidth={1.8} aria-hidden />
            {label}
          </NavLink>
        ))}
      </nav>

      <div className="flex min-h-0 flex-1 flex-col gap-1">
        <div className="flex items-center justify-between px-2.5 pb-1">
          <span className="text-[11px] font-semibold uppercase tracking-[0.08em] text-[#9ca3af]">Recent chats</span>
          <button aria-label="New chat" onClick={() => { void newChat(); onNavigate?.(); }} className="grid h-7 w-7 place-items-center rounded-md hover:bg-rail-hover hover:text-white">
            <Plus size={16} />
          </button>
        </div>
        <div className="-mx-1 flex min-h-0 flex-col gap-0.5 overflow-y-auto px-1">
          {chats.map((c) => {
            const active = pathname === `/chat/${c.id}`;
            return (
              <NavLink
                key={c.id}
                to={`/chat/${c.id}`}
                onClick={onNavigate}
                className={cn("group rounded-lg px-2.5 py-2 text-[13px] transition-colors", active ? "bg-[#1e2128] text-white" : "hover:bg-rail-hover hover:text-white")}
              >
                <div className="truncate">{c.title}</div>
                <div className="text-[11px] text-[#9ca3af]">{formatAgo(c.updated)}</div>
              </NavLink>
            );
          })}
        </div>
      </div>

      <div className="flex flex-col gap-1.5 border-t border-rail-line px-2.5 pt-3.5 text-[12px] text-[#9ca3af]">
        <div className="flex items-center gap-2">
          <span className={cn("h-2 w-2 rounded-full", live ? "bg-ok" : "bg-[#f59e0b]")} aria-hidden />
          <span className="text-[#e8eaee]">{live ? "Hermes connected" : status.mode === "demo" ? "Demo mode" : "Hermes offline"}</span>
        </div>
        <div>{live ? status.model : status.mode === "demo" ? "Sample data, no models called" : "Start the gateway to chat"}</div>
      </div>
    </div>
  );
}

export function Shell() {
  const [open, setOpen] = useState(false);
  const { status } = useApi();
  const { pathname } = useLocation();
  useEffect(() => setOpen(false), [pathname]);

  return (
    <ChatsProvider>
      <div className="flex min-h-full flex-col lg:flex-row">
        {/* phone / tablet top bar */}
        <div className="sticky top-0 z-30 flex h-14 items-center justify-between bg-rail px-3 text-white lg:hidden">
          <div className="flex items-center gap-2 px-1"><Logo className="h-6 w-6" /><span className="font-display text-[18px] font-semibold">Argus</span></div>
          <button aria-label={open ? "Close menu" : "Open menu"} aria-expanded={open} onClick={() => setOpen((o) => !o)} className="grid h-11 w-11 place-items-center rounded-lg hover:bg-rail-hover">
            {open ? <X size={20} /> : <Menu size={20} />}
          </button>
        </div>
        {open && (
          <div className="fixed inset-0 top-14 z-20 animate-fade bg-rail lg:hidden">
            <Sidebar onNavigate={() => setOpen(false)} />
          </div>
        )}

        <aside className="sticky top-0 hidden h-screen w-[248px] shrink-0 bg-rail lg:block">
          <Sidebar />
        </aside>

        <div className="flex min-w-0 flex-1 flex-col">
          {status.mode === "demo" && (
            <div className="border-b border-warn-line bg-warn-bg px-4 py-2 text-center text-[12px] text-files">
              <b>Demo mode:</b> the backend isn't running, so this uses a copy of your sample files and nothing on disk changes.
            </div>
          )}
          <Outlet />
        </div>
      </div>
    </ChatsProvider>
  );
}
