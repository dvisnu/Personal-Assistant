"""Side-door guard: stop OTHER tools from changing the storage folder behind the File agent's back.

Why (Lesson 9.2): the File agent's guarantees (trash, approval for delete/overwrite) only hold
for changes that go through it. Argus also has `terminal`, `execute_code`, `write_file` and
`patch`, and Hermes's dangerous-command list lets `rm file`, `del file`, `mv file elsewhere`
and `echo x > file` run with no prompt. In a profile that delegates file work (delegate_to set),
those tools are blocked when they target storage/.

Two strengths of check, on purpose:
  - write_file / patch take ONE path: exact check (resolve it, is it inside the root?).
  - terminal / execute_code take free text: heuristic (does the text mention the storage
    folder?). Catches the normal cases; NOT a sandbox: `cd docs/.. && cd stor*` slips through.
    The real boundary for those would be an OS-level sandbox (Phase 8).
Reads are not blocked here (read_file, search_files): reading can't lose data.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Optional

PATH_TOOLS = {"write_file", "patch"}
TEXT_TOOLS = {"terminal": ("command", "workdir"), "execute_code": ("code",)}
GUARDED_TOOLS = PATH_TOOLS | set(TEXT_TOOLS)


def _normal(text: str) -> str:
    return text.replace("\\", "/").lower()


def _inside(root: Path, raw: str) -> bool:
    """Exact: does this path (absolute, or relative to the current folder) land in root?"""
    try:
        candidate = Path(os.path.expandvars(os.path.expanduser(raw)))
        if not candidate.is_absolute():
            candidate = Path.cwd() / candidate
        candidate = candidate.resolve()
    except (OSError, ValueError):
        return False
    root = root.resolve()
    return candidate == root or root in candidate.parents


def mentions(root: Path, text: str) -> bool:
    """Heuristic: does free text (a shell command, Python code) refer to the storage folder?
    By its absolute path, or by a path part named like the folder ('storage/x', 'cd storage')."""
    norm = _normal(text)
    if _normal(str(root.resolve())) in norm or _normal(str(root)) in norm:
        return True
    name = re.escape(root.name.lower())
    return re.search(rf"(^|[^\w.-]){name}($|[/\s\"'`;)&|])", norm) is not None


def check(root: Path, tool: str, args: dict) -> Optional[str]:
    """None = fine; otherwise why this call is blocked."""
    if tool in PATH_TOOLS:
        raw = str(args.get("path") or "")
        relative_mention = not Path(raw).is_absolute() and mentions(root, raw)
        if raw and (_inside(root, raw) or relative_mention):
            return f"'{raw}' is in the user's storage folder"
        return None
    if tool in TEXT_TOOLS:
        text = " ".join(str(args.get(key) or "") for key in TEXT_TOOLS[tool])
        if mentions(root, text):
            return "it refers to the user's storage folder"
        return None
    return None
