import { useCallback, useEffect, useMemo, useRef, useState, type DragEvent, type KeyboardEvent, type PointerEvent } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { ArrowLeft, ChevronRight, Eraser, PanelLeft, Trash2, Upload, X } from "lucide-react";
import type { FileEntry, TrashItem } from "../api/types";
import { Button, Dialog, IconButton, LoadError, Skeleton, Spinner } from "../components/ui";
import { useApi, useToast } from "../lib/context";
import { cn, errorText, nameOf, parentOf } from "../lib/format";
import { useQuery, useStored } from "../lib/query";
import { useMounted } from "../lib/scroll";
import { MoveDialog, NameDialog, NewNoteDialog } from "./files/dialogs";
import { Explorer } from "./files/Explorer";
import { FileIcon, kindOf } from "./files/FileIcon";
import { ancestors, childrenByFolder, forget, joined, relocate, unsaved, useEdits, useOpenFolders, useTabs, within } from "./files/state";
import { FileView } from "./files/FileView";
import { FolderTable, TrashTable } from "./files/tables";

const DEFAULT_FOLDER = "samples/travel";
const WIDTH = { min: 200, start: 290, max: 480 };

type DialogState =
  | { kind: "note" } | { kind: "folder" } | { kind: "rename"; entry: FileEntry } | { kind: "move"; entry: FileEntry }
  | { kind: "delete"; entry: FileEntry } | { kind: "erase"; item: TrashItem } | { kind: "save"; path: string; answer: (yes: boolean) => void }
  | null;

