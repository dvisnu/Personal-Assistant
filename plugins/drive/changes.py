"""Change files that already exist in the user's Google Drive: trash, rename, move, copy, edit.

Every change works in three steps:
  plan_*     before the user is asked, WITHOUT contacting Google. The file's name comes from `Seen`
             (what Google itself told us in a search the user allowed), never from the model.
  describe   the permission prompt, written from the plan.
  run        after the yes, with that same plan. First looks the file up again: renamed, moved or
             trashed in the meantime -> nothing happens.
Folders are never changed: one folder can hold hundreds of files. Nothing is deleted for good:
gwscli can only trash, and Google keeps that for 30 days.
"""
from __future__ import annotations

import json
import re
import threading
from collections import OrderedDict
from typing import Optional

if __package__:
    from . import layout, reader, writer
    from .gws import DriveError, Gws
else:  # tests
    import layout
    import reader
    import writer
    from gws import DriveError, Gws

DOC, SHEET, FOLDER = reader.GOOGLE + "document", reader.GOOGLE + "spreadsheet", layout.FOLDER
MAX_TEXT, MAX_ROWS, MAX_COLUMNS, PREVIEW = 5_000, 200, 30, 300
CELLS = re.compile(r"([A-Z]{1,3})([1-9]\d{0,6})(?::([A-Z]{1,3})([1-9]\d{0,6}))?")
HISTORY = "Undo: open the file, then File > Version history."


class Seen:
    """Files Google told us about, by id. A change needs its file in here."""

    def __init__(self, limit: int = 2000):
        self.limit, self.items, self.lock = limit, OrderedDict(), threading.Lock()

    def add(self, item: dict) -> None:
        if item.get("id") and item.get("title"):
            with self.lock:
                self.items[item["id"]] = {k: item.get(k) for k in ("id", "title", "mimeType", "parentId", "viewUrl", "capabilities")}
                self.items.move_to_end(item["id"])
                while len(self.items) > self.limit:
                    self.items.popitem(last=False)

    def get(self, file_id) -> dict:
        with self.lock:
            item = self.items.get(str(file_id or "").strip())
        if item is None:
            raise ValueError("unknown file_id: find the file with drive_search first, then use its file_id")
        return item


def _name(title: str) -> str:
    """A title for the prompt: one line, limited, and no ' (the prompt puts names between those)."""
    return " ".join("".join(c if c.isprintable() else " " for c in title).split()).replace("'", "’")[:200] or "(no name)"


def path_of(item: dict, ids: dict) -> str:
    key = next((k for k, v in ids.items() if v == item.get("parentId")), None)
    if key is None:
        return _name(item["title"])
    folder = "" if key == layout.ROOT else layout.FOLDERS[key][0] + "/"
    return f"{layout.FOLDERS[layout.ROOT][0]}/{folder}{_name(item['title'])}"


def _file(seen: Seen, ids: dict, args: dict, ability: str) -> dict:
    item = seen.get(args.get("file_id"))
    if item.get("mimeType") == FOLDER or item["id"] in ids.values():
        raise ValueError("this is a folder: only files can be changed, one at a time")
    if (item.get("capabilities") or {}).get(ability) is False:
        raise ValueError(f"Google doesn't allow this for '{item['title']}': it probably belongs to someone else")
    return {"item": item, "path": path_of(item, ids), "type": reader.NAMES.get(item.get("mimeType") or "", "file"),
            "outside": item.get("parentId") not in ids.values()}


def _title(value) -> str:
    title = writer.clean_title(value)
    if title and len(title) > writer.MAX_TITLE:
        raise ValueError(f"the name is too long (max {writer.MAX_TITLE} characters)")
    return title


def _target(seen: Seen, ids: dict, args: dict) -> Optional[dict]:
    """Where to: one of the Argus folders by key, or a folder that a search has shown."""
    key, folder_id = str(args.get("folder") or ""), str(args.get("folder_id") or "")
    if key and folder_id:
        raise ValueError("give folder or folder_id, not both")
    if key:
        if key not in writer.PLACES:
            raise ValueError(f"unknown folder '{key}'; use one of: {', '.join(writer.PLACES)}")
        if key not in ids:
            raise ValueError("the Argus folders aren't set up: the user can do that on the Connections page")
        return {"id": ids[key], "name": f"{layout.FOLDERS[layout.ROOT][0]}/{layout.FOLDERS[key][0]}"}
    if folder_id:
        folder = seen.get(folder_id)
        if folder.get("mimeType") != FOLDER:
            raise ValueError("folder_id is not a folder: search with kind='folder'")
        return {"id": folder["id"], "name": path_of(folder, ids)}
    return None


