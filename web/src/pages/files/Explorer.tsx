import { useEffect, useMemo, useRef, useState, type DragEvent, type KeyboardEvent, type ReactNode } from "react";
import { AnimatePresence, motion } from "motion/react";
import { ChevronRight, ChevronsDownUp, FilePlus2, FolderInput, FolderPlus, PanelLeft, Pencil, Search, Trash2, Upload } from "lucide-react";
import type { FileEntry } from "../../api/types";
import { LoadError, IconButton, Skeleton } from "../../components/ui";
import { useToast } from "../../lib/context";
import { cn, parentOf } from "../../lib/format";
import { useKept } from "../../lib/query";
import { useKeptScroll } from "../../lib/scroll";
import { FileIcon, kindOf } from "./FileIcon";
import { badName, joined, NAME_RULE, unsaved, useEdits, useOpenFolders, within } from "./state";

const DRAGGED = "application/x-argus-path"; // our own rows, not files from the desktop
const ROOT: FileEntry = { path: "", name: "storage", type: "folder", kind: "other", size: 0, modified: "" };

function Marked({ text, find }: { text: string; find: string }): ReactNode {
  const i = find ? text.toLowerCase().indexOf(find) : -1;
  return i < 0 ? text : <>{text.slice(0, i)}<mark className="rounded-[3px] bg-gold/40 text-inherit">{text.slice(i, i + find.length)}</mark>{text.slice(i + find.length)}</>;
}