/** A list of everything on the left; on the right an open file, a folder or the trash. */
export function FilesPage() {
  const { api, storageVersion, storageChanged } = useApi();
  const toast = useToast();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const filePath = params.get("file");
  const showTrash = params.get("trash") === "1";
  const line = Number(params.get("line")) || null;

  const { data: entries, error, reload } = useQuery("files", () => api.files.all(), { version: storageVersion });
  const { data: trash, error: trashError, reload: reloadTrash } = useQuery("trash", () => api.files.trash(), { version: storageVersion });
  const kids = useMemo(() => (entries ? childrenByFolder(entries) : null), [entries]);
  const byPath = useMemo(() => new Map(entries?.map((e) => [e.path, e])), [entries]);
  const start = kids && !kids.has(DEFAULT_FOLDER) ? "" : DEFAULT_FOLDER; // no samples: start at the top
  const folder = params.get("folder") ?? (filePath ? parentOf(filePath) : start);

  const [tabs, setTabs] = useTabs();
  const [edits] = useEdits();
  const [, setOpen] = useOpenFolders();
  const [hidden, setHidden] = useStored("argus.files.hidden", false);
  const [dialog, setDialog] = useState<DialogState>(null);
  const [acting, setActing] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const picker = useRef<HTMLInputElement>(null);
  const mounted = useMounted();
  const close = () => setDialog(null);

  const go = useCallback((next: { folder?: string; file?: string | null; trash?: boolean }, replace = false) => {
    const p = new URLSearchParams();
    if (next.trash) p.set("trash", "1");
    else {
      p.set("folder", next.folder ?? folder);
      if (next.file) p.set("file", next.file);
    }
    setParams(p, { replace });
  }, [folder, setParams]);
  const openFile = (path: string) => go({ folder: parentOf(path), file: path });
  const openFolder = (path: string) => { reveal(path); go({ folder: path }); };
  const reveal = useCallback((path: string) => setOpen((o) => [...new Set([...o, ...ancestors(path)])]), [setOpen]);

  // Whatever you open gets a tab, and its folders open up in the list.
  useEffect(() => {
    if (!filePath) return;
    setTabs((t) => (t.includes(filePath) ? t : [...t, filePath]));
    reveal(parentOf(filePath));
  }, [filePath, reveal, setTabs]);
  const chosen = params.has("folder"); // no: you just came in, so show what's in the folder you start with
  useEffect(() => { if (kids && !filePath) reveal(chosen ? parentOf(folder) : folder); }, [kids, filePath, folder, chosen, reveal]);
  // Gone from the disk (an agent moved or deleted it): its tab goes too, unless there's unsaved text in it.
  useEffect(() => {
    if (entries) setTabs((t) => { const left = t.filter((p) => byPath.has(p) || p === filePath || unsaved(edits[p])); return left.length === t.length ? t : left; });
  }, [entries]); // only when the list is new

  useEffect(() => {
    const onKey = (e: globalThis.KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "b") { e.preventDefault(); setHidden((h) => !h); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [setHidden]);

  /** Do it, reload what's on screen, then `success`. One at a time: a double click acts once. */
  const running = useRef(false);
  async function act<T>(fn: () => Promise<T>, success: (r: T) => void) {
    if (running.current) return false;
    running.current = true;
    setActing(true);
    try {
      const r = await fn();
      storageChanged();
      success(r);
      return true;
    } catch (e) {
      toast({ title: "Not done", body: errorText(e), tone: "error" });
      return false;
    } finally {
      running.current = false;
      setActing(false);
    }
  }

  /** What's on screen may be the thing that moved, or sit inside a folder that did. */
  const here = useRef({ filePath, folder });
  here.current = { filePath, folder };
  function follow(from: string, to: string) {
    relocate(from, to);
    if (!mounted.current) return;
    const moved = (p: string) => (within(p, from) ? to + p.slice(from.length) : p);
    const { filePath: f, folder: d } = here.current;
    if ((f && within(f, from)) || within(d, from)) go({ folder: f && within(f, from) ? parentOf(moved(f)) : moved(d), file: f && moved(f) }, true);
  }

  const move = (from: string, to: string, title: string) => act(() => api.files.move(from, to), (r) => {
    follow(from, r.path);
    toast({ title, body: r.path, action: { label: "Undo", run: () => void act(() => api.files.move(r.path, from), (b) => follow(r.path, b.path)) } });
  });
  const rename = (e: FileEntry, name: string) => move(e.path, joined(parentOf(e.path), name), "Renamed");
  const moveInto = (path: string, to: string) => { setOpen((o) => [...new Set([...o, ...ancestors(to)])]); return move(path, joined(to, nameOf(path)), "Moved"); };

  const restore = (item: TrashItem, quiet = false) => act(() => api.files.restore(item.id), (r) => { if (!quiet) toast({ title: "Restored", body: r.restored }); });

  const remove = (e: FileEntry) => act(() => api.files.remove(e.path), async (r) => {
    close();
    forget(e.path);
    const { filePath: f, folder: d } = here.current;
    if (mounted.current && f && within(f, e.path)) go({ folder: parentOf(e.path) }, true);
    else if (mounted.current && within(d, e.path)) go({ folder: parentOf(e.path), file: f }, true);
    const items = await api.files.trash().catch(() => []); // only needed for the Undo button
    const rec = items.find((t) => `.trash/${t.id}` === r.trash);
    toast({ title: "Moved to trash", body: r.deleted, action: rec ? { label: "Undo", run: () => void restore(rec, true) } : undefined });
  });

  async function upload(to: string, chosen: File[]) {
    if (!chosen.length) return;
    setUploading(true);
    await act(() => api.files.upload(to, chosen), (r) => { reveal(to); toast({ title: `Uploaded ${r.length} file${r.length === 1 ? "" : "s"}`, body: r.map((x) => x.path).join(", ") }); });
    setUploading(false);
  }

  async function save(path: string, text: string) {
    // Only Word files lose something (their formatting), so only they ask first.
    if (path.endsWith(".docx") && !(await new Promise<boolean>((answer) => setDialog({ kind: "save", path, answer })))) return false;
    return act(() => api.files.write(path, text, "overwrite"), () => toast({ title: "Saved", body: "The old version is in the trash." }));
  }

  function closeTab(path: string) {
    if (unsaved(edits[path])) {
      if (path !== filePath) openFile(path);
      return toast({ title: "Not closed", body: "Save or discard your changes first." });
    }
    const i = tabs.indexOf(path), left = tabs.filter((t) => t !== path);
    setTabs(left);
    if (path === filePath) {
      const next = left[Math.min(i, left.length - 1)];
      if (next) openFile(next); else go({ folder: parentOf(path) });
    }
  }

  const hasFiles = (e: DragEvent) => e.dataTransfer.types.includes("Files"); // not a dragged piece of text
  const entryOf = (path: string): FileEntry => byPath.get(path) ?? { path, name: nameOf(path), type: "file", kind: kindOf(path), size: 0, modified: "" };
  const viewing = !!filePath || showTrash; // on a phone: the list or this, not both
  const crumbs = <Crumbs path={filePath ?? folder} onFolder={openFolder} onBack={() => go({ folder }, true)} />;

  return (
    <main className="flex min-h-0 flex-1 animate-fade">
      <Side hidden={hidden} viewing={viewing}>
        <Explorer kids={kids} error={error} file={filePath} folder={folder} trash={{ open: showTrash, count: trash?.length ?? 0 }} uploading={uploading}
          actions={{
            retry: () => void reload(), openFile, openTrash: () => go({ trash: true }), hide: () => setHidden(true),
            // A folder opens and closes here; what's on the right only changes if it was showing a folder.
            pickFolder: (path) => go({ folder: path, file: filePath }, true),
            newNote: () => setDialog({ kind: "note" }), newFolder: () => setDialog({ kind: "folder" }), upload: () => picker.current?.click(),
            drop: (to, files) => void upload(to, files), rename, moveInto: (path, to) => void moveInto(path, to),
            askMove: (entry) => setDialog({ kind: "move", entry }), remove: (entry) => setDialog({ kind: "delete", entry }),
          }} />
      </Side>
      <input ref={picker} type="file" multiple hidden accept=".md,.txt,.docx,.pdf" onChange={(e) => { void upload(folder, [...(e.target.files ?? [])]); e.target.value = ""; }} />

      <section aria-label={showTrash ? "Trash" : filePath ? "File" : "Folder"} className={cn("relative flex min-w-0 flex-1 flex-col bg-surface", !viewing && "max-nav:hidden")}
        onDragOver={(e) => { if (hasFiles(e) && !showTrash) { e.preventDefault(); setDragging(true); } }}
        onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDragging(false); }}
        onDrop={(e) => { if (!hasFiles(e) || showTrash) return; e.preventDefault(); setDragging(false); void upload(folder, [...e.dataTransfer.files]); }}>
        {(tabs.length > 0 || hidden) && (
          <div className="flex h-[42px] shrink-0 items-stretch overflow-x-auto border-b border-line bg-subtle [scrollbar-width:none]">
            {hidden && <IconButton label="Show the list (Ctrl+B)" className="mx-1.5 self-center max-nav:hidden" onClick={() => setHidden(false)}><PanelLeft size={17} /></IconButton>}
            {tabs.map((t) => <Tab key={t} path={t} active={t === filePath && !showTrash} dirty={unsaved(edits[t])} onOpen={() => openFile(t)} onClose={() => closeTab(t)} />)}
          </div>
        )}

        {showTrash ? <>
          <div className="flex shrink-0 items-center gap-1.5 px-4 py-3 nav:px-5"><IconButton label="Back to the list" className="nav:hidden" onClick={() => go({}, true)}><ArrowLeft size={18} /></IconButton><h2 className="text-[16px] font-semibold">Trash</h2></div>
          <div className="min-h-0 flex-1 overflow-y-auto"><TrashTable items={trash} error={trashError} onRetry={() => void reloadTrash()} busy={acting} onRestore={(i) => void restore(i)} onErase={(item) => setDialog({ kind: "erase", item })} /></div>
          <p className="shrink-0 border-t border-line px-5 py-1.5 text-[13px] text-muted">Agents can't see or empty the trash. Only you can.</p>
        </> : filePath ? (
          <FileView key={filePath} path={filePath} entry={byPath.get(filePath)} line={line} crumbs={crumbs} onSave={(text) => save(filePath, text)}
            onAsk={() => void navigate(`/chat?ask=${encodeURIComponent(`What does ${filePath} say?`)}`)}
            onRename={() => setDialog({ kind: "rename", entry: entryOf(filePath) })} onMove={() => setDialog({ kind: "move", entry: entryOf(filePath) })} onDelete={() => setDialog({ kind: "delete", entry: entryOf(filePath) })} />
        ) : <>
          <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 px-4 py-2.5 nav:px-5">
            {crumbs}
            <Button variant="primary" onClick={() => picker.current?.click()} disabled={uploading}>{uploading ? <Spinner className="h-3.5 w-3.5" /> : <Upload size={16} aria-hidden />}Upload files</Button>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto">
            {!kids ? (error ? <LoadError title="Couldn't load your files" error={error} onRetry={() => void reload()} /> : <div className="flex flex-col gap-3 p-5">{[1, 2, 3].map((i) => <Skeleton key={i} className="h-6" />)}</div>)
              : !kids.has(folder) ? <LoadError title="This folder isn't there any more" error={folder} onRetry={() => void reload()} />
              : <FolderTable key={folder} entries={kids.get(folder)!} onOpen={(e) => (e.type === "folder" ? openFolder(e.path) : openFile(e.path))}
                  onRename={(entry) => setDialog({ kind: "rename", entry })} onMove={(entry) => setDialog({ kind: "move", entry })} onDelete={(entry) => setDialog({ kind: "delete", entry })} />}
          </div>
          <p className="shrink-0 border-t border-line px-5 py-1.5 text-[13px] text-muted">Drop files here to upload: .md, .txt, .docx or .pdf. Nothing is ever replaced: a name that's taken is refused.</p>
        </>}

        {dragging && <div className="pointer-events-none absolute inset-2 z-10 grid animate-fade place-items-center rounded-[14px] border-2 border-dashed border-accent bg-accent-tint/90 font-semibold">Drop to upload into {folder || "storage"}</div>}
      </section>

      {/* ---------- dialogs ---------- */}
      <NewNoteDialog open={dialog?.kind === "note"} folder={folder} onClose={close}
        onCreate={(path, content) => act(() => api.files.write(path, content, "create"), (r) => { close(); toast({ title: "Created", body: r.path }); if (mounted.current) openFile(r.path); })} />

      {dialog?.kind === "folder" && <NameDialog
        open title="New folder" label="Folder name" submit="Create folder" initial=""
        hint={<>Inside <span className="font-mono">{folder || "storage"}</span></>}
        onClose={close}
        onSubmit={(name) => act(() => api.files.mkdir(joined(folder, name)), (r) => { close(); reveal(r.path); toast({ title: "Folder created", body: r.path }); })}
      />}

      {dialog?.kind === "rename" && <NameDialog
        open title={`Rename ${dialog.entry.type}`} label="New name" submit="Rename" initial={dialog.entry.name}
        hint={dialog.entry.type === "file" ? "Keep the same extension." : undefined}
        onClose={close}
        onSubmit={async (name) => { const ok = await rename(dialog.entry, name); if (ok) close(); return ok; }}
      />}

      {dialog?.kind === "move" && <MoveDialog entry={dialog.entry} onClose={close}
        folders={[{ path: "", name: "storage", depth: 0 }, ...(entries ?? []).filter((e) => e.type === "folder").map((e) => ({ path: e.path, name: e.name, depth: e.path.split("/").length }))]}
        onMove={async (dest) => { const ok = await moveInto(dialog.entry.path, dest); if (ok) close(); return ok; }} />}

      {dialog?.kind === "delete" && (
        <Dialog open onClose={close} title="Move to trash?" description={`The ${dialog.entry.type} goes to the trash. You can restore it from there.`}
          footer={<>
            <Button onClick={close}>Cancel</Button>
            <Button variant="primary" disabled={acting} onClick={() => void remove(dialog.entry)}><Trash2 size={15} aria-hidden />Move to trash</Button>
          </>}>
          <div className="flex items-center gap-2.5 rounded-lg border border-line bg-subtle px-3 py-2.5"><FileIcon entry={dialog.entry} /><span className="[overflow-wrap:anywhere]">{dialog.entry.path}</span></div>
        </Dialog>
      )}

      {dialog?.kind === "erase" && (
        <Dialog open onClose={close} title="Erase for good?" description="This can't be undone. The item is removed from the trash and from your disk."
          footer={<>
            <Button onClick={close}>Cancel</Button>
            <Button variant="danger" disabled={acting} onClick={() => void act(() => api.files.erase(dialog.item.id), () => { close(); toast({ title: "Erased", body: dialog.item.originalPath }); })}><Eraser size={15} aria-hidden />Erase</Button>
          </>}>
          <div className="rounded-lg border border-line bg-subtle px-3 py-2.5 [overflow-wrap:anywhere]">{dialog.item.originalPath}</div>
        </Dialog>
      )}

      {dialog?.kind === "save" && (
        <Dialog open onClose={() => { dialog.answer(false); close(); }} title="Replace this Word file?"
          description={<>Its formatting is replaced by simple headings and bullets. The current version of <span className="font-mono">{dialog.path}</span> goes to the trash, so you can get it back.</>}
          footer={<>
            <Button onClick={() => { dialog.answer(false); close(); }}>Cancel</Button>
            <Button variant="primary" onClick={() => { dialog.answer(true); close(); }}>Save</Button>
          </>} />
      )}
    </main>
  );
}