# ---------------------------------------------------------------- plans and prompts

def plan_trash(args: dict, seen: Seen, ids: dict) -> dict:
    return _file(seen, ids, args, "canTrash")


def plan_move(args: dict, seen: Seen, ids: dict) -> dict:
    target, title = _target(seen, ids, args), _title(args.get("new_name"))
    p = _file(seen, ids, args, "canMoveItemWithinDrive" if target else "canEdit")
    if target and target["id"] == p["item"].get("parentId"):
        target = None
    if title == p["item"]["title"]:
        title = ""
    if not target and not title:
        raise ValueError("nothing to do: give a new_name, a folder or a folder_id that differs from now")
    return {**p, "target": target, "title": title}


def plan_copy(args: dict, seen: Seen, ids: dict) -> dict:
    target = _target(seen, ids, args) or _target(seen, ids, {"folder": "documents"})
    p = _file(seen, ids, args, "")
    return {**p, "target": target, "title": _title(args.get("new_name")) or _title(f"Copy of {p['item']['title']}"[:writer.MAX_TITLE])}


def plan_edit_doc(args: dict, seen: Seen, ids: dict) -> dict:
    p = _file(seen, ids, args, "canEdit")
    if p["item"].get("mimeType") != DOC:
        raise ValueError(f"'{p['item']['title']}' is a {p['type']}: only Google Docs can be edited this way")
    find, replace, append = (args.get(k) for k in ("find", "replace", "append"))
    if append is not None and (find is not None or replace is not None):
        raise ValueError("give find and replace, or append, not both")
    if append is not None:
        if not str(append).strip():
            raise ValueError("append is empty")
    elif not str(find or "") or replace is None:
        raise ValueError("give find and replace, or append")
    elif "\n" in str(find):
        raise ValueError("find must be text from one paragraph (no line breaks)")
    elif find == replace:
        raise ValueError("find and replace are the same")
    if any(len(str(x or "")) > MAX_TEXT for x in (find, replace, append)):
        raise ValueError(f"too much text for one edit (max {MAX_TEXT:,} characters)")
    return {**p, "find": None if find is None else str(find), "replace": None if replace is None else str(replace),
            "append": None if append is None else str(append), "all": args.get("all") is True}


def _column(letters: str) -> int:
    n = 0
    for c in letters:
        n = n * 26 + ord(c) - 64
    return n


def _letters(n: int) -> str:
    out = ""
    while n:
        n, r = divmod(n - 1, 26)
        out = chr(65 + r) + out
    return out


def plan_edit_sheet(args: dict, seen: Seen, ids: dict) -> dict:
    p = _file(seen, ids, args, "canEdit")
    if p["item"].get("mimeType") != SHEET:
        raise ValueError(f"'{p['item']['title']}' is a {p['type']}: only Google Sheets can be edited this way")
    rows = args.get("rows")
    if not isinstance(rows, list) or not rows or not all(isinstance(r, list) and r for r in rows):
        raise ValueError('rows must be a list of rows, e.g. [["Milk", 2], ["Eggs", 12]]')
    if len(rows) > MAX_ROWS or max(map(len, rows)) > MAX_COLUMNS:
        raise ValueError(f"too much for one edit (max {MAX_ROWS} rows of {MAX_COLUMNS} cells)")
    if not all(isinstance(c, (str, int, float, bool)) for r in rows for c in r):
        raise ValueError("cells must be text, numbers or true/false")
    writer.check_cells(rows)
    cells, sheet = str(args.get("cells") or "").strip().upper(), str(args.get("sheet") or "").strip()
    if cells:
        match = CELLS.fullmatch(cells)
        if not match:
            raise ValueError("cells must look like B2 or A2:C5 (put the sheet's name in 'sheet')")
        c1, r1, c2, r2 = match.groups()
        height, width = len(rows), max(map(len, rows))
        end = f"{_letters(_column(c1) + width - 1)}{int(r1) + height - 1}"
        if c2 and f"{c2}{int(r2)}" != end:
            raise ValueError(f"rows has {height} row(s) of {width} cell(s), so cells must be {c1}{r1}:{end}")
        cells = f"{c1}{r1}" if (height, width) == (1, 1) else f"{c1}{r1}:{end}"
    return {**p, "rows": rows, "cells": cells, "sheet": sheet}


