import { FileArchive, FileText, FileType2, Folder, FolderOpen } from "lucide-react";
import type { FileEntry } from "../../api/types";
import { cn } from "../../lib/format";

const LOOK = { md: [FileText, "text-knowledge"], txt: [FileText, "text-muted"], docx: [FileType2, "text-research"], pdf: [FileArchive, "text-calendar"], other: [FileText, "text-muted"] } as const;

export function FileIcon({ entry, open, size = 17 }: { entry: Pick<FileEntry, "type" | "kind">; open?: boolean; size?: number }) {
  if (entry.type === "folder") {
    const Icon = open ? FolderOpen : Folder;
    return <Icon size={size} className="shrink-0 text-gold" aria-hidden />;
  }
  const [Icon, color] = LOOK[entry.kind];
  return <Icon size={size} className={cn("shrink-0", color)} aria-hidden />;
}

/** For a path we have no entry for (yet). */
export const kindOf = (path: string): FileEntry["kind"] => {
  const ext = path.split(".").pop()?.toLowerCase();
  return ext === "md" || ext === "txt" || ext === "docx" || ext === "pdf" ? ext : "other";
};