/** The list's column: drag its edge to resize, double-click the edge for the normal width. */
function Side({ hidden, viewing, children }: { hidden: boolean; viewing: boolean; children: React.ReactNode }) {
  const [width, setWidth] = useStored("argus.files.width", WIDTH.start);
  const [dragging, setDragging] = useState(false);
  const from = useRef({ x: 0, width: 0 });
  const set = (w: number) => setWidth(Math.round(Math.max(WIDTH.min, Math.min(WIDTH.max, w))));
  return <>
    <aside aria-label="All files" className={cn("w-full shrink-0 nav:w-(--w)", viewing && "max-nav:hidden", hidden && "nav:hidden")} style={{ "--w": `${width}px` } as React.CSSProperties}>{children}</aside>
    <div role="separator" aria-orientation="vertical" aria-label="Width of the list" aria-valuemin={WIDTH.min} aria-valuemax={WIDTH.max} aria-valuenow={width} tabIndex={0}
      onPointerDown={(e: PointerEvent<HTMLDivElement>) => { e.currentTarget.setPointerCapture(e.pointerId); from.current = { x: e.clientX, width }; setDragging(true); }}
      onPointerMove={(e) => { if (dragging) set(from.current.width + e.clientX - from.current.x); }}
      onPointerUp={() => setDragging(false)} onPointerCancel={() => setDragging(false)}
      onDoubleClick={() => set(WIDTH.start)}
      onKeyDown={(e: KeyboardEvent) => { const d = { ArrowLeft: -16, ArrowRight: 16 }[e.key]; if (d) { e.preventDefault(); set(width + d); } }}
      className={cn("group relative z-[2] -mx-1 w-[9px] shrink-0 cursor-col-resize touch-none outline-none max-nav:hidden", hidden && "nav:hidden")}>
      <span className={cn("absolute inset-y-0 left-1 w-px bg-line transition-[background-color,box-shadow] group-hover:bg-accent group-hover:shadow-[0_0_0_1px_var(--color-accent)] group-focus-visible:bg-accent group-focus-visible:shadow-[0_0_0_1px_var(--color-accent)]", dragging && "bg-accent shadow-[0_0_0_1px_var(--color-accent)]")} />
    </div>
  </>;
}