def _short(text: str) -> str:
    flat = " ".join(str(text).split())
    return flat if len(flat) <= PREVIEW else f"{flat[:PREVIEW]}… ({len(text):,} characters in all)"


def describe(tool: str, p: dict) -> str:
    """The prompt. Its first words and the first '...' are what the web UI's card shows."""
    where = " It is outside the Argus folders." if p["outside"] else ""
    path = f"'{p['path']}'"
    if tool == "drive_trash":
        return (f"move to the trash in your Google Drive: {path} ({p['type']}).{where} "
                "You can restore it from Google Drive's trash for 30 days.")
    if tool == "drive_move":
        verb = "rename and move" if p["title"] and p["target"] else "rename" if p["title"] else "move"
        to = (f" to '{_name(p['title'])}'" if p["title"] else "") + (f" into the folder '{p['target']['name']}'" if p["target"] else "")
        return f"{verb} in your Google Drive: {path} ({p['type']}){to}.{where}"
    if tool == "drive_copy":
        return f"copy in your Google Drive: {path} ({p['type']}). The copy: '{p['target']['name']}/{_name(p['title'])}'."
    if tool == "drive_edit_doc":
        what = (f"Add at the end: {_short(p['append'])}" if p["append"] is not None else
                f"Replace {'every' if p['all'] else 'the'} “{_short(p['find'])}” with “{_short(p['replace'])}”")
        return f"edit in your Google Drive: {path} (Google Doc).{where} {what}"
    rows = _short(" / ".join(" | ".join(str(c) for c in r) for r in p["rows"]))
    sheet = f" on sheet “{_name(p['sheet'])}”" if p["sheet"] else ""
    what = f"Overwrite cells {p['cells']}{sheet} with: {rows}" if p["cells"] else f"Add {len(p['rows'])} row(s) at the end{sheet}: {rows}"
    return f"edit in your Google Drive: {path} (Google Sheet).{where} {what}"


# ---------------------------------------------------------------- after the yes

def _fresh(gws: Gws, seen: Seen, p: dict) -> dict:
    now = gws.call("drive", "get_file_metadata", fileId=p["item"]["id"])
    seen.add(now)
    if now.get("trashed"):
        raise ValueError(f"'{p['path']}' is already in the trash. Nothing was changed.")
    if now.get("title") != p["item"]["title"] or now.get("parentId") != p["item"].get("parentId"):
        raise ValueError(f"'{p['path']}' was renamed or moved since the search. Nothing was changed: search again.")
    return now


def trash(gws: Gws, seen: Seen, p: dict) -> dict:
    _fresh(gws, seen, p)
    gws.call("drive", "trash_file", fileId=p["item"]["id"], confirmed=True)
    if not gws.call("drive", "get_file_metadata", fileId=p["item"]["id"]).get("trashed"):
        raise DriveError(f"Google didn't confirm that '{p['path']}' is in the trash: look in Drive before trying again")
    return {"trashed": p["path"], "type": p["type"], "undo": "restore it from https://drive.google.com/drive/trash within 30 days"}


