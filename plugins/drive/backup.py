"""Copy files from storage/ to Argus/Backups in Google Drive. One file as it is, a folder as one zip.

The agent only names the path: it never sees the contents. The path is confined to the storage
folder from this profile's settings; hidden files (.trash) and links are left out.
"""
from __future__ import annotations

import mimetypes
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path, PurePath
from typing import Optional

if __package__:
    from . import layout
    from .gws import DriveError, Gws
else:  # tests
    import layout
    from gws import DriveError, Gws

MAX_BYTES, MAX_FILES, UPLOAD_SECONDS = 50_000_000, 2_000, 240


def safe_resolve(root: Path, relative: str) -> Path:
    """Same rule as file-ops/fs.py and knowledge-base/kb.py (plugins are deployed separately)."""
    root = root.resolve()
    text = (relative or "").strip().replace("\\", "/")
    if text in ("", ".", "storage", "storage/"):
        return root
    text = text.removeprefix("storage/")
    pure = PurePath(text)
    if pure.is_absolute() or pure.drive or text.startswith("/") or ":" in text:
        raise ValueError(f"'{relative}' is not a path inside storage")
    found = (root / text).resolve()
    if found != root and root not in found.parents:
        raise ValueError(f"'{relative}' points outside storage")
    return found


def plan(args: dict, root: Optional[str]) -> dict:
    if not root or not Path(root).is_dir():
        raise ValueError("backups aren't set up: the storage folder is missing from this profile's settings")
    base = Path(root).resolve()
    source = safe_resolve(base, str(args.get("path") or ""))
    parts = source.relative_to(base).parts
    if any(p.startswith(".") for p in parts):
        raise ValueError("hidden files and the trash aren't backed up")
    if not source.exists():
        raise ValueError(f"'{'/'.join(parts)}' doesn't exist in storage")
    files = [source] if source.is_file() else sorted(
        f for f in source.rglob("*") if f.is_file() and not f.is_symlink() and base in f.resolve().parents
        and not any(p.startswith(".") for p in f.relative_to(base).parts))
    size = sum(f.stat().st_size for f in files)
    if not files:
        raise ValueError("there is nothing to back up in that folder")
    if len(files) > MAX_FILES or size > MAX_BYTES:
        raise ValueError(f"too much for one backup ({len(files):,} files, {size / 1e6:.0f} MB; max {MAX_FILES:,} files, "
                         f"{MAX_BYTES // 1_000_000} MB): back up smaller folders")
    return {"source": source, "base": base, "files": files, "size": size, "path": "/".join(("storage", *parts))}


def describe(p: dict) -> str:
    size = f"{p['size'] / 1e6:.1f} MB" if p["size"] >= 1e6 else f"{max(1, round(p['size'] / 1000))} KB"
    what = size if p["source"].is_file() else f"{len(p['files'])} file(s) as one zip, {size}"
    return f"back up to your Google Drive: '{p['path'].replace(chr(39), '’')}' ({what}). The copy goes into Argus/Backups."


def run(gws: Gws, p: dict, ids_file: Path, now: Optional[datetime] = None) -> dict:
    folder = layout.find(gws, "backups", layout.load_ids(ids_file).get("backups"))
    if folder is None:
        raise DriveError("the Argus/Backups folder is missing in Drive. The user can bring it back on the Connections page")
    stamp, source = f"{now or datetime.now():%Y-%m-%d %H%M%S}", p["source"]
    with tempfile.TemporaryDirectory() as temp:
        if source.is_file():
            title, upload = f"{source.stem} {stamp}{source.suffix}", source
            mime = mimetypes.guess_type(source.name)[0] or "application/octet-stream"
        else:
            title, mime = f"{p['path'].replace('/', '-')} {stamp}.zip", "application/zip"
            upload = Path(temp) / "backup.zip"
            with zipfile.ZipFile(upload, "w", zipfile.ZIP_DEFLATED) as archive:
                for f in p["files"]:
                    archive.write(f, f.relative_to(p["base"]).as_posix())
        size = upload.stat().st_size
        item = gws.call("drive", "create_file", title=title, parentId=folder["id"], contentMimeType=mime,
                        filePath=str(upload), disableConversionToGoogleType=True, timeout=UPLOAD_SECONDS)
    if not item.get("id"):
        raise DriveError("Google didn't confirm the backup: look in Argus/Backups before trying again")
    result = {"backed_up": p["path"], "files": len(p["files"]), "to": f"Argus/Backups/{title}", "link": item.get("viewUrl"), "file_id": item["id"]}
    if str(item.get("fileSize")) != str(size):
        result["warning"] = f"Google reports {item.get('fileSize')} bytes, but {size} were sent: check the backup"
    return result
