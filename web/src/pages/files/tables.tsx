import { Folder, FolderInput, Pencil, RotateCcw, Trash2 } from "lucide-react";
import type { FileEntry, TrashItem } from "../../api/types";
import { Button, Empty, IconButton, LoadError, Skeleton } from "../../components/ui";
import { cn, formatSize, formatWhen } from "../../lib/format";
import { FileIcon, kindOf } from "./FileIcon";

const head = "sticky top-0 z-[1] border-b border-line bg-surface px-3 py-2 font-medium first:pl-5";
const cell = "border-b border-line px-3 text-muted";
const wide = "max-sm:hidden";

export function FolderTable({ entries, onOpen, onRename, onMove, onDelete }: {
  entries: FileEntry[]; onOpen: (e: FileEntry) => void; onRename: (e: FileEntry) => void; onMove: (e: FileEntry) => void; onDelete: (e: FileEntry) => void;
}) {
  if (!entries.length) return <Empty icon={<Folder size={28} />} title="This folder is empty">Drop files here, or create a note.</Empty>;
  return (
    <table className="w-full animate-fade border-separate border-spacing-0">
      <thead><tr className="text-left text-[13px] text-muted">
        <th scope="col" className={head}>Name</th><th scope="col" className={cn(head, wide, "w-[110px]")}>Size</th><th scope="col" className={cn(head, wide, "w-[170px]")}>Modified</th>
        <th scope="col" className={cn(head, "w-[120px]")}><span className="sr-only">Actions</span></th>
      </tr></thead>
      <tbody>
        {entries.map((e) => (
          <tr key={e.path} className="reveal transition-colors hover:bg-subtle">
            <th scope="row" className="border-b border-line pl-5 pr-3 text-left font-medium">
              <button onClick={() => onOpen(e)} className="flex min-h-11 w-full items-center gap-2.5 text-left [overflow-wrap:anywhere]"><FileIcon entry={e} />{e.name}</button>
            </th>
            <td className={cn(cell, wide, "whitespace-nowrap")}>{e.type === "folder" ? `${e.size} item${e.size === 1 ? "" : "s"}` : formatSize(e.size)}</td>
            <td className={cn(cell, wide, "whitespace-nowrap")}>{formatWhen(e.modified)}</td>
            <td className={cell}>
              <div className="row-actions flex justify-end transition-opacity">
                <IconButton label={`Rename ${e.name}`} onClick={() => onRename(e)}><Pencil size={16} /></IconButton>
                <IconButton label={`Move ${e.name}`} onClick={() => onMove(e)}><FolderInput size={16} /></IconButton>
                <IconButton label={`Delete ${e.name}`} danger onClick={() => onDelete(e)}><Trash2 size={16} /></IconButton>
              </div>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function TrashTable({ items, error, busy, onRetry, onRestore, onErase }: {
  items: TrashItem[] | undefined; error?: string; busy: boolean; onRetry: () => void; onRestore: (i: TrashItem) => void; onErase: (i: TrashItem) => void;
}) {
  if (!items) return error ? <LoadError title="Couldn't load the trash" error={error} onRetry={onRetry} /> : <div className="p-5"><Skeleton className="h-5" /></div>;
  if (!items.length) return <Empty icon={<Trash2 size={28} />} title="The trash is empty">Deleted files and replaced versions wait here until you erase them.</Empty>;
  return (
    <table className="w-full animate-fade border-separate border-spacing-0">
      <thead><tr className="text-left text-[13px] text-muted">
        <th scope="col" className={head}>Where it was</th><th scope="col" className={cn(head, wide, "w-[120px]")}>Why</th><th scope="col" className={cn(head, wide, "w-[160px]")}>When</th>
        <th scope="col" className={head}><span className="sr-only">Actions</span></th>
      </tr></thead>
      <tbody>
        {items.map((t) => (
          <tr key={t.id} className="transition-colors hover:bg-subtle">
            <th scope="row" className="border-b border-line py-2 pl-5 pr-3 text-left font-medium">
              <div className="flex items-center gap-2.5 [overflow-wrap:anywhere]"><FileIcon entry={{ type: t.type, kind: kindOf(t.originalPath) }} />{t.originalPath}</div>
            </th>
            <td className={cn(cell, wide)}>{t.reason === "replaced" ? "Older version" : "Deleted"}</td>
            <td className={cn(cell, wide, "whitespace-nowrap")}>{formatWhen(t.deletedAt)}</td>
            <td className={cell}>
              <div className="flex justify-end gap-1.5">
                <Button size="sm" disabled={busy} onClick={() => onRestore(t)}><RotateCcw size={14} aria-hidden />Restore</Button>
                <Button size="sm" variant="danger" onClick={() => onErase(t)}>Erase</Button>
              </div>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