def move(gws: Gws, seen: Seen, p: dict) -> dict:
    now = _fresh(gws, seen, p)
    parent, title = (p["target"] or {}).get("id") or now.get("parentId"), p["title"] or now["title"]
    if parent:
        writer.refuse_same_name(gws, parent, title, (p["target"] or {}).get("name", "the same folder"))
    result = {"changed": p["path"], "link": now.get("viewUrl"), "file_id": now["id"]}
    if p["target"] and now.get("parentId"):
        try:  # so that "move it back" works
            old = gws.call("drive", "get_file_metadata", fileId=now["parentId"])
            seen.add(old)
            result["was_in"] = {"name": old.get("title"), "folder_id": now["parentId"]}
        except DriveError:
            pass
    item = gws.call("drive", "update_file", fileId=now["id"], title=p["title"] or None, parentId=(p["target"] or {}).get("id"))
    seen.add(item)
    if item.get("title") != title or (p["target"] and item.get("parentId") != p["target"]["id"]):
        raise DriveError("Google didn't confirm the change: look in Drive before trying again")
    return {**result, "now": (p["target"]["name"] + "/" if p["target"] else "") + title}


def copy(gws: Gws, seen: Seen, p: dict) -> dict:
    _fresh(gws, seen, p)
    writer.refuse_same_name(gws, p["target"]["id"], p["title"], p["target"]["name"])
    item = gws.call("drive", "copy_file", fileId=p["item"]["id"], title=p["title"], parentId=p["target"]["id"])
    if not item.get("id"):
        raise DriveError("Google didn't confirm the copy: look in the folder before trying again")
    seen.add(item)
    return {"copied": p["path"], "to": f"{p['target']['name']}/{p['title']}", "link": item.get("viewUrl"), "file_id": item["id"]}


def _doc_text(node) -> str:
    """All text of a document, from every tab, table and footnote."""
    if isinstance(node, dict):
        if isinstance(node.get("textRun"), dict):
            return str(node["textRun"].get("content") or "")
        return "".join(_doc_text(v) for v in node.values())
    return "".join(_doc_text(v) for v in node) if isinstance(node, list) else ""


def edit_doc(gws: Gws, seen: Seen, p: dict) -> dict:
    now, revision = _fresh(gws, seen, p), None
    if p["append"] is not None:
        request = {"insertText": {"text": "\n" + p["append"], "endOfSegmentLocation": {}}}
    else:
        doc = gws.call("docs", "read_doc", documentId=now["id"]).get("content") or {}
        revision, count = doc.get("revisionId"), _doc_text(doc).count(p["find"])
        if count == 0:
            raise ValueError("find: this exact text isn't in the document. Nothing was changed. Read it and copy the text exactly")
        if count > 1 and not p["all"]:
            raise ValueError(f"find: this text is there {count} times. Nothing was changed. Use a longer piece of text, or all=true to replace every one")
        request = {"replaceAllText": {"containsText": {"text": p["find"], "matchCase": True}, "replaceText": p["replace"]}}
    # requiredRevisionId: someone typing in the document right now -> Google refuses
    answer = gws.call("docs", "update_doc", documentId=now["id"], requests=json.dumps(request, ensure_ascii=False),
                      writeControl=json.dumps({"requiredRevisionId": revision}) if revision else None)
    reply = (answer.get("replies") or [{}])[0]
    if reply.get("errors"):
        raise DriveError(f"Google refused the edit: {str(reply['errors'])[:300]}")
    result = {"edited": p["path"], "link": now.get("viewUrl"), "undo": HISTORY}
    if p["append"] is None:
        result["replaced"] = ((reply.get("api_replies") or [{}])[0].get("replaceAllText") or {}).get("occurrencesChanged", 0)
        if not result["replaced"]:
            raise DriveError("Google replaced nothing in the document")
    return result


def edit_sheet(gws: Gws, seen: Seen, p: dict) -> dict:
    now = _fresh(gws, seen, p)
    prefix = "'" + p["sheet"].replace("'", "''") + "'!" if p["sheet"] else ""
    where, rows = prefix + (p["cells"] or "A1"), json.dumps(p["rows"], ensure_ascii=False)
    result = {"edited": p["path"], "link": now.get("viewUrl"), "undo": HISTORY}
    if p["cells"]:
        result["old_values"] = gws.call("sheets", "get_values", spreadsheetId=now["id"], range=where).get("values") or []
        gws.call("sheets", "update_values", spreadsheetId=now["id"], range=where, values=rows)
        return {**result, "cells": p["cells"]}
    gws.call("sheets", "append_values", spreadsheetId=now["id"], range=where, values=rows)
    return {**result, "rows_added": len(p["rows"])}
