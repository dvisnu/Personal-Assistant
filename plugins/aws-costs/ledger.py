"""The permanent list of AWS calls: one SQLite file shared by Hermes and the web server.

SQLite because two programs write to it at the same time, and it makes them take turns.
Tokens are what AWS reported, never a guess. If AWS reported none, they stay empty (NULL), so the page
can say "this call has no price" instead of counting it as free.
`cost` is filled in once by the web server (web/backend/costs.py) and then never changes: a later
price change must not rewrite what you already paid. Standard library only.
"""
from __future__ import annotations

import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path

TOKENS = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")
SCHEMA = """CREATE TABLE IF NOT EXISTS calls (
    id INTEGER PRIMARY KEY, at REAL NOT NULL, model TEXT NOT NULL, region TEXT NOT NULL, source TEXT NOT NULL,
    calls INTEGER NOT NULL DEFAULT 1,
    input_tokens INTEGER, output_tokens INTEGER, cache_read_tokens INTEGER, cache_write_tokens INTEGER,
    cost REAL,
    key TEXT UNIQUE)"""  # key: only for imported rows, so importing twice doesn't count twice


def path(home: Path) -> Path:
    home = Path(home)
    root = home.parent.parent if home.parent.name == "profiles" else home  # one file for all agents
    return root / "plugin-data" / "aws-costs" / "usage.db"


def region_of(base_url: str) -> str:
    found = re.match(r"https://bedrock-runtime\.([a-z0-9-]+)\.amazonaws\.com(/|$)", str(base_url or ""))
    return found.group(1) if found else ""


def connect(home: Path) -> sqlite3.Connection:
    file = path(home)
    file.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(file, timeout=5)  # wait up to 5 s for the other program's turn
    db.execute(SCHEMA)
    return db


def record(home: Path, *, model: str, region: str, source: str, usage: dict | None,
           calls: int = 1, at: float | None = None, key: str | None = None) -> None:
    """usage: the four TOKENS counts (a missing one is 0), or None when AWS didn't report any."""
    counts = [None] * 4 if usage is None else [int(usage.get(t) or 0) for t in TOKENS]
    with closing(connect(home)) as db, db:
        db.execute(f"INSERT OR REPLACE INTO calls (at, model, region, source, calls, {', '.join(TOKENS)}, key) "
                   "VALUES (?,?,?,?,?,?,?,?,?,?)", (at or time.time(), model, region, source, calls, *counts, key))
