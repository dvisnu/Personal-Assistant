"""Files and trash for the web UI, on top of the File agent's FileStore (same sandbox rules).

What the UI adds that agents can't do: open the trash, restore from it, erase for good, and
upload files. Those are the user's own actions, so they live here and not in the plugin.
"""
from __future__ import annotations

import json
import re
import shutil
import sys
import zlib
from datetime import datetime
from pathlib import Path

from .config import HERMES_HOME, STORAGE, docx, fs

KINDS = {".md": "md", ".txt": "txt", ".docx": "docx", ".pdf": "pdf"}
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
SLOT = re.compile(r"^\d{4}-\d{2}-\d{2}_\d{6}(_\d+)?$")


# ---------------------------------------------------------------- document text

def _hermes_extractor():
    """Hermes's own PDF/DOCX converter, when its code can be imported here."""
    agent_dir = HERMES_HOME / "hermes-agent"
    try:
        if agent_dir.is_dir() and str(agent_dir) not in sys.path:
            sys.path.append(str(agent_dir))
        from tools.read_extract import extract_document_text  # type: ignore
        return lambda p: extract_document_text(str(p))
    except Exception:
        return None


def _pdf_text(path: Path) -> str:
    """Best-effort PDF text without extra packages: text-show operators in (de)compressed
    streams. Good for simple generated PDFs; scanned or complex PDFs need Hermes's converter."""
    data = path.read_bytes()
    chunks: list[bytes] = []
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", data, re.S):
        raw = m.group(1)
        try:
            raw = zlib.decompress(raw)
        except zlib.error:
            pass
        chunks.append(raw)
    lines: list[str] = []
    for c in chunks:
        for op in re.finditer(rb"\[(.*?)\]\s*TJ|\((.*?)(?<!\\)\)\s*Tj|(T\*|Td|TD|ET)", c, re.S):
            if op.group(3):
                lines.append("\n")
                continue
            parts = re.findall(rb"\((.*?)(?<!\\)\)", op.group(1)) if op.group(1) is not None else [op.group(2)]
            for p in parts:
                lines.append(p.replace(rb"\(", b"(").replace(rb"\)", b")").replace(rb"\\", b"\\").decode("latin-1"))
    text = re.sub(r"\n{3,}", "\n\n", "".join(lines)).strip()
    if not text:
        raise ValueError("no text found in this PDF (it may be scanned): Hermes's converter is needed")
    return text


_HERMES = _hermes_extractor()


