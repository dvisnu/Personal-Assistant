import type { FileEntry } from "../../api/types";
import { parentOf } from "../../lib/format";
import { peek, setQuery, useKept } from "../../lib/query";

// What you were doing in Files: open tabs, open folders, unsaved text. It lives above the page, so
// another screen, another file or a rename doesn't lose it.

export interface Edit { text: string; base: string }
type Edits = Record<string, Edit>;

export const unsaved = (e?: Edit) => !!e && e.text !== e.base;
export const within = (path: string, parent: string) => path === parent || path.startsWith(`${parent}/`);
export const joined = (folder: string, name: string) => (folder ? `${folder}/${name}` : name);

const NO_EDITS: Edits = {}, NO_TABS: string[] = [], ROOT = [""];
export const useEdits = () => useKept<Edits>("files.edits", NO_EDITS);
export const useTabs = () => useKept<string[]>("files.tabs", NO_TABS);
export const useOpenFolders = () => useKept<string[]>("files.open", ROOT);

window.addEventListener("beforeunload", (e) => { if (Object.values(peek<Edits>("files.edits") ?? {}).some(unsaved)) e.preventDefault(); });

/** null = drop it. */
function rewrite(change: (path: string) => string | null) {
  const list = (key: string) => {
    const old = peek<string[]>(key);
    if (old) setQuery(key, [...new Set(old.map(change).filter((p) => p !== null))]);
  };
  list("files.tabs");
  list("files.open");
  const edits = peek<Edits>("files.edits");
  if (edits) setQuery("files.edits", Object.fromEntries(Object.entries(edits).flatMap(([p, e]) => { const to = change(p); return to === null ? [] : [[to, e]]; })));
}

/** A file or folder got a new path: its tab, its unsaved text and its open folders go with it. */
export const relocate = (from: string, to: string) => rewrite((p) => (within(p, from) ? to + p.slice(from.length) : p));
export const forget = (path: string) => rewrite((p) => (within(p, path) ? null : p));

/** The folder and every folder around it. */
export const ancestors = (folder: string): string[] => (folder ? [...ancestors(parentOf(folder)), folder] : [""]);

/** folder -> what's in it, in the server's order. */
export function childrenByFolder(entries: FileEntry[]): Map<string, FileEntry[]> {
  const kids = new Map<string, FileEntry[]>([["", []]]);
  for (const e of entries) {
    if (e.type === "folder") kids.set(e.path, []);
    kids.get(parentOf(e.path))?.push(e);
  }
  return kids;
}

const BAD = /[\\/:*?"<>|]/;
export const NAME_RULE = "Names can't start with a dot or contain \\ / : * ? \" < > |";
export const badName = (n: string) => n.startsWith(".") || BAD.test(n);