export function Explorer({ kids, error, file, folder, trash, uploading, actions }: {
  kids: Map<string, FileEntry[]> | null; error?: string;
  file: string | null; folder: string; trash: { open: boolean; count: number }; uploading: boolean;
  actions: {
    retry: () => void; openFile: (path: string) => void; pickFolder: (path: string) => void; openTrash: () => void; hide: () => void;
    newNote: () => void; newFolder: () => void; upload: () => void; drop: (folder: string, files: File[]) => void;
    rename: (e: FileEntry, name: string) => Promise<boolean>; moveInto: (path: string, folder: string) => void; askMove: (e: FileEntry) => void; remove: (e: FileEntry) => void;
  };
}) {
  const toast = useToast();
  const [open, setOpen] = useOpenFolders();
  const [edits] = useEdits();
  const [filter, setFilter] = useKept("files.filter", "");
  const [focused, setFocused] = useState<string | null>(null);
  const [renaming, setRenaming] = useState<string | null>(null);
  const [over, setOver] = useState<string | null>(null);
  const dragged = useRef<string | null>(null);
  const { ref: tree, onScroll } = useKeptScroll<HTMLDivElement>("files.tree");
  const find = filter.trim().toLowerCase();

  // With a filter: the matches, and the folders they are in.
  const wanted = useMemo(() => {
    if (!find || !kids) return null;
    const keep = new Set<string>();
    for (const list of kids.values()) for (const e of list) {
      if (!e.name.toLowerCase().includes(find)) continue;
      for (let p = e.path; !keep.has(p); p = parentOf(p)) { keep.add(p); if (!p) break; }
    }
    return keep;
  }, [find, kids]);

  const isOpen = (path: string) => !!wanted || open.includes(path);
  const inside = (path: string) => (kids?.get(path) ?? []).filter((e) => !wanted || wanted.has(e.path));
  const rows: FileEntry[] = []; // what you can see, top to bottom: the arrow keys walk along it
  (function walk(e: FileEntry) { rows.push(e); if (e.type === "folder" && isOpen(e.path)) inside(e.path).forEach(walk); })(ROOT);

  const selected = trash.open ? null : file ?? folder;
  const tabStop = [focused, selected, ""].find((p) => rows.some((r) => r.path === p));
  const rowOf = (path: string) => tree.current?.querySelector<HTMLElement>(`[data-path="${CSS.escape(path)}"]`);
  const focus = (e?: FileEntry) => { if (e) { setFocused(e.path); rowOf(e.path)?.focus(); } };

  // A file opened from somewhere else (a citation, Ctrl+K): bring its row into view.
  const loaded = !!kids;
  useEffect(() => { if (loaded && selected) rowOf(selected)?.scrollIntoView({ block: "nearest" }); }, [selected, loaded]);

  // After a rename the row is a new one: give it the focus the old one had.
  const renamed = useRef<string | null>(null);
  useEffect(() => { if (renamed.current && rowOf(renamed.current)) { focus(rows.find((r) => r.path === renamed.current)); renamed.current = null; } }, [kids]);

  const toggle = (path: string) => { if (!wanted) setOpen((o) => (o.includes(path) ? o.filter((p) => p !== path) : [...o, path])); };
  function pick(e: FileEntry) {
    setFocused(e.path);
    if (e.type === "file") return actions.openFile(e.path);
    toggle(e.path);
    actions.pickFolder(e.path);
  }

  async function rename(e: FileEntry, value: string) {
    setRenaming(null);
    const name = value.trim();
    if (!name || name === e.name) return focus(e);
    if (badName(name)) return toast({ title: "Not renamed", body: NAME_RULE, tone: "error" });
    if (e.type === "file" && kindOf(name) !== e.kind) return toast({ title: "Not renamed", body: `Keep the .${e.name.split(".").pop()} ending.`, tone: "error" });
    if (await actions.rename(e, name)) renamed.current = joined(parentOf(e.path), name);
  }

  function onKey(ev: KeyboardEvent, e: FileEntry) {
    if (ev.target !== ev.currentTarget || ev.ctrlKey || ev.metaKey || ev.altKey) return;
    const i = rows.findIndex((r) => r.path === e.path), dir = e.type === "folder";
    const act: Record<string, () => void> = {
      ArrowDown: () => focus(rows[i + 1]), ArrowUp: () => focus(rows[i - 1]), Home: () => focus(rows[0]), End: () => focus(rows.at(-1)),
      ArrowRight: () => { if (dir) isOpen(e.path) ? focus(inside(e.path)[0]) : toggle(e.path); },
      ArrowLeft: () => (dir && isOpen(e.path) && !wanted ? toggle(e.path) : focus(rows.find((r) => r.path === parentOf(e.path)))),
      Enter: () => pick(e), " ": () => pick(e),
      F2: () => { if (e.path) setRenaming(e.path); }, Delete: () => { if (e.path) actions.remove(e); },
    };
    if (act[ev.key]) { ev.preventDefault(); act[ev.key](); }
  }

  /** The folder something held above this row would go into. null = it can't go there. */
  function target(ev: DragEvent, e: FileEntry): string | null {
    const to = e.type === "folder" ? e.path : parentOf(e.path);
    if (ev.dataTransfer.types.includes("Files")) return to;
    const from = dragged.current;
    return from === null || to === parentOf(from) || within(to, from) ? null : to;
  }
  const dragProps = (e: FileEntry) => ({
    onDragOver: (ev: DragEvent) => { ev.stopPropagation(); const to = target(ev, e); setOver(to); if (to !== null) ev.preventDefault(); },
    onDrop: (ev: DragEvent) => {
      ev.stopPropagation();
      const to = target(ev, e);
      setOver(null);
      if (to === null) return;
      ev.preventDefault();
      if (ev.dataTransfer.types.includes("Files")) actions.drop(to, [...ev.dataTransfer.files]);
      else actions.moveInto(dragged.current!, to);
    },
  });

  function row(e: FileEntry, depth: number): ReactNode {
    const dir = e.type === "folder", isIt = selected === e.path, shown = dir && isOpen(e.path), list = shown ? inside(e.path) : [];
    return (
      <div key={e.path || "root"}>
        <div
          role="treeitem" aria-level={depth + 1} aria-selected={isIt} aria-expanded={dir ? shown : undefined} data-path={e.path} title={e.path || undefined}
          tabIndex={tabStop === e.path ? 0 : -1} onFocus={(ev) => { if (ev.target === ev.currentTarget) setFocused(e.path); }}
          onClick={() => { if (renaming !== e.path) pick(e); }} onKeyDown={(ev) => onKey(ev, e)}
          draggable={!!e.path && renaming !== e.path}
          onDragStart={(ev) => { dragged.current = e.path; ev.dataTransfer.setData(DRAGGED, e.path); ev.dataTransfer.effectAllowed = "move"; }}
          onDragEnd={() => { dragged.current = null; setOver(null); }}
          {...dragProps(e)}
          style={{ paddingLeft: 6 + depth * 16 }}
          className={cn("group/row relative flex h-[30px] cursor-pointer select-none items-center gap-1.5 whitespace-nowrap rounded-[7px] pr-1 transition-colors focus-visible:-outline-offset-2 max-nav:h-10",
            over === e.path && dir ? "bg-accent-tint shadow-[inset_0_0_0_2px_var(--color-accent)]" : isIt ? "bg-accent-tint font-medium text-ink" : "text-body hover:bg-ink/6")}
        >
          {dir ? <ChevronRight size={15} className={cn("shrink-0 text-muted transition-[rotate] duration-300 ease-spring", shown && "rotate-90")} aria-hidden /> : <span className="w-[15px] shrink-0" />}
          <FileIcon entry={e} open={shown} />
          {renaming === e.path ? <RenameBox name={e.name} onDone={(v) => void rename(e, v)} onCancel={() => { setRenaming(null); requestAnimationFrame(() => focus(e)); }} /> : <>
            <span className="min-w-0 flex-1 truncate"><Marked text={e.name} find={find} /></span>
            {unsaved(edits[e.path]) && <span className="mr-1.5 h-2 w-2 shrink-0 rounded-full bg-gold" title="Unsaved changes" />}
            {e.path && (
              <span className={cn("hidden shrink-0 group-focus-within/row:flex group-hover/row:flex", isIt && "[@media(hover:none)]:flex")} onClick={(ev) => ev.stopPropagation()}>
                <IconButton small tabIndex={-1} label={`Rename ${e.name}`} onClick={() => setRenaming(e.path)}><Pencil size={14} /></IconButton>
                <IconButton small tabIndex={-1} label={`Move ${e.name}`} onClick={() => actions.askMove(e)}><FolderInput size={14} /></IconButton>
                <IconButton small tabIndex={-1} label={`Delete ${e.name}`} danger onClick={() => actions.remove(e)}><Trash2 size={14} /></IconButton>
              </span>
            )}
          </>}
        </div>
        {dir && (
          <AnimatePresence initial={false}>
            {shown && (
              <motion.div role="group" className="relative overflow-hidden" initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }}
                transition={wanted ? { duration: 0 } : { type: "spring", bounce: 0, visualDuration: 0.26 }}>
                <span className="absolute inset-y-0 w-px bg-line" style={{ left: 13 + depth * 16 }} aria-hidden />
                {list.map((c) => row(c, depth + 1))}
                {!list.length && <div className="flex h-[30px] items-center text-muted" style={{ paddingLeft: 44 + depth * 16 }}>Empty</div>}
              </motion.div>
            )}
          </AnimatePresence>
        )}
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col bg-subtle">
      <div className="flex shrink-0 items-center gap-px pb-1.5 pl-4 pr-2 pt-2.5">
        <h1 className="mr-auto text-[15px] font-semibold">Files</h1>
        <IconButton label="New note" onClick={actions.newNote}><FilePlus2 size={17} /></IconButton>
        <IconButton label="New folder" onClick={actions.newFolder}><FolderPlus size={17} /></IconButton>
        <IconButton label="Upload files" disabled={uploading} onClick={actions.upload}><Upload size={17} /></IconButton>
        <IconButton label="Collapse all folders" onClick={() => { setFilter(""); setOpen([""]); }}><ChevronsDownUp size={17} /></IconButton>
        <IconButton label="Hide the list (Ctrl+B)" className="max-nav:hidden" onClick={actions.hide}><PanelLeft size={17} /></IconButton>
      </div>
      <div className="relative mx-3 mb-2 shrink-0">
        <Search size={16} className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-muted" aria-hidden />
        <input aria-label="Filter by name" placeholder="Filter by name" autoComplete="off" spellCheck={false} value={filter} onChange={(e) => setFilter(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Escape") setFilter(""); if (e.key === "ArrowDown") { e.preventDefault(); focus(rows[1] ?? rows[0]); } }}
          className="h-[34px] w-full rounded-[9px] border border-line bg-surface pl-8 pr-2.5 placeholder:text-muted focus:border-accent focus:outline-none focus:ring-3 focus:ring-accent/18" />
      </div>
      <div ref={tree} onScroll={onScroll} role="tree" aria-label="storage" className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-1.5 pb-3"
        onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setOver(null); }} {...dragProps(ROOT)}>
        {!kids ? (error ? <LoadError title="Couldn't load your files" error={error} onRetry={actions.retry} /> : <div className="flex flex-col gap-2 p-2">{[1, 2, 3, 4, 5].map((i) => <Skeleton key={i} className="h-5" />)}</div>)
          : wanted && !wanted.size ? <p className="px-3 py-6 text-center text-muted">No file or folder is called “{filter.trim()}”.</p>
          : row(ROOT, 0)}
      </div>
      <div className="shrink-0 border-t border-line p-1.5">
        <button onClick={actions.openTrash} aria-current={trash.open ? "true" : undefined} className={cn("flex h-9 w-full items-center gap-2 rounded-[7px] px-2 text-left transition-colors", trash.open ? "bg-accent-tint font-medium" : "text-body hover:bg-ink/6")}>
          <Trash2 size={16} aria-hidden />Trash{trash.count > 0 && <span className="ml-auto rounded-full bg-line px-2 text-[13px]">{trash.count}</span>}
        </button>
      </div>
    </div>
  );
}

function RenameBox({ name, onDone, onCancel }: { name: string; onDone: (v: string) => void; onCancel: () => void }) {
  const over = useRef(false); // Enter and Escape also take the focus away: only the first one counts
  const end = (f: () => void) => { if (!over.current) { over.current = true; f(); } };
  return (
    <input autoFocus aria-label={`New name for ${name}`} defaultValue={name} spellCheck={false} onClick={(e) => e.stopPropagation()}
      onFocus={(e) => { const dot = name.lastIndexOf("."); e.target.setSelectionRange(0, dot > 0 ? dot : name.length); }}
      onKeyDown={(e) => {
        e.stopPropagation();
        const v = e.currentTarget.value;
        if (e.key === "Enter") end(() => onDone(v));
        if (e.key === "Escape") end(onCancel);
      }}
      onBlur={(e) => { const v = e.target.value; end(() => onDone(v)); }}
      className="h-6 min-w-0 flex-1 rounded-[5px] border border-accent bg-surface px-1.5 font-normal outline-none" />
  );
}
