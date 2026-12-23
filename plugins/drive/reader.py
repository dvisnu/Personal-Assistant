"""Find and read files in Google Drive (read-only). Pure logic over gws.py: testable on its own.

The model never writes a Drive query. It gives words, a kind and a period; the query is built here,
with every value quoted, so text from a document can't change what is searched.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

if __package__:
    from .gws import DriveError, Gws, quote
else:  # tests
    from gws import DriveError, Gws, quote

GOOGLE = "application/vnd.google-apps."
OFFICE = "application/vnd.openxmlformats-officedocument."
# kind the model may ask for -> MIME types
KINDS = {
    "document": [GOOGLE + "document", OFFICE + "wordprocessingml.document", "application/msword"],
    "spreadsheet": [GOOGLE + "spreadsheet", OFFICE + "spreadsheetml.sheet"],
    "presentation": [GOOGLE + "presentation", OFFICE + "presentationml.presentation"],
    "pdf": ["application/pdf"],
    "folder": [GOOGLE + "folder"],
}
NAMES = {GOOGLE + "document": "Google Doc", GOOGLE + "spreadsheet": "Google Sheet", GOOGLE + "presentation": "Google Slides",
         GOOGLE + "folder": "folder", GOOGLE + "form": "Google Form", GOOGLE + "shortcut": "shortcut",
         OFFICE + "wordprocessingml.document": "Word", OFFICE + "spreadsheetml.sheet": "Excel",
         OFFICE + "presentationml.presentation": "PowerPoint", "application/pdf": "PDF"}
MAX_WORDS, MAX_RESULTS, MAX_CHARS, SNIPPET = 6, 25, 12_000, 300


def build_query(words: str = "", kind: str = "", days: Optional[int] = None, folder_id: str = "",
                now: Optional[datetime] = None, inside: str = "") -> str:
    parts = []
    for word in words.split()[:MAX_WORDS]:
        parts.append(f"(title contains {quote(word)} or fullText contains {quote(word)})")
    if kind:
        if kind not in KINDS:
            raise ValueError(f"unknown kind '{kind}'; use one of: {', '.join(KINDS)}")
        parts.append("(" + " or ".join(f"mimeType = {quote(m)}" for m in KINDS[kind]) + ")")
    if days is not None:
        days = int(days)
        if not 1 <= days <= 3650:
            raise ValueError("days must be between 1 and 3650")
        # Whole days: page 2 must send exactly the same query as page 1, or Google refuses it.
        since = (now or datetime.now(timezone.utc)) - timedelta(days=days)
        parts.append(f"modifiedTime > {quote(since.strftime('%Y-%m-%dT00:00:00Z'))}")
    if folder_id:
        parts.append(f"parentId = {quote(folder_id)}")
    if inside:  # in this folder or any folder below it
        parts.append(f"{quote(inside)} in ancestors")
    if kind != "folder" and not folder_id:
        parts.append(f"mimeType != {quote(KINDS['folder'][0])}")
    return " and ".join(parts + ["trashed = false"])


def describe(tool: str, args: dict) -> str:
    """The first step in words, for the permission prompt. One line, limited length."""
    def short(value) -> str:
        return " ".join(str(value or "").split()).replace('"', "'")[:80]
    if tool == "drive_read":
        return "open one file" + (f" (\"{short(args['name'])}\")" if args.get("name") else "")
    what = f"search for \"{short(args.get('words'))}\"" if args.get("words") else "list files"
    if args.get("folder"):
        what += f" in the Argus folders ({short(args['folder'])})"
    if args.get("kind"):
        what += f", {short(args['kind'])} files only"
    return what + (f", changed in the last {short(args['days'])} days" if args.get("days") else "")


def _item(f: dict) -> dict:
    mime = f.get("mimeType") or ""
    item = {"file_id": f.get("id"), "name": f.get("title"), "type": NAMES.get(mime, mime or "unknown"),
            "modified": (f.get("modifiedTime") or "")[:10], "link": f.get("viewUrl"), "owner": f.get("owner")}
    snippet = " ".join((f.get("contentSnippet") or "").split())[:SNIPPET]
    return {k: v for k, v in {**item, "snippet": snippet}.items() if v}


def search(gws: Gws, words: str = "", kind: str = "", days: Optional[int] = None, folder_id: str = "",
           limit: int = 10, page: str = "", inside: str = "", seen=None) -> dict:
    query = build_query(words, kind, days, folder_id, inside=inside)
    answer = gws.call("drive", "search_files", query=query, pageSize=max(1, min(int(limit), MAX_RESULTS)),
                      orderBy=None if words.strip() else "modifiedTime desc", pageToken=page or None,
                      excludeContentSnippets=not words.strip())  # a plain list needs no text from the files
    files = [_item(f) for f in answer.get("files") or []]
    for f in (answer.get("files") or []) if seen is not None else []:
        seen.add(f)
    result = {"files": files, "count": len(files)}
    if len(words.split()) > MAX_WORDS:
        result["ignored_words"] = words.split()[MAX_WORDS:]
    if answer.get("nextPageToken"):
        result["next_page"] = answer["nextPageToken"]
    return result


def read(gws: Gws, file_id: str, start: int = 0, seen=None) -> dict:
    if not file_id.strip():
        raise ValueError("file_id is required: take it from drive_search")
    answer = gws.call("drive", "read_file_content", fileId=file_id.strip())
    if seen is not None and file_id.strip() not in seen.items:  # opened by its link, not found by a search
        try:
            seen.add(gws.call("drive", "get_file_metadata", fileId=file_id.strip()))
        except DriveError:
            pass  # reading still works, changing will ask for a search
    text = answer.get("fileContent") or ""
    start = max(0, int(start))
    result = {"name": answer.get("title"), "link": answer.get("viewUrl"), "total_chars": len(text),
              "text": text[start:start + MAX_CHARS]}
    if not text.strip():
        result["warning"] = "Google returned no text for this file (it may be empty, a scan or a picture)"
    if start + MAX_CHARS < len(text):
        result["next_start"] = start + MAX_CHARS
    return result