def document_text(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in (".md", ".txt"):
        return fs._text_of_file(path)
    if _HERMES is not None:
        try:
            return _HERMES(path)
        except Exception:
            pass
    if suffix == ".docx":
        return docx.read_text(path)
    if suffix == ".pdf":
        return _pdf_text(path)
    raise ValueError(f"can't read {suffix or 'extensionless'} files")


# ---------------------------------------------------------------- store

class Storage:
    def __init__(self, root: Path = STORAGE):
        self.root = root.resolve()
        self.root.mkdir(exist_ok=True)
        self.store = fs.FileStore(self.root, document_text)

    # --- listing

    def _visible(self, p: Path) -> bool:
        rel = p.relative_to(self.root)
        if any(part.startswith(".") for part in rel.parts):
            return False
        real = p.resolve()
        return real == self.root or self.root in real.parents

    def entry(self, p: Path) -> dict:
        st = p.stat()
        is_dir = p.is_dir()
        return {
            "path": p.relative_to(self.root).as_posix(),
            "name": p.name,
            "type": "folder" if is_dir else "file",
            "kind": "other" if is_dir else KINDS.get(p.suffix.lower(), "other"),
            "size": sum(1 for c in p.iterdir() if self._visible(c)) if is_dir else st.st_size,
            "modified": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
        }

    def all(self) -> list[dict]:
        """Every file and folder, for the explorer and the search box. A folder comes before what's in it."""
        out: list[dict] = []

        def walk(folder: Path) -> None:
            kids = [c for c in folder.iterdir() if self._visible(c)]
            for c in sorted(kids, key=lambda c: (not c.is_dir(), c.name.lower())):
                out.append(self.entry(c))
                if c.is_dir() and c.resolve().parent == folder.resolve():  # not into a link: it could lead in circles
                    walk(c)

        walk(self.root)
        return out

    def list(self, folder: str) -> list[dict]:
        base = self.store.path(folder, allow_root=True)
        if not base.is_dir():
            raise FileNotFoundError(f"no folder '{folder}' in storage")
        items = [c for c in base.iterdir() if self._visible(c)]
        items.sort(key=lambda c: (not c.is_dir(), c.name.lower()))
        return [self.entry(c) for c in items[: fs.MAX_LIST_ENTRIES]]

    def read(self, relative: str) -> dict:
        path = self.store.path(relative)
        if not path.is_file():
            raise FileNotFoundError(f"no file '{relative}' in storage")
        if path.suffix.lower() not in fs.READABLE_EXTENSIONS:
            raise ValueError(f"can't preview {path.suffix or 'extensionless'} files")
        if path.stat().st_size > fs.MAX_READ_BYTES:
            raise ValueError("file is larger than 20 MB")
        return {"path": path.relative_to(self.root).as_posix(),
                "lines": document_text(path).splitlines(),
                "editable": path.suffix.lower() in fs.WRITABLE_EXTENSIONS}

    # --- changes (the plugin's own rules: no replacing, trash on delete/overwrite)

    def write(self, relative: str, content: str, mode: str) -> dict:
        if mode not in ("create", "overwrite"):
            raise ValueError("mode must be 'create' or 'overwrite'")
        r = self.store.write(relative, content, mode)
        out = {"path": r["file"]}
        if r.get("previous_version"):
            out["previousVersion"] = r["previous_version"]
        return out

    def mkdir(self, relative: str) -> dict:
        return {"path": self.store.mkdir(relative)["folder"]}

    def move(self, source: str, destination: str) -> dict:
        dst = self.store.path(destination)
        if dst.exists():  # the UI always names the full new path: never "into a folder"
            raise FileExistsError(f"'{destination}' already exists: moving never replaces anything")
        return {"path": self.store.move(source, destination)["to"]}

    def delete(self, relative: str) -> dict:
        r = self.store.delete(relative)
        return {"deleted": r["deleted"], "trash": r["trash"]}

    def upload(self, folder: str, files: list[tuple[str, bytes]]) -> list[dict]:
        base = self.store.path(folder, allow_root=True)
        if not base.is_dir():
            raise FileNotFoundError(f"no folder '{folder}' in storage")
        targets = []
        for name, data in files:  # check everything first: all or nothing
            name = Path(name.replace("\\", "/")).name
            rel = f"{folder}/{name}" if folder else name
            fs.check_new_name(rel)
            path = self.store.path(rel)
            if path.suffix.lower() not in fs.READABLE_EXTENSIONS:
                raise ValueError(f"{name}: only .md, .txt, .docx and .pdf files can be uploaded")
            if len(data) > MAX_UPLOAD_BYTES:
                raise ValueError(f"{name}: larger than 20 MB")
            if path.exists() or any(t[0] == path for t in targets):
                raise FileExistsError(f"{name} already exists here: rename one of them first")
            targets.append((path, data))
        for path, data in targets:
            self.store._atomic_write(path, lambda tmp, d=data: tmp.write_bytes(d))
        return [self.entry(p) for p, _ in targets]

    # --- trash (user only: agents can't see .trash)

    @property
    def trash_dir(self) -> Path:
        return self.root / fs.TRASH

    def _slot(self, slot_id: str) -> Path:
        if not SLOT.match(slot_id or ""):
            raise ValueError("not a trash item")
        slot = self.trash_dir / slot_id
        if not slot.is_dir():
            raise FileNotFoundError("that item isn't in the trash any more")
        return slot

    def _describe(self, slot: Path) -> dict | None:
        manifest = slot / fs.TRASH_MANIFEST
        if manifest.is_file():
            m = json.loads(manifest.read_text(encoding="utf-8"))
            item = slot / m["path"]
            if not item.exists():
                return None
            return {"path": m["path"], "type": m["type"], "reason": m["reason"], "at": m.get("at"), "item": item}
        # older slots (before manifests): follow the single chain of folders down to the item
        cur = slot
        while True:
            kids = [c for c in cur.iterdir() if c.name != fs.TRASH_MANIFEST]
            if len(kids) != 1:
                break
            cur = kids[0]
            if cur.is_file():
                break
        if cur == slot:
            return None
        return {"path": cur.relative_to(slot).as_posix(), "type": "file" if cur.is_file() else "folder",
                "reason": "deleted", "at": None, "item": cur}

    def trash(self) -> list[dict]:
        if not self.trash_dir.is_dir():
            return []
        out = []
        for slot in sorted(self.trash_dir.iterdir(), reverse=True):
            if not slot.is_dir() or not SLOT.match(slot.name):
                continue
            d = self._describe(slot)
            if not d:
                continue
            item: Path = d["item"]
            when = d["at"] or datetime.strptime(slot.name[:17], "%Y-%m-%d_%H%M%S").isoformat()
            size = item.stat().st_size if item.is_file() else sum(1 for p in item.rglob("*") if p.is_file())
            out.append({"id": slot.name, "originalPath": d["path"], "type": d["type"], "reason": d["reason"],
                        "deletedAt": when, "size": size})
        return out

    def restore(self, slot_id: str) -> dict:
        slot = self._slot(slot_id)
        d = self._describe(slot)
        if not d:
            raise FileNotFoundError("that trash item is empty")
        dest = self.store.path(d["path"])
        if dest.exists():
            raise FileExistsError(f"{d['path']} exists again: rename or move it first, then restore")
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(d["item"]), str(dest))
        shutil.rmtree(slot)
        return {"restored": d["path"]}

    def erase(self, slot_id: str) -> None:
        slot = self._slot(slot_id)
        if self.trash_dir.resolve() not in slot.resolve().parents:
            raise ValueError("not a trash item")
        shutil.rmtree(slot)
