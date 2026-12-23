import { useCallback, useEffect, useMemo, useRef, useState, type DragEvent, type FormEvent, type ReactNode } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import {
  ChevronRight, FileText, Folder, FolderInput, FolderPlus, MessageSquare, Pencil, RotateCcw, Trash2, Upload, X,
  FilePlus2, FileType2, FileArchive, Eraser,
} from "lucide-react";
import type { FileEntry, FolderNode, TrashItem } from "../api/types";
import { useApi, useToast } from "../lib/context";
import { cn, errorText, formatSize, formatWhen, nameOf, parentOf } from "../lib/format";
import { setQuery, useQuery } from "../lib/query";
import { useMounted } from "../lib/scroll";
import { Button, Card, Dialog, Empty, Field, LoadError, Skeleton, Spinner, inputClass } from "../components/ui";

const KIND_LABEL: Record<string, string> = { md: "Markdown", txt: "Text", docx: "Word", pdf: "PDF", other: "File" };
const WRITABLE = ["md", "txt", "docx"];

function FileIcon({ entry, className }: { entry: Pick<FileEntry, "type" | "kind">; className?: string }) {
  if (entry.type === "folder") return <Folder size={17} className={cn("text-[#c08a2e]", className)} fill="#f6d891" aria-hidden />;
  if (entry.kind === "pdf") return <FileArchive size={17} className={cn("text-danger", className)} aria-hidden />;
  if (entry.kind === "docx") return <FileType2 size={17} className={cn("text-accent", className)} aria-hidden />;
  return <FileText size={17} className={cn("text-muted", className)} aria-hidden />;
}

function flatten(node: FolderNode, depth = 0): { path: string; name: string; depth: number }[] {
  return [{ path: node.path, name: node.name, depth }, ...node.children.flatMap((c) => flatten(c, depth + 1))];
}

// Unsaved edits, by file. They stay here when you open another file or screen, until saved or cancelled.
interface Edit { text: string; base: string }
const edits = new Map<string, Edit>();
const unsaved = (e?: Edit) => !!e && e.text !== e.base;
window.addEventListener("beforeunload", (e) => { if ([...edits.values()].some(unsaved)) e.preventDefault(); });

const within = (path: string, parent: string) => path === parent || path.startsWith(`${parent}/`);

/** A file or folder got a new path: its unsaved edits go with it. */
function moveEdits(from: string, to: string) {
  for (const [p, e] of [...edits]) if (within(p, from)) { edits.delete(p); edits.set(to + p.slice(from.length), e); }
}
function dropEdits(path: string) {
  for (const p of [...edits.keys()]) if (within(p, path)) edits.delete(p);
}

const DEFAULT_FOLDER = "samples/travel";

type DialogState =
  | { kind: "note" } | { kind: "folder" } | { kind: "rename"; entry: FileEntry } | { kind: "move"; entry: FileEntry }
  | { kind: "delete"; entry: FileEntry } | { kind: "erase"; item: TrashItem } | { kind: "save"; path: string; content: string; saved: () => void }
  | null;

