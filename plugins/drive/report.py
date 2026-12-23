"""Clean-up report: possible duplicates, old files and large files in the user's own Drive.

Code compares every file; the model only passes the result on (it can't reliably compare hundreds
of names and dates). Reads only file details (name, size, dates), never contents. Changes nothing.
"""
from __future__ import annotations

import re
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

if __package__:
    from . import reader
    from .gws import Gws
else:  # tests
    import reader
    from gws import Gws

PAGE, MAX_FILES, MAX_SECONDS = 1_000, 20_000, 50  # per direction: newest first, then oldest first
SHOWN, SHOWN_IN_GROUP = 5, 3  # the model retypes every line: 15 per section took it 9 minutes
LARGE = 25_000_000
MIN_SAME_SIZE = 1_000_000  # among thousands of photos, smaller files share a size by chance
# "Copy of Plan", "Plan (1).pdf", "Plan - Copy.docx" -> "plan" / "plan.pdf" / "plan.docx"
_COPY = re.compile(r"^(copy of\s+)+|\s*(\(\d+\)|- copy( \(\d+\))?)(?=(\.\w{1,5})?$)", re.I)


def scan(gws: Gws, clock: Callable[[], float] = time.monotonic) -> tuple[list[dict], bool]:
    """(the user's own files without folders, whether that is all of them). A Drive too big to list
    is read from both ends, so the oldest files are never the ones that are missed."""
    files: dict[str, dict] = {}
    complete = _walk(gws, files, "modifiedTime desc", clock) or _walk(gws, files, "modifiedTime asc", clock)
    return list(files.values()), complete


def _walk(gws: Gws, files: dict, order: str, clock: Callable[[], float]) -> bool:
    query = f"owner = 'me' and mimeType != '{reader.KINDS['folder'][0]}' and trashed = false"
    page, count, end = None, 0, clock() + MAX_SECONDS
    while True:
        answer = gws.call("drive", "search_files", query=query, pageSize=PAGE, orderBy=order,
                          pageToken=page, excludeContentSnippets=True)
        for f in answer.get("files") or []:
            if f.get("id"):
                files[f["id"]] = f  # Google may repeat a file on the next page
        count += len(answer.get("files") or [])
        page = answer.get("nextPageToken")
        if not page:
            return True
        if count >= MAX_FILES or clock() > end:
            return False


def _size(f: dict) -> int:
    """Bytes of an uploaded file. Google Docs, Sheets and Slides take no real space: 0."""
    if (f.get("mimeType") or "").startswith(reader.GOOGLE):
        return 0
    try:
        return int(f.get("fileSize") or 0)
    except ValueError:
        return 0


def _when(value) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def _mb(size: int) -> str:
    return f"{size / 1e9:.1f} GB" if size >= 1e9 else f"{size / 1e6:.1f} MB" if size >= 1e5 else f"{max(1, round(size / 1000))} KB"


def _row(f: dict) -> dict:
    row = {"name": f.get("title"), "type": reader.NAMES.get(f.get("mimeType") or "", f.get("fileExtension") or "file"),
           "changed": (f.get("modifiedTime") or "")[:10], "file_id": f.get("id"), "link": f.get("viewUrl")}
    return {**row, "size": _mb(_size(f))} if _size(f) else row


def _cut(items: list) -> dict:
    return {"count": len(items), "shown": items[:SHOWN]}


def analyse(files: list[dict], years: int = 2, now: Optional[datetime] = None) -> dict:
    now = now or datetime.now(timezone.utc)
    groups, used = [], set()

    def collect(key, why):
        found = defaultdict(list)
        for f in files:
            k = key(f)
            if k and f["id"] not in used:
                found[k].append(f)
        for same in found.values():
            if len(same) > 1:
                used.update(f["id"] for f in same)
                same.sort(key=lambda f: f.get("modifiedTime") or "", reverse=True)  # newest first
                groups.append({"why": why, "extra": sum(map(_size, same[1:])), "files": [_row(f) for f in same[:SHOWN_IN_GROUP]], "count": len(same)})

    name = lambda f: (_COPY.sub("", f.get("title") or "").strip().lower(), f.get("mimeType"))  # noqa: E731
    collect(lambda f: (*name(f), _size(f)) if _size(f) else None, "same name and same size: very likely identical")
    collect(lambda f: (f.get("mimeType"), _size(f)) if _size(f) >= MIN_SAME_SIZE else None, "different names but exactly the same size: may be identical, compare before deleting")
    collect(name, "same name: may be different versions, compare before deleting")
    groups.sort(key=lambda g: -g["extra"])
    spare = sum(g["extra"] for g in groups if "very likely" in g["why"])
    for g in groups:
        g.pop("extra")

    limit = now - timedelta(days=365 * years)
    old = []
    for f in files:
        dates = [d for d in (_when(f.get("modifiedTime")), _when(f.get("viewedByMeTime"))) if d]
        if dates and max(dates) < limit:
            old.append(f)
    old.sort(key=lambda f: f.get("modifiedTime") or "")
    large = sorted((f for f in files if _size(f) >= LARGE), key=_size, reverse=True)
    types = Counter(_row(f)["type"] for f in files)
    return {"files_checked": len(files), "total_size": _mb(sum(map(_size, files))), "most_common_types": dict(types.most_common(5)),
            "duplicates": {**_cut(groups), "groups_by_reason": dict(Counter(g["why"] for g in groups)), "could_free": _mb(spare) if spare else "nothing"},
            f"not_changed_or_opened_for_{years}_years": _cut([_row(f) for f in old]),
            f"larger_than_{LARGE // 1_000_000}_MB": _cut([_row(f) for f in large])}


def run(gws: Gws, years: int = 2, seen=None) -> dict:
    files, complete = scan(gws)
    result = {**analyse(files, years), "nothing_was_changed": True}
    if seen is not None:  # "delete the third one" must work afterwards
        shown = {r["file_id"] for part in result.values() if isinstance(part, dict)
                 for entry in part.get("shown", []) for r in entry.get("files", [entry])}
        for f in files:
            if f["id"] in shown:
                seen.add(f)
    if not complete:
        result["warning"] = f"This Drive has more files than could be checked: these are the {len(files):,} newest and oldest ones, the middle is missing"
    return result
