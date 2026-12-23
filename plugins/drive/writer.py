"""Create new files in the user's Google Drive: in an Argus/ folder, or in a folder of the user's own.

Only CREATES: nothing here can change, replace or delete a file. The agent picks an Argus folder by
key ("research"), or gives the id of a folder that a search showed (never a typed path), so the
permission prompt can name the exact place before Drive is contacted.
Text is written as Markdown (or CSV) and Google turns it into a Doc (or Sheet).
"""
from __future__ import annotations

import csv
import io
import re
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


# Formulas that contact a website. In a sheet they could send the user's data out with no click.
_OUTSIDE = re.compile(r"^\s*[=+\-@].*\b(IMPORT\w+|IMAGE|HYPERLINK|WEBSERVICE)\s*\(", re.I | re.S)


def check_cells(rows) -> None:
    if any(isinstance(c, str) and _OUTSIDE.match(c) for r in rows for c in r):
        raise ValueError("formulas that load from or link to websites (IMPORT..., IMAGE, HYPERLINK) aren't allowed")


def clean_title(value) -> str:
    return " ".join("".join(c if c.isprintable() else " " for c in str(value or "")).split())


def refuse_same_name(gws: Gws, parent: str, title: str, where: str) -> None:
    """Drive allows two files with one name in a folder; we don't."""
    same = gws.call("drive", "search_files", excludeContentSnippets=True, query=(
        f"title = {quote(title)} and parentId = {quote(parent)} and trashed = false")).get("files") or []
    if same:
        raise ValueError(f"'{title}' already exists in {where} ({same[0].get('viewUrl')}). Nothing was changed. "
                         "Report this; only use another name if the user asked for one")


def usable_folder(gws: Gws, folder_id: str, name: str) -> None:
    """The user's own folder, looked up again right before saving into it."""
    now = gws.call("drive", "get_file_metadata", fileId=folder_id)
    if not now.get("id") or now.get("trashed") or now.get("mimeType") != layout.FOLDER:
        raise ValueError(f"the folder '{name}' isn't there any more. Nothing was saved: search again with kind='folder'")


def plan(args: dict, target=None) -> dict:
    """Check the request before anyone is asked. Raises ValueError with a reason the model can fix.
    target: {"id", "name"} of the user's own folder, if they named one."""
    title = clean_title(args.get("title"))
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
    if kind == "spreadsheet":
        check_cells(csv.reader(io.StringIO(content)))
    if place not in PLACES:
        raise ValueError(f"unknown folder '{place}'; use one of: {', '.join(PLACES)}")
    where = target["name"] if target else f"{layout.FOLDERS[layout.ROOT][0]}/{layout.FOLDERS[place][0]}"
    return {"title": title, "content": content, "kind": kind, "place": place, "target": target, "path": f"{where}/{title}"}


def describe(p: dict) -> str:
    """The permission prompt: exactly what will be made, where, and how it starts."""
    flat = " ".join(p["content"].split())
    start = flat[:PREVIEW] + ("…" if len(flat) > PREVIEW else "")
    path = p["path"].replace("'", "’")
    return (f"create a new {KINDS[p['kind']][2]} in your Google Drive: '{path}' "
            f"({len(p['content']):,} characters). It starts: {start}")


def create(gws: Gws, p: dict, ids_file: Path, seen=None) -> dict:
    if p["target"]:
        usable_folder(gws, p["target"]["id"], p["target"]["name"])
        folder = p["target"]
    else:
        folder = layout.find(gws, p["place"], layout.load_ids(ids_file).get(p["place"]))
    if folder is None:
        raise DriveError(f"the {p['path'].rsplit('/', 1)[0]} folder is missing in Drive. The user can bring it back "
                         "on the Connections page of the web UI")
    refuse_same_name(gws, folder["id"], p["title"], p["path"].rsplit("/", 1)[0])
    sent, made, name = KINDS[p["kind"]]
    item = gws.call("drive", "create_file", title=p["title"], parentId=folder["id"], contentMimeType=sent,
                    textContent=p["content"])
    if not item.get("id"):
        raise DriveError("Google didn't confirm the new file: look in the folder before trying again")
    if seen is not None:
        seen.add(item)
    result = {"created": p["path"], "type": name, "link": item.get("viewUrl"), "file_id": item["id"]}
    if item.get("mimeType") != made:
        result["warning"] = f"Google saved it as {item.get('mimeType')}, not as a {name}"
    if item.get("parentId") not in (None, folder["id"]):
        result["warning"] = "Google put it in a different folder than asked"
    return result