export function FilesPage() {
  const { api, storageVersion, storageChanged } = useApi();
  const toast = useToast();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const filePath = params.get("file");
  const { data: tree, error: treeError } = useQuery("tree", () => api.files.tree(), { version: storageVersion });
  const folders = useMemo(() => (tree ? flatten(tree) : []), [tree]);
  const start = tree && !folders.some((f) => f.path === DEFAULT_FOLDER) ? "" : DEFAULT_FOLDER; // no samples: start at the top
  const folder = params.get("folder") ?? (filePath ? parentOf(filePath) : start);
  const showTrash = params.get("trash") === "1";
  const line = Number(params.get("line")) || null;

  const list = useQuery(`list:${folder}`, () => api.files.list(folder), { version: storageVersion, keep: true, on: !!tree || !!treeError || params.has("folder") || !!filePath });
  const { data: trash, error: trashError, reload: reloadTrash } = useQuery("trash", () => api.files.trash(), { version: storageVersion });
  const [acting, setActing] = useState(false);
  const mounted = useMounted();
  const [dialog, setDialog] = useState<DialogState>(null);
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const uploadInput = useRef<HTMLInputElement>(null);

  const go = useCallback((next: { folder?: string; file?: string | null; trash?: boolean }) => {
    const p = new URLSearchParams();
    if (next.trash) p.set("trash", "1");
    else {
      p.set("folder", next.folder ?? folder);
      if (next.file) p.set("file", next.file);
    }
    setParams(p);
  }, [folder, setParams]);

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

  /** The open file may be the one that moved, or sit inside a folder that did. */
  function follow(from: string, to: string) {
    moveEdits(from, to);
    if (!mounted.current || !filePath || !within(filePath, from)) return;
    const next = to + filePath.slice(from.length);
    go({ folder: parentOf(next), file: next });
  }

  async function restore(item: TrashItem, quiet = false) {
    await act(() => api.files.restore(item.id), (r) => { if (!quiet) toast({ title: "Restored", body: r.restored }); });
  }

  async function upload(chosen: File[]) {
    if (!chosen.length) return;
    setUploading(true);
    await act(() => api.files.upload(folder, chosen), (r) => toast({ title: `Uploaded ${r.length} file${r.length === 1 ? "" : "s"}`, body: r.map((x) => x.path).join(", ") }));
    setUploading(false);
  }

  const hasFiles = (e: DragEvent) => e.dataTransfer.types.includes("Files"); // not a dragged piece of text

  function onDrop(e: DragEvent) {
    if (!hasFiles(e)) return;
    e.preventDefault();
    setDragging(false);
    void upload([...e.dataTransfer.files]);
  }

  const crumbs = folder ? folder.split("/") : [];

  return (
    <div className="flex flex-col gap-5 px-5 py-6 sm:px-7">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div className="min-w-0">
          <nav aria-label="Breadcrumb" className="flex flex-wrap items-center gap-1 font-mono text-[12px] text-muted">
            <button className="hover:text-ink hover:underline" onClick={() => go({ folder: "" })}>storage</button>
            {showTrash ? <><ChevronRight size={12} /><span>trash</span></> : crumbs.map((c, i) => (
              <span key={i} className="flex items-center gap-1">
                <ChevronRight size={12} aria-hidden />
                <button className="hover:text-ink hover:underline" onClick={() => go({ folder: crumbs.slice(0, i + 1).join("/") })}>{c}</button>
              </span>
            ))}
          </nav>
          <h1 className="font-display text-[26px] font-semibold tracking-[-0.01em]">{showTrash ? "Trash" : "Files"}</h1>
        </div>
        {!showTrash && (
          <div className="flex flex-wrap gap-2">
            <Button onClick={() => setDialog({ kind: "note" })}><FilePlus2 size={16} aria-hidden />New note</Button>
            <Button onClick={() => setDialog({ kind: "folder" })}><FolderPlus size={16} aria-hidden />New folder</Button>
            <Button variant="primary" onClick={() => uploadInput.current?.click()} disabled={uploading}>
              {uploading ? <Spinner className="h-3.5 w-3.5" /> : <Upload size={16} aria-hidden />}Upload files
            </Button>
            <input ref={uploadInput} type="file" multiple hidden accept=".md,.txt,.docx,.pdf" onChange={(e) => { void upload([...(e.target.files ?? [])]); e.target.value = ""; }} />
          </div>
        )}
      </header>

      <div className="flex flex-wrap items-start gap-5">
        {/* folder tree */}
        <Card className="w-full p-2 md:w-[220px] md:shrink-0">
          <nav aria-label="Folders" className="flex max-h-[60vh] flex-col overflow-y-auto text-[13px]">
            <div className="px-2 pb-1.5 pt-1 text-[11px] font-semibold uppercase tracking-[0.08em] text-muted">Folders</div>
            {!tree ? <div className="flex flex-col gap-2 p-2">{[1, 2, 3, 4].map((i) => <Skeleton key={i} className="h-5" />)}</div> : folders.map((f) => {
              const active = !showTrash && f.path === folder;
              return (
                <button
                  key={f.path || "root"}
                  onClick={() => go({ folder: f.path })}
                  aria-current={active ? "true" : undefined}
                  className={cn("flex h-8 items-center gap-2 rounded-md pr-2 text-left transition-colors", active ? "bg-research-tint font-semibold text-research" : "text-body hover:bg-[#eceef2]")}
                  style={{ paddingLeft: 8 + f.depth * 14 }}
                >
                  <Folder size={14} aria-hidden className="shrink-0" />
                  <span className="truncate">{f.name}</span>
                </button>
              );
            })}
            <button
              onClick={() => go({ trash: true })}
              aria-current={showTrash ? "true" : undefined}
              className={cn("mt-2 flex h-9 items-center gap-2 rounded-md border-t border-line-soft px-2 text-left", showTrash ? "bg-files-tint font-semibold text-files" : "text-body hover:bg-[#eceef2]")}
            >
              <Trash2 size={14} aria-hidden />Trash
              {!!trash?.length && <span className="ml-auto rounded-full bg-[#eceef2] px-1.5 text-[11px] font-semibold text-body">{trash.length}</span>}
            </button>
          </nav>
        </Card>

        {/* table */}
        <div className="flex min-w-0 flex-[999_1_460px] flex-col gap-3">
          {showTrash ? (
            <TrashTable items={trash} error={trashError} onRetry={() => void reloadTrash()} busy={acting} onRestore={(i) => void restore(i)} onErase={(item) => setDialog({ kind: "erase", item })} />
          ) : (
            <div
              onDragOver={(e) => { if (hasFiles(e)) { e.preventDefault(); setDragging(true); } }}
              onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDragging(false); }}
              onDrop={onDrop}
              className={cn("relative rounded-xl transition-shadow", dragging && "ring-2 ring-accent ring-offset-2 ring-offset-ground")}
            >
              {dragging && (
                <div className="pointer-events-none absolute inset-0 z-10 grid place-items-center rounded-xl bg-research-tint/90 font-semibold text-research">
                  Drop to upload into {folder || "storage"}
                </div>
              )}
              <FileTable
                entries={list.data ?? null}
                error={list.error ?? null}
                stale={list.stale}
                onRetry={() => void list.reload()}
                selected={filePath}
                onOpen={(e) => (e.type === "folder" ? go({ folder: e.path }) : go({ folder, file: e.path }))}
                onRename={(entry) => setDialog({ kind: "rename", entry })}
                onMove={(entry) => setDialog({ kind: "move", entry })}
                onDelete={(entry) => setDialog({ kind: "delete", entry })}
              />
            </div>
          )}
          {!showTrash && <div className="px-1 text-[12px] text-muted">Drag files here to upload. Allowed: .md, .txt, .docx, .pdf. Nothing is ever replaced: a name that's taken is refused.</div>}
          {showTrash && <div className="px-1 text-[12px] text-muted">Deleted items and replaced versions. Agents can't see or empty the trash: only you can.</div>}
        </div>

        {/* preview */}
        {!showTrash && filePath && (
          <Preview
            key={filePath}
            path={filePath}
            line={line}
            onClose={() => go({ folder })}
            onSave={(content, saved) => setDialog({ kind: "save", path: filePath, content, saved })}
            onAsk={() => navigate(`/chat?ask=${encodeURIComponent(`What does ${filePath} say?`)}`)}
          />
        )}
      </div>

      {/* ---------- dialogs ---------- */}
      <NewNoteDialog open={dialog?.kind === "note"} folder={folder} onClose={() => setDialog(null)}
        onCreate={(path, content) => act(() => api.files.write(path, content, "create"), (r) => { setDialog(null); toast({ title: "Created", body: r.path }); if (mounted.current) go({ folder, file: r.path }); })} />

      {dialog?.kind === "folder" && <NameDialog
        open title="New folder" label="Folder name" submit="Create folder" initial=""
        hint={<>Inside <span className="font-mono">{folder || "storage"}</span></>}
        onClose={() => setDialog(null)}
        onSubmit={(name) => act(() => api.files.mkdir(folder ? `${folder}/${name}` : name), (r) => { setDialog(null); toast({ title: "Folder created", body: r.path }); })}
      />}

      {dialog?.kind === "rename" && (
        <NameDialog
          open title={`Rename ${dialog.entry.type}`} label="New name" submit="Rename" initial={dialog.entry.name}
          hint={dialog.entry.type === "file" ? "Keep the same extension." : undefined}
          onClose={() => setDialog(null)}
          onSubmit={(name) => act(() => api.files.move(dialog.entry.path, parentOf(dialog.entry.path) ? `${parentOf(dialog.entry.path)}/${name}` : name), (r) => {
            setDialog(null);
            toast({ title: "Renamed", body: `${dialog.entry.path} → ${r.path}` });
            follow(dialog.entry.path, r.path);
          })}
        />
      )}

      {dialog?.kind === "move" && (
        <MoveDialog entry={dialog.entry} folders={folders} onClose={() => setDialog(null)}
          onMove={(dest) => act(() => api.files.move(dialog.entry.path, dest ? `${dest}/${dialog.entry.name}` : dialog.entry.name), (r) => {
            setDialog(null);
            toast({ title: "Moved", body: r.path });
            follow(dialog.entry.path, r.path);
          })} />
      )}

      {dialog?.kind === "delete" && (
        <Dialog open onClose={() => setDialog(null)} title={`Move to trash?`}
          description={<>The {dialog.entry.type} goes to <span className="font-mono">storage/.trash/</span>. You can restore it from the Trash.</>}
          footer={<>
            <Button onClick={() => setDialog(null)}>Cancel</Button>
            <Button variant="dark" disabled={acting} onClick={() => void act(() => api.files.remove(dialog.entry.path), async (r) => {
              setDialog(null);
              dropEdits(dialog.entry.path);
              if (mounted.current && filePath && within(filePath, dialog.entry.path)) go({ folder });
              const items = await api.files.trash().catch(() => []); // only needed for the Undo button
              const rec = items.find((t) => `.trash/${t.id}` === r.trash);
              toast({ title: "Moved to trash", body: r.deleted, action: rec ? { label: "Undo", run: () => void restore(rec, true) } : undefined });
            })}><Trash2 size={15} aria-hidden />Move to trash</Button>
          </>}>
          <div className="flex items-center gap-2 rounded-lg border border-line bg-subtle px-3 py-2.5">
            <FileIcon entry={dialog.entry} /><span className="break-all font-mono text-[13px]">{dialog.entry.path}</span>
          </div>
        </Dialog>
      )}

      {dialog?.kind === "erase" && (
        <Dialog open onClose={() => setDialog(null)} title="Erase for good?"
          description="This can't be undone. The item is removed from the trash and from your disk."
          footer={<>
            <Button onClick={() => setDialog(null)}>Cancel</Button>
            <Button variant="danger" disabled={acting} onClick={() => void act(() => api.files.erase(dialog.item.id), () => { setDialog(null); toast({ title: "Erased", body: dialog.item.originalPath }); })}>
              <Eraser size={15} aria-hidden />Erase
            </Button>
          </>}>
          <div className="break-all rounded-lg border border-line bg-subtle px-3 py-2.5 font-mono text-[13px]">{dialog.item.originalPath}</div>
        </Dialog>
      )}

      {dialog?.kind === "save" && (
        <Dialog open onClose={() => setDialog(null)} title="Replace this file?"
          description={<>The current version of <span className="font-mono">{dialog.path}</span> is kept in the trash, so you can get it back.{dialog.path.endsWith(".docx") && " Word formatting is replaced by simple headings and bullets."}</>}
          footer={<>
            <Button onClick={() => setDialog(null)}>Cancel</Button>
            <Button variant="dark" disabled={acting} onClick={() => void act(() => api.files.write(dialog.path, dialog.content, "overwrite"), (r) => {
              setDialog(null);
              dialog.saved();
              toast({ title: "Saved", body: r.previousVersion ? `Old version: ${r.previousVersion}` : r.path });
            })}>Save</Button>
          </>} />
      )}
    </div>
  );
}

