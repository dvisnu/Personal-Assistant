"""Keep Argus out of Hermes's own folder: settings, logins, databases (Lesson 19).

Why: on 2026-12-24 a specialist was down, and Argus read its own config and auth files and then ran
`hermes config set` three times. No approval card appears for that: it isn't on Hermes's list of
dangerous commands. An assistant that can change its own settings can switch off every other guard.

Two strengths of check, like file-ops/sidedoor.py:
  - file tools name ONE path: exact check. Reading cache/, skills/ and attachments/ stays allowed,
    because Hermes itself tells the model to page through long results there.
  - terminal and code are free text: does it mention hermes at all? NOT a sandbox: `cat AppData/Local/her*/x`
    slips through, and a test pins that gap. The real boundary is an OS-level sandbox (Phase 8).
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Optional

READ_TOOLS = {"read_file", "search_files"}
WRITE_TOOLS = {"write_file", "patch"}
TEXT_TOOLS = {"terminal", "process", "execute_code", "browser_exec", "browser_cdp"}
READABLE = ("cache", "skills", "attachments")
# Not hermes_tools (the helper module scripts import) and not hermes.py (a file in this repo).
MENTION = re.compile(r"(?<![a-z0-9_])hermes(?!_tools\b|\.py\b|[a-z0-9])", re.I)
PATCH_PATH = re.compile(r"^\*\*\* (?:(?:Add|Update|Delete) File|Move to): (.+)$", re.M)

MESSAGE = ("argus-guard blocked '{tool}': {why}. You may not read or change Hermes's own settings, logins or "
           "data, and you may not run the hermes program. Don't try another way: if this stops the task, "
           "tell the user in one line what is wrong.")


def _resolve(raw: str) -> Optional[Path]:
    try:
        path = Path(os.path.expandvars(os.path.expanduser(raw)))
        return (path if path.is_absolute() else Path.cwd() / path).resolve()
    except (OSError, ValueError, RuntimeError):
        return None


def _within(path: Path, folder: Path) -> bool:
    return path == folder or folder in path.parents


def _path_problem(home: Path, tool: str, raw: str) -> Optional[str]:
    path = _resolve(raw)
    if path is None:
        return "that path can't be checked"
    if _within(path, home):
        if tool in READ_TOOLS and any(_within(path, home / name) for name in READABLE):
            return None
        return "that is in Hermes's own folder"
    if tool == "search_files" and path in home.parents:
        return "that search would include Hermes's own folder, so name a narrower folder"
    return None


def check(home: Path, tool: str, args: Optional[dict]) -> Optional[str]:
    """None = fine; otherwise the message for the blocked call."""
    args, home, why = args or {}, home.resolve(), None
    if tool in TEXT_TOOLS:
        if MENTION.search(json.dumps(args, default=str, ensure_ascii=False)):
            why = "it mentions Hermes"
    elif tool in READ_TOOLS | WRITE_TOOLS:
        paths = [str(args.get("path") or ("." if tool == "search_files" else ""))]
        if tool == "patch":
            paths += PATCH_PATH.findall(str(args.get("patch") or ""))
        why = next((p for p in (_path_problem(home, tool, raw.strip()) for raw in paths if raw.strip()) if p), None)
    return MESSAGE.format(tool=tool, why=why) if why else None
