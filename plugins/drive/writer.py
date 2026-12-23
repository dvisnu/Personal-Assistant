"""Create new files in the user's Google Drive, only inside the fixed Argus/ folders.

Only CREATES: nothing here can change, replace or delete a file. The agent picks a folder by key
("research"), so the permission prompt can name the exact place before Drive is contacted.
Text is written as Markdown (or CSV) and Google turns it into a Doc (or Sheet).
"""
from __future__ import annotations

from pathlib import Path

if __package__:
    from . import layout
    from .gws import DriveError, Gws, quote
else:  # tests
    import layout
    from gws import DriveError, Gws, quote

# kind -> (what we send, what Google makes of it, its name)
KINDS = {
    "document": ("text/markdown", "application/vnd.google-apps.document", "Google Doc"),
    "spreadsheet": ("text/csv", "application/vnd.google-apps.spreadsheet", "Google Sheet"),
}
PLACES = [key for key in layout.FOLDERS if key != layout.ROOT]
MAX_TITLE, MAX_CONTENT, PREVIEW = 120, 25_000, 300


def plan(args: dict) -> dict:
    """Check the request before anyone is asked. Raises ValueError with a reason the model can fix."""
    title = " ".join("".join(c if c.isprintable() else " " for c in str(args.get("title") or "")).split())
    content = str(args.get("content") or "").replace("\x00", "")
    kind, place = str(args.get("kind") or "document"), str(args.get("folder") or "documents")
    if not title:
        raise ValueError("title is required")
    if len(title) > MAX_TITLE:
        raise ValueError(f"the title is too long (max {MAX_TITLE} characters)")
    if not content.strip():
        raise ValueError("content is required: the full text to save")
    if len(content) > MAX_CONTENT:
        raise ValueError(f"the text is too long for one file ({len(content):,} characters, max {MAX_CONTENT:,}): "
                         "save it as several files, e.g. 'Title (part 1)'")
    if kind not in KINDS:
        raise ValueError(f"unknown kind '{kind}'; use one of: {', '.join(KINDS)}")
    if place not in PLACES:
        raise ValueError(f"unknown folder '{place}'; use one of: {', '.join(PLACES)}")
    return {"title": title, "content": content, "kind": kind, "place": place,
            "path": f"{layout.FOLDERS[layout.ROOT][0]}/{layout.FOLDERS[place][0]}/{title}"}


def describe(p: dict) -> str:
    """The permission prompt: exactly what will be made, where, and how it starts."""
    flat = " ".join(p["content"].split())
    start = flat[:PREVIEW] + ("…" if len(flat) > PREVIEW else "")
    path = p["path"].replace("'", "’")
    return (f"create a new {KINDS[p['kind']][2]} in your Google Drive: '{path}' "
            f"({len(p['content']):,} characters). It starts: {start}")


def create(gws: Gws, p: dict, ids_file: Path) -> dict:
    folder = layout.find(gws, p["place"], layout.load_ids(ids_file).get(p["place"]))
    if folder is None:
        raise DriveError(f"the {p['path'].rsplit('/', 1)[0]} folder is missing in Drive. The user can bring it back "
                         "on the Connections page of the web UI")
    same = gws.call("drive", "search_files", excludeContentSnippets=True, query=(
        f"title = {quote(p['title'])} and parentId = {quote(folder['id'])} and trashed = false")).get("files") or []
    if same:
        raise ValueError(f"'{p['path']}' already exists ({same[0].get('viewUrl')}). Nothing was changed. "
                         "Report this; only use another title if the user asked for a new version")
    sent, made, name = KINDS[p["kind"]]
    item = gws.call("drive", "create_file", title=p["title"], parentId=folder["id"], contentMimeType=sent,
                    textContent=p["content"])
    if not item.get("id"):
        raise DriveError("Google didn't confirm the new file: look in the folder before trying again")
    result = {"created": p["path"], "type": name, "link": item.get("viewUrl"), "file_id": item["id"]}
    if item.get("mimeType") != made:
        result["warning"] = f"Google saved it as {item.get('mimeType')}, not as a {name}"
    if item.get("parentId") not in (None, folder["id"]):
        result["warning"] = "Google put it in a different folder than asked"
    return result
