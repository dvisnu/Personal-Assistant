"""Bring a file back from Google Drive's trash, and make new folders.

Google's tool has no "untrash" for Drive (checked 2026-12-23: only Gmail has one), and gwscli is the
only door we use. So "restore" COPIES the file out of the trash, into the folder it was in. The user
is told what that means: a new link, and no version history or sharing. The original stays in the
trash, where the user can restore it properly by hand until Google removes it.
"""
from __future__ import annotations

if __package__:
    from . import changes, layout, reader, writer
    from .gws import DriveError, Gws, quote
else:  # tests
    import changes
    import layout
    import reader
    import writer
    from gws import DriveError, Gws, quote

TRASH = "https://drive.google.com/drive/trash"
MEANS = "It is a fresh copy: new link, no version history or sharing. The original stays in the trash."
TOP = "My Drive"


def plan(args: dict, seen, ids: dict) -> dict:
    item = seen.get(args.get("file_id"))
    if not item.get("trashed"):
        raise ValueError(f"'{item['title']}' isn't in the trash as far as we know: search with in_trash=true first")
    if item.get("mimeType") == layout.FOLDER:
        raise ValueError(f"folders can't be restored here: the user can do it at {TRASH}")
    return {"item": item, "path": changes.path_of(item, ids), "type": reader.NAMES.get(item.get("mimeType") or "", "file"),
            "outside": item.get("parentId") not in ids.values(), "documents": ids.get("documents")}


def describe(p: dict) -> str:
    return f"restore from the trash in your Google Drive: '{p['path']}' ({p['type']}). It goes back to its old folder. {MEANS}"


def _old_folder(gws: Gws, p: dict, parent) -> tuple:
    """(id, name) of the folder it was in, or Argus/Documents if that folder is gone too."""
    if parent:
        try:
            folder = gws.call("drive", "get_file_metadata", fileId=parent)
            if folder.get("id") and not folder.get("trashed"):
                return folder["id"], folder.get("title") or "its old folder"
        except DriveError:
            pass
    if not p["documents"]:
        raise DriveError(f"its old folder is gone. The user can restore it by hand at {TRASH}")
    return p["documents"], "Argus/Documents (its old folder is gone)"


def run(gws: Gws, seen, p: dict) -> dict:
    now = gws.call("drive", "get_file_metadata", fileId=p["item"]["id"])
    seen.add(now)
    if not now.get("trashed"):
        raise ValueError(f"'{p['path']}' isn't in the trash any more. Nothing was changed.")
    if now.get("title") != p["item"]["title"]:
        raise ValueError(f"'{p['path']}' was renamed since the search. Nothing was changed: search again.")
    parent, name = _old_folder(gws, p, now.get("parentId"))
    writer.refuse_same_name(gws, parent, now["title"], name)
    try:
        item = gws.call("drive", "copy_file", fileId=now["id"], title=now["title"], parentId=parent)
    except DriveError as exc:
        raise DriveError(f"Google refused to copy it out of the trash ({exc}). The user can restore it by hand at {TRASH}") from None
    if not item.get("id") or item.get("trashed"):
        raise DriveError(f"Google didn't confirm the restore: the user can check at {TRASH}")
    seen.add(item)
    return {"restored": p["path"], "to": f"{name}/{now['title']}", "link": item.get("viewUrl"), "file_id": item["id"], "note": MEANS}


# ---------------------------------------------------------------- new folders

def plan_folder(args: dict, seen, ids: dict) -> dict:
    name = changes._title(args.get("name"))
    if not name:
        raise ValueError("name is required")
    target = changes._target(seen, ids, args)
    return {"title": name, "target": target, "path": f"{target['name'] if target else TOP}/{changes._name(name)}"}


def describe_folder(p: dict) -> str:
    return f"create a new folder in your Google Drive: '{p['path']}'."


def make_folder(gws: Gws, seen, p: dict) -> dict:
    parent = p["target"]["id"] if p["target"] else None
    if parent:
        writer.usable_folder(gws, parent, p["target"]["name"])
    same = gws.call("drive", "search_files", excludeContentSnippets=True, query=(
        f"title = {quote(p['title'])} and parentId = {quote(parent or 'root')} and mimeType = {quote(layout.FOLDER)} and trashed = false")).get("files") or []
    if same:
        seen.add(same[0])
        return {"already_there": p["path"], "folder_id": same[0].get("id"), "link": same[0].get("viewUrl"), "nothing_was_created": True}
    item = gws.call("drive", "create_file", title=p["title"], parentId=parent, contentMimeType=layout.FOLDER)
    if not item.get("id") or item.get("mimeType") != layout.FOLDER:
        raise DriveError("Google didn't confirm the new folder: look in Drive before trying again")
    seen.add(item)
    return {"created_folder": p["path"], "folder_id": item["id"], "link": item.get("viewUrl")}
