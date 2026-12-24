import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { Folder } from "lucide-react";
import type { FileEntry } from "../../api/types";
import { Button, Dialog, Field, inputClass, Spinner } from "../../components/ui";
import { cn, parentOf } from "../../lib/format";
import { badName, NAME_RULE, within } from "./state";

export function NewNoteDialog({ open, folder, onClose, onCreate }: { open: boolean; folder: string; onClose: () => void; onCreate: (path: string, content: string) => Promise<boolean> }) {
  const [name, setName] = useState("");
  const [ext, setExt] = useState("md");
  const [content, setContent] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (open) { setName(""); setContent(""); setExt("md"); } }, [open]);

  const clean = name.trim().replace(/\.(md|txt|docx)$/i, "");
  const invalid = badName(clean);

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
            <Field id="note-name" label="Name" error={invalid ? NAME_RULE : null}>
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
          <Button type="submit" variant="primary" disabled={!clean || invalid || busy}>{busy && <Spinner className="h-3.5 w-3.5" />}Create</Button>
        </div>
      </form>
    </Dialog>
  );
}

export function NameDialog({ open, title, label, submit, initial, hint, onClose, onSubmit }: {
  open: boolean; title: string; label: string; submit: string; initial: string; hint?: ReactNode; onClose: () => void; onSubmit: (name: string) => Promise<boolean>;
}) {
  const [name, setName] = useState(initial);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (open) setName(initial); }, [open, initial]);
  const v = name.trim();
  const invalid = badName(v);
  return (
    <Dialog open={open} onClose={onClose} title={title}>
      <form className="flex flex-col gap-4" onSubmit={async (e) => { e.preventDefault(); if (!v || invalid || busy) return; setBusy(true); await onSubmit(v); setBusy(false); }}>
        <Field id="name-input" label={label} hint={hint} error={invalid ? NAME_RULE : null}>
          <input id="name-input" autoFocus className={inputClass} value={name} onChange={(e) => setName(e.target.value)}
            onFocus={(e) => { const dot = e.target.value.lastIndexOf("."); e.target.setSelectionRange(0, dot > 0 ? dot : e.target.value.length); }} />
        </Field>
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={!v || invalid || v === initial || busy}>{busy && <Spinner className="h-3.5 w-3.5" />}{submit}</Button>
        </div>
      </form>
    </Dialog>
  );
}

export function MoveDialog({ entry, folders, onClose, onMove }: {
  entry: FileEntry; folders: { path: string; name: string; depth: number }[]; onClose: () => void; onMove: (dest: string) => Promise<boolean>;
}) {
  const here = parentOf(entry.path);
  const [dest, setDest] = useState(here);
  const [busy, setBusy] = useState(false);
  const options = folders.filter((f) => !within(f.path, entry.path));
  return (
    <Dialog open onClose={onClose} title={`Move ${entry.name}`} description="Pick the folder to move it into."
      footer={<>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="primary" disabled={dest === here || busy} onClick={async () => { setBusy(true); await onMove(dest); setBusy(false); }}>{busy && <Spinner className="h-3.5 w-3.5" />}Move here</Button>
      </>}>
      <div role="radiogroup" aria-label="Destination folder" className="flex max-h-[320px] flex-col overflow-y-auto rounded-lg border border-line p-1">
        {options.map((f) => (
          <button key={f.path || "root"} role="radio" aria-checked={dest === f.path} onClick={() => setDest(f.path)}
            className={cn("flex h-9 items-center gap-2 rounded-md pr-2 text-left ", dest === f.path ? "bg-accent-tint font-medium" : "hover:bg-subtle")}
            style={{ paddingLeft: 8 + f.depth * 14 }}>
            <Folder size={15} className="shrink-0 text-gold" aria-hidden />{f.name}{f.path === here && <span className="ml-auto text-[13px] font-normal text-muted">current</span>}
          </button>
        ))}
      </div>
    </Dialog>
  );
}
