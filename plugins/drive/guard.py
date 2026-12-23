"""Side-door guard for Google Drive (same idea as file-ops/sidedoor.py, Lesson 9.2).

Once the user signs in, gwscli works for ANY program on this PC, including Argus's terminal. That
would skip the permission prompt, so general-purpose tools may not mention gwscli at all: that
covers the program and its settings folder (%APPDATA%\\gwscli).

A text check, not a sandbox: a disguised command (`gws*i.exe`) slips through. A test pins that gap.
"""
from __future__ import annotations

import json
from typing import Optional

GUARDED_TOOLS = {"terminal", "execute_code", "read_file", "write_file", "patch", "search_files"}
MESSAGE = ("drive blocked '{tool}': Google Drive can't be used through general tools, because that "
           "would skip the user's permission. Don't try another way: tell the user.")


def check(tool: str, args: Optional[dict]) -> Optional[str]:
    """None = fine; otherwise the message for the blocked call."""
    if tool in GUARDED_TOOLS and "gwscli" in json.dumps(args or {}, default=str).lower():
        return MESSAGE.format(tool=tool)
    return None