function Tab({ path, active, dirty, onOpen, onClose }: { path: string; active: boolean; dirty: boolean; onOpen: () => void; onClose: () => void }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => { if (active) ref.current?.scrollIntoView({ block: "nearest", inline: "nearest" }); }, [active]);
  return (
    <div ref={ref} onAuxClick={(e) => { if (e.button === 1) onClose(); }}
      className={cn("relative flex shrink-0 animate-fade items-center border-r border-line transition-colors", active ? "bg-surface text-ink" : "text-muted hover:text-ink")}>
      {active && <span className="absolute inset-x-0 top-0 h-0.5 bg-accent" aria-hidden />}
      <button onClick={onOpen} aria-current={active ? "true" : undefined} title={path} className="flex h-full items-center gap-2 pl-3.5 pr-1 text-[13px] focus-visible:-outline-offset-2">
        <FileIcon entry={{ type: "file", kind: kindOf(path) }} size={16} />{nameOf(path)}{dirty && <span className="h-2 w-2 rounded-full bg-gold" title="Unsaved changes" />}
      </button>
      <IconButton small label={`Close ${nameOf(path)}`} onClick={onClose} className="mr-1.5"><X size={14} /></IconButton>
    </div>
  );
}

function Crumbs({ path, onFolder, onBack }: { path: string; onFolder: (p: string) => void; onBack: () => void }) {
  const all = path ? ["", ...path.split("/").map((_, i, a) => a.slice(0, i + 1).join("/"))] : [""];
  return (
    <nav aria-label="Breadcrumb" className="flex min-w-0 flex-wrap items-center gap-0.5 text-[13px] text-muted">
      <IconButton label="Back to the list" className="nav:hidden" onClick={onBack}><ArrowLeft size={18} /></IconButton>
      {all.map((p, i) => (i === all.length - 1
        ? <h2 key={p} className="px-1 font-semibold text-ink [overflow-wrap:anywhere]">{nameOf(p) || "storage"}</h2>
        : <span key={p} className="flex items-center gap-0.5 max-nav:hidden"><button onClick={() => onFolder(p)} className="rounded-md px-1 py-0.5 hover:bg-ink/6 hover:text-ink">{nameOf(p) || "storage"}</button><ChevronRight size={13} aria-hidden /></span>))}
    </nav>
  );
}
