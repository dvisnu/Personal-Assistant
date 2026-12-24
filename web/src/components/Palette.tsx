import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { FileText, MessageSquare, Monitor, Moon, Plus, Search, Sparkles, Sun, type LucideIcon } from "lucide-react";
import type { AgentId } from "../api/types";
import { useApi } from "../lib/context";
import { cn, parentOf } from "../lib/format";
import { useKept, useQuery } from "../lib/query";
import { useTheme } from "../lib/theme";
import { NAV, useChats } from "./Shell";

interface Item { key: string; label: string; hint: string; also?: string; icon: LucideIcon; run: () => void }

/** Ctrl+K: type a few letters to open any screen, chat, agent or file. */
export function Palette({ open, onClose }: { open: boolean; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (open && !ref.current?.open) ref.current?.showModal();
    if (!open && ref.current?.open) ref.current.close();
  }, [open]);
  return (
    <dialog ref={ref} aria-label="Search or jump to" onClose={onClose} onClick={(e) => { if (e.target === ref.current) onClose(); }}
      className="mx-auto mb-auto mt-[12vh] w-[min(580px,calc(100vw-2rem))] overflow-hidden rounded-[17px] border border-line bg-surface p-0 text-ink shadow-2xl shadow-black/30 open:animate-rise">
      {open && <Finder onClose={onClose} />}
    </dialog>
  );
}

function Finder({ onClose }: { onClose: () => void }) {
  const { api, status: { ready }, storageVersion } = useApi(); // not ready: only the Models page is open
  const { chats, newChat } = useChats();
  const { theme, setTheme } = useTheme();
  const navigate = useNavigate();
  const [, selectAgent] = useKept<AgentId>("agents.selected", "argus");
  const [, showAgent] = useKept("agents.open", false);
  const { data: agents } = useQuery("agents", () => api.agents.list(), { once: true, on: ready });
  const { data: files } = useQuery("files", () => api.files.all(), { version: storageVersion, once: true, on: ready });
  const [text, setText] = useState("");
  const [cursor, setCursor] = useState(0);
  const list = useRef<HTMLUListElement>(null);

  const items = useMemo<Item[]>(() => [
    ...NAV.filter((n) => ready || n.to === "/models").map((n) => ({ key: n.to, label: n.label, hint: "Screen", icon: n.icon, run: () => void navigate(n.to) })),
    ...(ready ? [{ key: "new", label: "New chat", hint: "Action", icon: Plus, run: () => void newChat() }] : []),
    ...([["light", "Light colours", Sun], ["dark", "Dark colours", Moon], ["", "Same colours as Windows", Monitor]] as const)
      .filter(([id]) => id !== theme).map(([id, label, icon]) => ({ key: `theme${id}`, label, hint: "Action", also: "theme mode", icon, run: () => setTheme(id) })),
    ...(ready && agents || []).map((a) => ({ key: `agent${a.id}`, label: a.name, hint: "Agent", icon: Sparkles, run: () => { selectAgent(a.id); showAgent(true); void navigate("/agents"); } })),
    ...(ready && chats || []).map((c) => ({ key: `chat${c.id}`, label: c.title, hint: "Chat", icon: MessageSquare, run: () => void navigate(`/chat/${c.id}`) })),
    ...(ready && files || []).filter((f) => f.type === "file").map((f) => ({ key: `file${f.path}`, label: f.name, hint: parentOf(f.path) || "storage", also: "file", icon: FileText, run: () => void navigate(`/files?file=${encodeURIComponent(f.path)}`) })),
  ], [agents, chats, files, navigate, newChat, ready, selectAgent, setTheme, showAgent, theme]);

  const words = text.toLowerCase().split(/\s+/).filter(Boolean);
  const found = items
    .filter((i) => { const all = `${i.label} ${i.hint} ${i.also ?? ""}`.toLowerCase(); return words.every((w) => all.includes(w)); })
    .sort((a, b) => (words.length ? Number(b.label.toLowerCase().startsWith(words[0])) - Number(a.label.toLowerCase().startsWith(words[0])) : 0))
    .slice(0, words.length ? 40 : 14);
  const current = Math.min(cursor, Math.max(0, found.length - 1));
  useEffect(() => { list.current?.children[current]?.scrollIntoView({ block: "nearest" }); }, [current]);

  const choose = (i: Item | undefined) => { if (i) { onClose(); i.run(); } };

  return (
    <>
      <div className="flex items-center gap-3 border-b border-line px-4">
        <Search size={19} className="shrink-0 text-muted" aria-hidden />
        <input autoFocus role="combobox" aria-expanded aria-controls="found" aria-activedescendant={found[current] ? `found-${current}` : undefined} aria-label="Search" autoComplete="off" spellCheck={false}
          placeholder={ready ? "Files, chats, agents, screens" : "Finish the Models page first"} value={text} onChange={(e) => { setText(e.target.value); setCursor(0); }}
          onKeyDown={(e) => {
            const step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
            if (step && found.length) { e.preventDefault(); setCursor((current + step + found.length) % found.length); }
            if (e.key === "Enter" && !e.nativeEvent.isComposing) { e.preventDefault(); choose(found[current]); }
          }}
          className="h-[54px] min-w-0 flex-1 bg-transparent text-[17px] outline-none placeholder:text-muted" />
      </div>
      <ul ref={list} id="found" role="listbox" aria-label="Results" className="max-h-[46vh] overflow-y-auto overscroll-contain p-1.5">
        {found.map((i, n) => (
          <li key={i.key} id={`found-${n}`} role="option" aria-selected={n === current} onMouseMove={() => { if (n !== current) setCursor(n); }} onClick={() => choose(i)}
            className={cn("flex cursor-pointer items-center gap-3 rounded-[9px] px-3 py-2", n === current && "bg-accent-tint")}>
            <i.icon size={17} className="shrink-0 text-muted" aria-hidden /><span className="truncate">{i.label}</span><span className="ml-auto max-w-[45%] shrink-0 truncate text-[13px] text-muted">{i.hint}</span>
          </li>
        ))}
        {!found.length && <li role="presentation" className="px-3 py-2 text-muted">Nothing matches “{text}”.</li>}
      </ul>
    </>
  );
}
