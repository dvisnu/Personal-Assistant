"""Pure logic for the file-ops plugin. No Hermes imports: unit-testable on its own.

The File agent organises the user's files inside ONE folder (the root, the repo's storage/).

Safety rules, enforced here in code (not in a prompt):
  1. Boundary: every path a model gives us goes through `safe_resolve` (same rule as the
     knowledge-base plugin): only ever a path INSIDE the root.
  2. Hidden items (.trash, .gitkeep, temp files) are off limits: the agent can't list, read,
     write, move or delete them, so it can't tamper with the trash.
  3. Nothing is destroyed: delete MOVES the item to .trash/<time>/<original path>, and an
     overwrite first copies the old version there. The user empties the trash.
  4. No silent replacing: write refuses an existing file unless overwrite=True, and move
     never replaces anything. (The plugin asks the user before delete/overwrite: __init__.py.)
  5. Writes are atomic: temp file + os.replace, so a crash never leaves half a file.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from datetime import datetime
from pathlib import Path, PurePath
from typing import Callable, Optional

from . import docx

TEXT_EXTENSIONS = frozenset({".md", ".txt"})
WRITABLE_EXTENSIONS = TEXT_EXTENSIONS | {".docx"}
READABLE_EXTENSIONS = TEXT_EXTENSIONS | {".docx", ".pdf"}
TRASH = ".trash"
TRASH_MANIFEST = ".item.json"  # inside each .trash/<slot>/: what was trashed, and why
MAX_WRITE_CHARS = 1_000_000
MAX_READ_BYTES = 20 * 1024 * 1024
MAX_LIST_ENTRIES = 500

Extractor = Callable[[Path], str]  # path -> plain text; raises on failure

# Windows refuses these names in any folder, with or without an extension (NUL.txt too).
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
             *(f"LPT{i}" for i in range(1, 10))}
_BAD_CHARS = re.compile(r'[<>:"|?*\x00-\x1f]')


class OutsideRootError(ValueError):
    """A path that would leave the root. Never resolved, never touched."""


# ---------------------------------------------------------------- paths

def safe_resolve(root: Path, relative: str) -> Path:
    """`relative` (as given by a model) -> an absolute path that is guaranteed inside `root`.

    Same rule as knowledge-base/kb.py (each plugin is deployed as its own folder, so it keeps
    its own copy; tests/test_file_ops.py runs the same attacks against both). Rejects absolute
    paths, drive letters, UNC/device paths, `..` escapes, and symlinks or junctions that point
    outside (resolve() follows them, then we check where they landed).
    """
    root = root.resolve()
    text = (relative or "").strip().replace("\\", "/")
    if not text or text == ".":
        return root
    pure = PurePath(text)
    if pure.is_absolute() or pure.drive or text.startswith("/") or ":" in text:
        raise OutsideRootError(f"'{relative}' is not a path inside storage: use a relative "
                               f"path like 'notes/file.md'")
    candidate = (root / text).resolve()
    if candidate != root and root not in candidate.parents:
        raise OutsideRootError(f"'{relative}' points outside storage")
    return candidate


def check_new_name(relative: str) -> None:
    """A name we are about to CREATE must be valid on Windows and not hidden."""
    for part in PurePath((relative or "").replace("\\", "/")).parts:
        if part.startswith("."):
            raise ValueError(f"'{part}': names starting with '.' are hidden/system names")
        if _BAD_CHARS.search(part):
            raise ValueError(f"'{part}': names can't contain < > : \" | ? * or control characters")
        if part != part.rstrip(". "):
            raise ValueError(f"'{part}': names can't end with a dot or a space")
        if part.split(".")[0].upper() in _RESERVED:
            raise ValueError(f"'{part}' is a reserved name on Windows")
        if len(part) > 255:
            raise ValueError(f"'{part[:40]}...' is longer than 255 characters")


def _text_of_file(path: Path) -> str:
    data = path.read_bytes()
    for encoding in ("utf-8-sig", "cp1252"):  # Windows Notepad files are often cp1252
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def numbered(text: str, first_line: int) -> str:
    return "\n".join(f"{n}: {line}" for n, line in enumerate(text.splitlines(), start=first_line))


# ---------------------------------------------------------------- the store

class FileStore:
    """All file operations of the File agent, confined to `root`."""

    def __init__(self, root: Path, document_extractor: Optional[Extractor] = None,
                 now: Callable[[], datetime] = datetime.now):
        self.root = root.resolve()
        self.extract = document_extractor
        self.now = now  # injectable so tests get predictable trash folder names

    # --- helpers

    def rel(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix() or "."

    def path(self, relative: str, *, allow_root: bool = False) -> Path:
        """safe_resolve + no hidden items (+ not the root itself, unless allowed)."""
        path = safe_resolve(self.root, relative)
        if path == self.root:
            if allow_root:
                return path
            raise ValueError("that is the storage folder itself: name a file or folder inside it")
        if any(part.startswith(".") for part in path.relative_to(self.root).parts):
            raise ValueError(f"'{relative}' is a hidden/system item: off limits")
        return path

    def _trash_slot(self) -> Path:
        """A fresh .trash/<timestamp>/ folder (one per delete/overwrite)."""
        stamp = self.now().strftime("%Y-%m-%d_%H%M%S")
        slot, n = self.root / TRASH / stamp, 1
        while slot.exists():
            n += 1
            slot = self.root / TRASH / f"{stamp}_{n}"
        return slot

    def _to_trash(self, path: Path, *, copy: bool = False) -> str:
        """Move (or copy) `path` into the trash, keeping its relative path. Returns where.

        Each slot also gets a small manifest (.item.json) saying what went in and why, so the
        user (web UI) can restore it to the right place: a folder chain alone can't tell
        "deleted folder a/b" from "deleted folder a/b/c"."""
        slot = self._trash_slot()
        target = slot / path.relative_to(self.root)
        target.parent.mkdir(parents=True, exist_ok=True)
        manifest = {"path": self.rel(path), "type": "folder" if path.is_dir() else "file",
                    "reason": "replaced" if copy else "deleted", "at": self.now().isoformat()}
        if copy:
            shutil.copy2(path, target)
        else:
            shutil.move(str(path), str(target))
        (slot / TRASH_MANIFEST).write_text(json.dumps(manifest), encoding="utf-8")
        return target.relative_to(self.root).as_posix()

    def _atomic_write(self, path: Path, write: Callable[[Path], None]) -> None:
        """Write to a hidden temp file next to `path`, then swap it in with one os.replace."""
        fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=path.suffix, dir=path.parent)
        os.close(fd)
        try:
            write(Path(tmp))
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    # --- read-only

    def list(self, folder: str = "", recursive: bool = False) -> dict:
        base = self.path(folder, allow_root=True)
        if not base.is_dir():
            raise FileNotFoundError(f"no folder '{folder}' in storage")
        items = base.rglob("*") if recursive else base.iterdir()
        entries, truncated = [], False
        for item in sorted(items):
            if any(p.startswith(".") for p in item.relative_to(self.root).parts):
                continue
            real = item.resolve()
            if real != self.root and self.root not in real.parents:  # link pointing outside
                continue
            if len(entries) >= MAX_LIST_ENTRIES:
                truncated = True
                break
            entry = {"path": self.rel(item), "type": "folder" if item.is_dir() else "file"}
            if item.is_file():
                stat = item.stat()
                entry["bytes"] = stat.st_size
                entry["modified"] = datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M")
            entries.append(entry)
        return {"folder": self.rel(base), "entries": entries, "truncated": truncated}

    def read(self, relative: str, start_line: int = 1, max_lines: int = 100) -> dict:
        path = self.path(relative)
        if not path.is_file():
            raise FileNotFoundError(f"no file '{relative}' in storage")
        suffix = path.suffix.lower()
        if suffix not in READABLE_EXTENSIONS:
            raise ValueError(f"can't read {suffix or 'extensionless'} files: only "
                             f"{', '.join(sorted(READABLE_EXTENSIONS))}")
        if path.stat().st_size > MAX_READ_BYTES:
            raise ValueError("file is larger than 20 MB")
        if suffix in TEXT_EXTENSIONS:
            text = _text_of_file(path)
        elif self.extract is not None:
            text = self.extract(path)
        elif suffix == ".docx":
            text = docx.read_text(path)
        else:
            raise ValueError("no PDF converter is installed")
        lines = text.splitlines()
        start = max(1, int(start_line))
        count = max(1, min(int(max_lines), 400))
        part = lines[start - 1:start - 1 + count]
        end = start + len(part) - 1
        return {"file": self.rel(path), "lines": f"{start}-{end}", "total_lines": len(lines),
                "next_start_line": end + 1 if end < len(lines) else None,
                "text": numbered("\n".join(part), start)}

    # --- changes

    def write(self, relative: str, content: str, mode: str = "create") -> dict:
        """mode: create (refuses an existing file), overwrite (old version -> trash first),
        append (.md/.txt only: adds to the end, nothing lost)."""
        if mode not in ("create", "overwrite", "append"):
            raise ValueError("mode must be 'create', 'overwrite' or 'append'")
        check_new_name(relative)
        path = self.path(relative)
        suffix = path.suffix.lower()
        if suffix not in WRITABLE_EXTENSIONS:
            raise ValueError(f"can only write {', '.join(sorted(WRITABLE_EXTENSIONS))} files")
        if len(content) > MAX_WRITE_CHARS:
            raise ValueError(f"content is longer than {MAX_WRITE_CHARS:,} characters")
        if not path.parent.is_dir():
            raise FileNotFoundError(f"folder '{self.rel(path.parent)}' doesn't exist: "
                                    f"create it first with fs_mkdir")
        if path.is_dir():
            raise ValueError(f"'{relative}' is a folder")
        exists = path.exists()
        result = {"file": self.rel(path), "mode": mode}

        if mode == "create" and exists:
            raise FileExistsError(f"'{self.rel(path)}' already exists: choose another name, "
                                  f"or use mode 'append' (.md/.txt) or 'overwrite'")
        if mode == "append":
            if suffix not in TEXT_EXTENSIONS:
                raise ValueError("append works for .md and .txt only")
            if not exists:
                raise FileNotFoundError(f"no file '{self.rel(path)}' to append to: use mode 'create'")
            old = _text_of_file(path)
            sep = "" if not old or old.endswith("\n") else "\n"
            self._atomic_write(path, lambda tmp: tmp.write_text(old + sep + content, encoding="utf-8"))
            result["bytes"] = path.stat().st_size
            return result
        if mode == "overwrite":
            if not exists:
                raise FileNotFoundError(f"no file '{self.rel(path)}' to overwrite: use mode 'create'")
            result["previous_version"] = self._to_trash(path, copy=True)

        if suffix == ".docx":
            self._atomic_write(path, lambda tmp: docx.write(tmp, content))
        else:
            self._atomic_write(path, lambda tmp: tmp.write_text(content, encoding="utf-8"))
        result["bytes"] = path.stat().st_size
        return result

    def mkdir(self, relative: str) -> dict:
        check_new_name(relative)
        path = self.path(relative)
        if path.exists():
            raise FileExistsError(f"'{self.rel(path)}' already exists")
        path.mkdir(parents=True)
        return {"folder": self.rel(path), "created": True}

    def move(self, source: str, destination: str) -> dict:
        """Move or rename. If `destination` is an existing folder, the item goes inside it.
        Never replaces anything, and never changes a file's extension (pdf stays pdf)."""
        src = self.path(source)
        if not src.exists():
            raise FileNotFoundError(f"no file or folder '{source}' in storage")
        dst = self.path(destination)
        if dst.is_dir() and dst != src:
            dst = dst / src.name
        check_new_name(dst.name)  # only the last part is new: parent folders must exist
        if dst == src:
            raise ValueError("source and destination are the same")
        if dst.exists() and dst.resolve() != src.resolve():  # same file + other case = rename
            raise FileExistsError(f"'{self.rel(dst)}' already exists: moving never replaces "
                                  f"files. Pick another name, or delete it first")
        if src.is_dir() and (dst == src or src in dst.parents):
            raise ValueError("can't move a folder into itself")
        if src.is_file() and src.suffix.lower() != dst.suffix.lower():
            raise ValueError(f"moving can't change the file type ({src.suffix or 'none'} -> "
                             f"{dst.suffix or 'none'}): keep the extension")
        if not dst.parent.is_dir():
            raise FileNotFoundError(f"folder '{self.rel(dst.parent)}' doesn't exist: "
                                    f"create it first with fs_mkdir")
        src.rename(dst)
        return {"moved": self.rel(src), "to": self.rel(dst)}

    def approval_request(self, tool: str, args: dict) -> Optional[tuple[str, str]]:
        """Does this tool call need the user's OK first? None, or (message, rule_key).

        Only actions that can lose data ask (user decision, Lesson 9): deleting an item that
        exists, and overwriting a file that exists. Everything the tools would refuse anyway
        (outside storage, hidden, missing) needs no prompt: the tool returns the error.
        rule_key includes the exact path, so answering "always" can only ever allowlist
        that one item, never every future delete.
        """
        try:
            if tool == "fs_delete":
                path = self.path(str(args.get("path") or ""))
                if not path.exists():
                    return None
                if path.is_dir():
                    files = sum(1 for p in path.rglob("*") if p.is_file())
                    what = f"folder '{self.rel(path)}' and the {files} file(s) in it"
                else:
                    what = f"file '{self.rel(path)}'"
                return (f"move {what} to the trash (storage/{TRASH}, recoverable)",
                        f"fs_delete:{self.rel(path)}")
            if tool == "fs_write" and args.get("mode") == "overwrite":
                path = self.path(str(args.get("file") or ""))
                if not path.is_file():
                    return None
                return (f"replace the contents of '{self.rel(path)}' (the current version is "
                        f"kept in storage/{TRASH})", f"fs_write_overwrite:{self.rel(path)}")
        except ValueError:  # outside storage / hidden / root: the tool itself refuses
            return None
        return None

    def delete(self, relative: str) -> dict:
        """Moves a file or folder (with everything in it) to the trash. Recoverable."""
        path = self.path(relative)
        if not path.exists():
            raise FileNotFoundError(f"no file or folder '{relative}' in storage")
        kind = "folder" if path.is_dir() else "file"
        files = sum(1 for p in path.rglob("*") if p.is_file()) if kind == "folder" else 1
        where = self._to_trash(path)
        return {"deleted": self.rel(path), "type": kind, "files": files, "trash": where,
                "note": "Moved to the trash, not erased: the user can restore it from there."}
