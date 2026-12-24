"""Side-door guard for Google Drive, Calendar and Gmail (same idea as file-ops/sidedoor.py, Lesson 9.2).

Once the user signs in, gwscli works for ANY program on this PC, including Argus's terminal. That
would skip the permission prompt, so general-purpose tools may not mention gwscli at all: that
covers the program and its settings folder (%APPDATA%\\gwscli). Any word starting with gws counts:
Argus guessed the name `gws` on 2026-12-24 (Lesson 19).

A text check, not a sandbox: a disguised command (`g*scli.exe`) slips through. A test pins that gap.
"""
from __future__ import annotations

import json
import re
from typing import Optional

GUARDED_TOOLS = {"terminal", "execute_code", "read_file", "write_file", "patch", "search_files"}
# gws.py is this plugin's own source file: working on the code is fine.
MENTION = re.compile(r"(?<![a-z0-9])gws(?!\.py\b)", re.I)
MESSAGE = ("drive blocked '{tool}': Google Drive, Calendar and Gmail can't be used through general tools, because that "
           "would skip the user's permission. Don't try another way: tell the user.")


def check(tool: str, args: Optional[dict]) -> Optional[str]:
    """None = fine; otherwise the message for the blocked call."""
    if tool in GUARDED_TOOLS and MENTION.search(json.dumps(args or {}, default=str)):
        return MESSAGE.format(tool=tool)
    return None