// ---------------------------------------------------------------- file table

function FileTable({ entries, error, stale, selected, onRetry, onOpen, onRename, onMove, onDelete }: {
  entries: FileEntry[] | null; error: string | null; stale: boolean; selected: string | null; onRetry: () => void;
  onOpen: (e: FileEntry) => void; onRename: (e: FileEntry) => void; onMove: (e: FileEntry) => void; onDelete: (e: FileEntry) => void;
}) {
  return (
    <div className="overflow-x-auto rounded-xl border border-line bg-surface">
      {/* stale: still the previous folder's files, so look but don't click */}
      <table inert={stale} className={cn("w-full min-w-[560px] border-separate border-spacing-0 text-[13px] transition-opacity", stale && "opacity-60")}>
        <thead>
          <tr className="text-left text-[12px] text-muted">
            <th scope="col" className="w-[46%] border-b border-line bg-subtle px-3.5 py-2.5 font-semibold">Name</th>
            <th scope="col" className="w-[12%] border-b border-line bg-subtle px-3.5 py-2.5 font-semibold">Type</th>
            <th scope="col" className="w-[11%] border-b border-line bg-subtle px-3.5 py-2.5 font-semibold">Size</th>
            <th scope="col" className="w-[17%] border-b border-line bg-subtle px-3.5 py-2.5 font-semibold">Modified</th>
            <th scope="col" className="w-[14%] border-b border-line bg-subtle px-3.5 py-2.5"><span className="sr-only">Actions</span></th>
          </tr>
        </thead>
        <tbody>
          {error ? (
            <tr><td colSpan={5}><LoadError title="Couldn't open this folder" error={error} onRetry={onRetry} /></td></tr>
          ) : !entries ? [1, 2, 3].map((i) => (
            <tr key={i}><td colSpan={5} className="px-3.5 py-3"><Skeleton className="h-5" /></td></tr>
          )) : entries.length === 0 ? (
            <tr><td colSpan={5}><Empty icon={<Folder size={28} />} title="This folder is empty">Upload files or create a note to fill it.</Empty></td></tr>
          ) : entries.map((e) => {
            const active = e.path === selected;
            return (
              <tr key={e.path} className={cn("group transition-colors", active ? "bg-research-tint/60" : "hover:bg-subtle")}>
                <th scope="row" className="border-b border-line-soft px-2 py-1.5 text-left font-medium group-last:border-0">
                  <button onClick={() => onOpen(e)} className="flex min-h-9 w-full items-center gap-2.5 rounded-md px-1.5 text-left">
                    <FileIcon entry={e} />
                    <span className={cn("truncate", e.type === "file" ? "font-mono text-[13px]" : "font-medium")}>{e.name}</span>
                  </button>
                </th>
                <td className="border-b border-line-soft px-3.5 text-muted group-last:border-0">{e.type === "folder" ? "Folder" : KIND_LABEL[e.kind]}</td>
                <td className="whitespace-nowrap border-b border-line-soft px-3.5 text-muted group-last:border-0">{e.type === "folder" ? `${e.size} item${e.size === 1 ? "" : "s"}` : formatSize(e.size)}</td>
                <td className="whitespace-nowrap border-b border-line-soft px-3.5 text-muted group-last:border-0">{formatWhen(e.modified)}</td>
                <td className="border-b border-line-soft px-2 group-last:border-0">
                  <div className="flex justify-end row-actions gap-0.5 transition-opacity">
                    <IconButton label={`Rename ${e.name}`} onClick={() => onRename(e)}><Pencil size={15} /></IconButton>
                    <IconButton label={`Move ${e.name}`} onClick={() => onMove(e)}><FolderInput size={15} /></IconButton>
                    <IconButton label={`Delete ${e.name}`} onClick={() => onDelete(e)} danger><Trash2 size={15} /></IconButton>
                  </div>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function IconButton({ label, onClick, children, danger }: { label: string; onClick: () => void; children: ReactNode; danger?: boolean }) {
  return (
    <button aria-label={label} title={label} onClick={onClick}
      className={cn("grid h-8 w-8 place-items-center rounded-md text-muted transition-colors", danger ? "hover:bg-files-tint hover:text-danger" : "hover:bg-[#eceef2] hover:text-ink")}>
      {children}
    </button>
  );
}

// ---------------------------------------------------------------- trash

function TrashTable({ items, error, busy, onRetry, onRestore, onErase }: { items: TrashItem[] | undefined; error?: string; busy: boolean; onRetry: () => void; onRestore: (i: TrashItem) => void; onErase: (i: TrashItem) => void }) {
  return (
    <div className="overflow-x-auto rounded-xl border border-line bg-surface">
      <table className="w-full min-w-[600px] border-separate border-spacing-0 text-[13px]">
        <thead>
          <tr className="text-left text-[12px] text-muted">
            <th scope="col" className="w-[42%] border-b border-line bg-subtle px-3.5 py-2.5 font-semibold">Original path</th>
            <th scope="col" className="w-[18%] border-b border-line bg-subtle px-3.5 py-2.5 font-semibold">Why</th>
            <th scope="col" className="w-[18%] border-b border-line bg-subtle px-3.5 py-2.5 font-semibold">When</th>
            <th scope="col" className="w-[22%] border-b border-line bg-subtle px-3.5 py-2.5"><span className="sr-only">Actions</span></th>
          </tr>
        </thead>
        <tbody>
          {!items ? (
            <tr><td colSpan={4} className="px-3.5 py-3">{error ? <LoadError title="Couldn't load the trash" error={error} onRetry={onRetry} /> : <Skeleton className="h-5" />}</td></tr>
          ) : items.length === 0 ? (
            <tr><td colSpan={4}><Empty icon={<Trash2 size={28} />} title="The trash is empty">Deleted files and replaced versions show up here until you erase them.</Empty></td></tr>
          ) : items.map((t) => (
            <tr key={t.id} className="group hover:bg-subtle">
              <th scope="row" className="border-b border-line-soft px-3.5 py-2.5 text-left font-medium group-last:border-0">
                <div className="flex items-center gap-2.5">
                  {t.type === "folder" ? <Folder size={16} className="shrink-0 text-[#c08a2e]" aria-hidden /> : <FileText size={16} className="shrink-0 text-muted" aria-hidden />}
                  <span className="break-all font-mono">{t.originalPath}</span>
                </div>
              </th>
              <td className="border-b border-line-soft px-3.5 text-muted group-last:border-0">{t.reason === "replaced" ? "Older version" : "Deleted"}</td>
              <td className="border-b border-line-soft px-3.5 text-muted group-last:border-0">{formatWhen(t.deletedAt)}</td>
              <td className="border-b border-line-soft px-3 group-last:border-0">
                <div className="flex justify-end gap-1.5">
                  <Button size="sm" disabled={busy} onClick={() => onRestore(t)}><RotateCcw size={14} aria-hidden />Restore</Button>
                  <Button size="sm" variant="danger" onClick={() => onErase(t)}>Erase</Button>
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// ---------------------------------------------------------------- preview / edit

function Preview({ path, line, onClose, onSave, onAsk }: { path: string; line: number | null; onClose: () => void; onSave: (c: string, saved: () => void) => void; onAsk: () => void }) {
  const { api, storageVersion } = useApi();
  const { data: content, error, reload } = useQuery(`read:${path}`, () => api.files.read(path), { version: storageVersion });
  const [edit, setEditState] = useState(() => edits.get(path));
  const setEdit = (e: Edit | undefined) => {
    if (e) edits.set(path, e); else edits.delete(path);
    setEditState(e);
  };
  const current = content?.lines.join("\n");
  const changedUnderneath = !!edit && current !== undefined && current !== edit.base;

  // Bring the cited line into view inside the text box, without moving the page around it.
  const target = useRef<HTMLSpanElement>(null);
  const loaded = !!content;
  useEffect(() => {
    const el = target.current, box = el?.closest("pre");
    if (el && box) box.scrollTop += el.getBoundingClientRect().top - box.getBoundingClientRect().top - (box.clientHeight - el.clientHeight) / 2;
  }, [loaded, line]);

  const width = String(content?.lines.length ?? 1).length;
  return (
    <Card className="flex w-full flex-col gap-3 p-4 lg:sticky lg:top-6 lg:w-[360px] lg:shrink-0" aria-label="Preview">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <h2 className="truncate font-mono text-[13px] font-medium">{nameOf(path)}</h2>
          <div className="text-[11px] text-muted">{edit ? (unsaved(edit) ? "editing · not saved yet" : "editing") : "preview"}{content && !content.editable && " · read-only type"}</div>
        </div>
        <button aria-label="Close preview" onClick={onClose} className="-m-1 grid h-8 w-8 place-items-center rounded-md text-faint hover:bg-ground hover:text-ink"><X size={16} /></button>
      </div>

      {changedUnderneath && <div role="status" className="rounded-lg bg-warn-bg px-2.5 py-2 text-[12px] text-files">This file changed after you started editing. Saving replaces that version; it goes to the trash.</div>}
      {edit ? (
        <textarea aria-label={`Edit ${nameOf(path)}`} autoFocus value={edit.text} onChange={(e) => setEdit({ ...edit, text: e.target.value })} spellCheck={false}
          className="min-h-[320px] w-full resize-y rounded-lg border border-control bg-subtle p-3 font-mono text-[12px] leading-[1.7] focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/20" />
      ) : error ? <LoadError title="Couldn't open this file" error={error} onRetry={() => void reload()} /> : !content ? <Skeleton className="h-48" /> : (
        <pre className="max-h-[56vh] overflow-auto overscroll-contain rounded-lg bg-subtle p-3 font-mono text-[12px] leading-[1.7] text-body">
          {content.lines.map((l, i) => {
            const hit = line === i + 1;
            return (
              <span key={i} ref={hit ? target : undefined} className={cn("flex", hit && "-mx-3 bg-knowledge-tint px-3")}>
                <span className="mr-3 shrink-0 select-none text-right text-faint" style={{ width: `${width}ch` }}>{i + 1}</span>
                <span className="min-w-0 whitespace-pre-wrap [overflow-wrap:anywhere]">{l || " "}</span>
              </span>
            );
          })}
        </pre>
      )}

      <div className="flex flex-wrap gap-2">
        {edit ? (
          <>
            <Button variant="dark" disabled={edit.text === current} onClick={() => onSave(edit.text, () => {
              if (content) setQuery(`read:${path}`, { ...content, lines: edit.text.split("\n") }); // no flash of the old text
              setEdit(undefined);
            })}>Save</Button>
            <Button onClick={() => setEdit(undefined)}>{unsaved(edit) ? "Discard changes" : "Cancel"}</Button>
          </>
        ) : (
          <>
            <Button variant="dark" onClick={onAsk}><MessageSquare size={15} aria-hidden />Ask Argus about this</Button>
            {content?.editable && WRITABLE.includes(path.split(".").pop() ?? "") && <Button onClick={() => setEdit({ text: current!, base: current! })}><Pencil size={15} aria-hidden />Edit</Button>}
          </>
        )}
      </div>
      <div className="text-[12px] text-muted">{edit ? "Saving keeps the old version in the trash." : <>Argus cites it as <span className="font-mono">{path.replace(/^samples\//, "")}:line</span>. <Link className="text-accent hover:underline" to={`/knowledge?q=${encodeURIComponent(nameOf(path).replace(/\.\w+$/, "").replace(/[-_]/g, " "))}`}>Search similar</Link></>}</div>
    </Card>
  );
}

// ---------------------------------------------------------------- dialogs

function NewNoteDialog({ open, folder, onClose, onCreate }: { open: boolean; folder: string; onClose: () => void; onCreate: (path: string, content: string) => Promise<boolean> }) {
  const [name, setName] = useState("");
  const [ext, setExt] = useState("md");
  const [content, setContent] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (open) { setName(""); setContent(""); setExt("md"); } }, [open]);

  const clean = name.trim().replace(/\.(md|txt|docx)$/i, "");
  const invalid = clean.startsWith(".") || /[\\/:*?"<>|]/.test(clean);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!clean || invalid || busy) return;
    setBusy(true);
    const file = `${clean}.${ext}`;
    await onCreate(folder ? `${folder}/${file}` : file, content);
    setBusy(false);
  }

  return (
    <Dialog open={open} onClose={onClose} title="New note" description={<>In <span className="font-mono">{folder || "storage"}</span></>} width="max-w-lg">
      <form onSubmit={submit} className="flex flex-col gap-4">
        <div className="flex gap-2">
          <div className="flex-1">
            <Field id="note-name" label="Name" error={invalid ? "Names can't start with a dot or contain \\ / : * ? \" < > |" : null}>
              <input id="note-name" autoFocus className={inputClass} value={name} onChange={(e) => setName(e.target.value)} placeholder="packing-list" />
            </Field>
          </div>
          <Field id="note-type" label="Type">
            <select id="note-type" className={cn(inputClass, "w-28")} value={ext} onChange={(e) => setExt(e.target.value)}>
              <option value="md">.md</option><option value="txt">.txt</option><option value="docx">.docx</option>
            </select>
          </Field>
        </div>
        <Field id="note-body" label="Content" hint={ext === "docx" ? 'Simple formatting: "# Heading", "- bullet", "**bold**".' : undefined}>
          <textarea id="note-body" className={cn(inputClass, "h-40 resize-y py-2.5 font-mono text-[13px]")} value={content} onChange={(e) => setContent(e.target.value)} />
        </Field>
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="dark" disabled={!clean || invalid || busy}>{busy && <Spinner className="h-3.5 w-3.5" />}Create</Button>
        </div>
      </form>
    </Dialog>
  );
}

function NameDialog({ open, title, label, submit, initial, hint, onClose, onSubmit }: {
  open: boolean; title: string; label: string; submit: string; initial: string; hint?: ReactNode; onClose: () => void; onSubmit: (name: string) => Promise<boolean>;
}) {
  const [name, setName] = useState(initial);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (open) setName(initial); }, [open, initial]);
  const v = name.trim();
  const invalid = v.startsWith(".") || /[\\/:*?"<>|]/.test(v);
  return (
    <Dialog open={open} onClose={onClose} title={title}>
      <form className="flex flex-col gap-4" onSubmit={async (e) => { e.preventDefault(); if (!v || invalid || busy) return; setBusy(true); await onSubmit(v); setBusy(false); }}>
        <Field id="name-input" label={label} hint={hint} error={invalid ? "Names can't start with a dot or contain \\ / : * ? \" < > |" : null}>
          <input id="name-input" autoFocus className={inputClass} value={name} onChange={(e) => setName(e.target.value)}
            onFocus={(e) => { const dot = e.target.value.lastIndexOf("."); e.target.setSelectionRange(0, dot > 0 ? dot : e.target.value.length); }} />
        </Field>
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="dark" disabled={!v || invalid || v === initial || busy}>{busy && <Spinner className="h-3.5 w-3.5" />}{submit}</Button>
        </div>
      </form>
    </Dialog>
  );
}

function MoveDialog({ entry, folders, onClose, onMove }: {
  entry: FileEntry; folders: { path: string; name: string; depth: number }[]; onClose: () => void; onMove: (dest: string) => Promise<boolean>;
}) {
  const here = parentOf(entry.path);
  const [dest, setDest] = useState(here);
  const [busy, setBusy] = useState(false);
  const options = folders.filter((f) => !(entry.type === "folder" && (f.path === entry.path || f.path.startsWith(entry.path + "/"))));
  return (
    <Dialog open onClose={onClose} title={`Move ${entry.name}`} description="Pick the folder to move it into."
      footer={<>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="dark" disabled={dest === here || busy} onClick={async () => { setBusy(true); await onMove(dest); setBusy(false); }}>{busy && <Spinner className="h-3.5 w-3.5" />}Move here</Button>
      </>}>
      <div role="radiogroup" aria-label="Destination folder" className="flex max-h-[320px] flex-col overflow-y-auto rounded-lg border border-line p-1">
        {options.map((f) => (
          <button key={f.path || "root"} role="radio" aria-checked={dest === f.path} onClick={() => setDest(f.path)}
            className={cn("flex h-9 items-center gap-2 rounded-md pr-2 text-left text-[13px]", dest === f.path ? "bg-research-tint font-semibold text-research" : "hover:bg-subtle")}
            style={{ paddingLeft: 8 + f.depth * 14 }}>
            <Folder size={14} aria-hidden />{f.name}{f.path === here && <span className="ml-auto text-[11px] font-normal text-muted">current</span>}
          </button>
        ))}
      </div>
    </Dialog>
  );
}
