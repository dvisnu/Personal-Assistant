import { useEffect, useRef } from "react";
import { Link } from "react-router";
import { FolderInput, MessageSquare, Pencil, Trash2 } from "lucide-react";
import type { FileContent, FileEntry } from "../../api/types";
import { Button, CopyButton, IconButton, LoadError, Notice, Skeleton } from "../../components/ui";
import { useApi } from "../../lib/context";
import { cn, formatSize, formatWhen, nameOf } from "../../lib/format";
import { setQuery, useQuery } from "../../lib/query";
import { useKeptScroll } from "../../lib/scroll";
import { kindOf } from "./FileIcon";
import { unsaved, useEdits } from "./state";

const KIND = { md: "Markdown", txt: "Text", docx: "Word", pdf: "PDF, read-only", other: "File" };

/** One open file: read it, or change its text. */
export function FileView({ path, entry, line, crumbs, onSave, onAsk, onRename, onMove, onDelete }: {
  path: string; entry?: FileEntry; line: number | null; crumbs: React.ReactNode;
  /** Resolves to true once it's written. */
  onSave: (text: string) => Promise<boolean>;
  onAsk: () => void; onRename: () => void; onMove: () => void; onDelete: () => void;
}) {
  const { api, storageVersion } = useApi();
  const { data: content, error, reload } = useQuery(`read:${path}`, () => api.files.read(path), { version: storageVersion });
  const [edits, setEdits] = useEdits();
  const edit = edits[path];
  const setText = (text: string) => setEdits((all) => ({ ...all, [path]: { ...all[path], text } }));
  const stop = () => setEdits(({ [path]: _, ...rest }) => rest);
  const current = content?.lines.join("\n");
  const changedUnderneath = !!edit && current !== undefined && current !== edit.base;
  const canSave = !!edit && edit.text !== current;
  const kind = entry?.kind ?? kindOf(path);

  async function save() {
    if (!edit || !canSave || !(await onSave(edit.text))) return;
    if (content) setQuery(`read:${path}`, { ...content, lines: edit.text.split("\n") }); // no flash of the old text
    stop();
  }

  return (
    <>
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 px-4 py-2.5 nav:px-5">
        {crumbs}
        <div className="flex flex-wrap items-center gap-2">
          {edit ? <>
            <Button variant="primary" title="Save (Ctrl+S)" disabled={!canSave} onClick={() => void save()}>Save</Button>
            <Button onClick={stop}>{unsaved(edit) ? "Discard changes" : "Cancel"}</Button>
          </> : <>
            <Button onClick={onAsk}><MessageSquare size={16} aria-hidden />Ask Argus</Button>
            {content?.editable && <Button onClick={() => setEdits((all) => ({ ...all, [path]: { text: current!, base: current! } }))}><Pencil size={15} aria-hidden />Edit</Button>}
            <CopyButton label="Copy text" size="md" disabled={!content} text={() => current ?? ""} />
            <span className="flex">
              <IconButton label="Rename" onClick={onRename} className="nav:hidden"><Pencil size={16} /></IconButton>
              <IconButton label="Move" onClick={onMove}><FolderInput size={16} /></IconButton>
              <IconButton label="Delete" danger onClick={onDelete}><Trash2 size={16} /></IconButton>
            </span>
          </>}
        </div>
      </div>
      {changedUnderneath && <Notice role="status" className="mx-4 mb-2 nav:mx-5">This file changed after you started editing. Saving replaces that version; it goes to the trash.</Notice>}

      {edit ? <Editor path={path} text={edit.text} onText={setText} onSave={() => void save()} />
        : error && !content ? <div className="flex-1"><LoadError title="Couldn't open this file" error={error} onRetry={() => void reload()} /></div>
        : !content ? <div className="flex flex-1 flex-col gap-2.5 px-5 py-3">{[70, 40, 85, 60].map((w) => <Skeleton key={w} className="h-4" />)}</div>
        : <Lines content={content} line={line} />}

      <div className="flex shrink-0 flex-wrap gap-x-4 gap-y-0.5 border-t border-line px-4 py-1.5 text-[13px] text-muted nav:px-5">
        <span>{KIND[kind]}</span>
        {entry && <><span>{formatSize(entry.size)}</span><span>Changed {formatWhen(entry.modified)}</span></>}
        {edit ? <span>Saving keeps the old version in the trash</span> : <>
          <span>Argus cites it as <span className="font-mono">{path.replace(/^samples\//, "")}:line</span></span>
          <Link className="underline underline-offset-3 hover:text-ink" to={`/knowledge?q=${encodeURIComponent(nameOf(path).replace(/\.\w+$/, "").replace(/[-_]/g, " "))}`}>Search similar</Link>
        </>}
      </div>
    </>
  );
}

function Editor({ path, text, onText, onSave }: { path: string; text: string; onText: (t: string) => void; onSave: () => void }) {
  const { ref, onScroll } = useKeptScroll<HTMLTextAreaElement>(`edit:${path}`);
  useEffect(() => ref.current?.focus({ preventScroll: true }), [ref]);
  return (
    <textarea ref={ref} onScroll={onScroll} aria-label={`Edit ${nameOf(path)}`} spellCheck={false} value={text} onChange={(e) => onText(e.target.value)}
      onKeyDown={(e) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") { e.preventDefault(); onSave(); } }}
      className="min-h-0 w-full flex-1 resize-none bg-transparent pb-8 pl-5 pr-5 pt-1.5 font-mono text-[14px] leading-[1.75] outline-none nav:pl-[54px]" />
  );
}

function Lines({ content, line }: { content: FileContent; line: number | null }) {
  const { ref, onScroll } = useKeptScroll<HTMLDivElement>(`file:${content.path}`);
  const target = useRef<HTMLDivElement>(null);
  // Bring the cited line into view inside the text, without moving anything around it.
  useEffect(() => {
    const el = target.current, box = ref.current;
    if (el && box) box.scrollTop += el.getBoundingClientRect().top - box.getBoundingClientRect().top - (box.clientHeight - el.clientHeight) / 2;
  }, [line, ref]);
  return (
    <div ref={ref} onScroll={onScroll} tabIndex={0} role="region" aria-label="Text" className="min-h-0 flex-1 overflow-y-auto overscroll-contain pb-8 pt-1.5 font-mono text-[14px] leading-[1.75] focus-visible:-outline-offset-2">
      {content.lines.map((l, i) => {
        const hit = line === i + 1;
        return (
          <div key={i} ref={hit ? target : undefined} className={cn("flex pr-5", hit && "animate-fade bg-gold/20")}>
            <span className="w-[42px] shrink-0 select-none pr-3 text-right text-muted nav:w-[54px] nav:pr-[18px]" aria-hidden>{i + 1}</span>
            <span className={cn("min-w-0 flex-1 whitespace-pre-wrap [overflow-wrap:anywhere]", /^#{1,6} /.test(l) && "font-semibold")}>{l || " "}</span>
          </div>
        );
      })}
      {!content.lines.length && <p className="pl-[42px] text-muted nav:pl-[54px]">This file is empty.</p>}
    </div>
  );
}
