"""The fixed folder structure Argus uses in the user's Google Drive.

    Argus/
      Research/  News/  Study Notes/  Documents/  Backups/  Data/

Agents save by KEY ("research"), never by typing a path, so results always land in the right place.

How a folder is recognised: its Drive id (saved on this PC), else a hidden tag on the folder
(app property argusFolder=<key>). Never by name: the user may own another folder called "News",
and a renamed or moved Argus folder must still be found, not created twice.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

if __package__:  # inside Hermes, a plugin is a package
    from .gws import DriveError, Gws, NotConnected, quote
else:  # tests
    from gws import DriveError, Gws, NotConnected, quote

FOLDER = "application/vnd.google-apps.folder"
TAG = "argusFolder"
ROOT = "root"
# key -> (folder name, what goes in it). ROOT must stay first: the others are created inside it.
FOLDERS = {
    ROOT: ("Argus", "everything Argus saves"),
    "research": ("Research", "research briefs"),
    "news": ("News", "news digests"),
    "study": ("Study Notes", "notes from explain-tutor lessons"),
    "documents": ("Documents", "files you ask for without naming a folder"),
    "backups": ("Backups", "copies of files from storage/"),
    "data": ("Data", "Google Sheets that agents use as data stores"),
}
NOTICE = ("Please don't rename, move or delete the Argus folder or the folders directly inside it: "
          "the agents save their work there. The files inside them are yours to edit as you like.")


def load_ids(state: Path) -> dict:
    try:
        data = json.loads(state.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}  # lost or damaged: the tags still find the folders
    return {k: v for k, v in data.items() if k in FOLDERS and isinstance(v, str)} if isinstance(data, dict) else {}


def save_ids(state: Path, ids: dict) -> None:
    state.parent.mkdir(parents=True, exist_ok=True)
    temp = state.with_suffix(".tmp")
    temp.write_text(json.dumps(ids, indent=2), encoding="utf-8")
    os.replace(temp, state)


def _usable(item: dict) -> bool:
    return bool(item.get("id")) and item.get("mimeType") == FOLDER and not item.get("trashed")


def find(gws: Gws, key: str, known_id: Optional[str] = None) -> Optional[dict]:
    """The folder for this key, or None if Drive says there is none.
    A FAILED search raises: "couldn't look" must never be read as "doesn't exist", or a bad
    connection would create a second set of folders."""
    if known_id:
        try:
            item = gws.call("drive", "get_file_metadata", fileId=known_id)
            if _usable(item):
                return item
        except NotConnected:
            raise
        except DriveError:
            pass  # erased, or a glitch: the search below decides
    query = (f"appProperties has {{ key = {quote(TAG)} and value = {quote(key)} }} "
             f"and mimeType = {quote(FOLDER)} and trashed = false")
    answer = gws.call("drive", "search_files", query=query, excludeContentSnippets=True)
    matches = [f for f in answer.get("files") or [] if _usable(f)]
    return min(matches, key=lambda f: f.get("createdTime") or "~") if matches else None


def _create(gws: Gws, key: str, parent: Optional[str]) -> dict:
    tag = json.dumps({"name": TAG, "value": key})
    item = gws.call("drive", "create_file", title=FOLDERS[key][0], contentMimeType=FOLDER,
                    parentId=parent, addAppProperties=tag)
    if not item.get("id"):
        raise DriveError(f"Google created no folder for '{FOLDERS[key][0]}'")
    return item


def _tagged(item: dict, key: str) -> bool:
    return any(p.get("name") == TAG and p.get("value") == key for p in item.get("appProperties") or [])


def ensure(gws: Gws, state: Path) -> dict:
    """Find every folder and create the missing ones. Safe to run again: it finishes what an
    interrupted run started. Returns {key: {id, name, url, created, warnings}}."""
    ids, report = load_ids(state), {}
    for key, (name, _) in FOLDERS.items():
        item = find(gws, key, ids.get(key))
        created = item is None
        warnings = []
        if created:
            item = _create(gws, key, None if key == ROOT else ids[ROOT])
            if not _tagged(item, key):
                warnings.append("Google did not confirm the folder's tag")
        elif item.get("title") != name:
            warnings.append(f"it was renamed to '{item.get('title')}'; still used")
        if not created and key != ROOT and item.get("parentId") not in (None, ids[ROOT]):
            warnings.append("it was moved out of the Argus folder; still used")
        ids[key] = item["id"]
        save_ids(state, ids)  # after EACH folder: a crash halfway must not forget the ones made
        report[key] = {"id": item["id"], "name": item.get("title") or name,
                       "url": item.get("viewUrl") or "", "created": created, "warnings": warnings}
    return report
