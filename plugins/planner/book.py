"""The planner's notebook: one SQLite file with your to-dos, every change to it, and undo.

Built like the Finance notebook (plugins/finance/book.py): two programs use it at the same time (Hermes for chat, the
web server for the page), and every change remembers each row before and after, so undo works for everything.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable, Optional

if __package__:
    from . import dates, words
else:  # tests
    import dates
    import words

FOLDER, FILE = ".planner", "planner.db"  # hidden: the File agent, search and the Drive backup leave it alone
LISTS = ("Personal", "Work", "Home")  # to start with. A new name makes a new list
VERSION = 1
SCHEMA = """
CREATE TABLE todos (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, note TEXT NOT NULL, date TEXT, time TEXT NOT NULL,
  remind INTEGER, rep TEXT NOT NULL, anchor INTEGER NOT NULL, list TEXT NOT NULL, done TEXT, source TEXT NOT NULL, created TEXT NOT NULL, armed TEXT NOT NULL);
CREATE INDEX by_day ON todos(done, date);
CREATE TABLE rang (todo_id INTEGER NOT NULL, at TEXT NOT NULL, claimed TEXT NOT NULL, PRIMARY KEY (todo_id, at));
CREATE TABLE mails (key TEXT PRIMARY KEY, todo_id INTEGER NOT NULL, at TEXT NOT NULL, remote TEXT NOT NULL, once TEXT NOT NULL);
CREATE TABLE settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE changes (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, label TEXT NOT NULL, rows TEXT NOT NULL, undone INTEGER NOT NULL DEFAULT 0);
PRAGMA user_version = 1;
"""
MAX_TITLE, MAX_NOTE, MAX_ITEMS, MAX_REMIND = 200, 5000, 50, 60 * 24 * 60
KEEP_CHANGES = 1000
TIMING = ("date", "time", "remind", "rep")  # a change to one of these sets the reminder again


def _text(value, name: str, most: int, lines: bool = False) -> str:
    text = str(value or "")
    text = "\n".join(line.rstrip() for line in text.splitlines()).strip() if lines else " ".join(text.split())
    text = "".join(c for c in text if c.isprintable() or c == "\n")
    if len(text) > most:
        raise ValueError(f"the {name} is longer than {most:,} characters")
    return text


class _Change:
    """Writes rows and remembers how they were."""

    def __init__(self, con: sqlite3.Connection):
        self.con, self.rows = con, []

    def row(self, key) -> Optional[dict]:
        found = self.con.execute("SELECT * FROM todos WHERE id = ?", (key,)).fetchone()
        return dict(found) if found else None

    def put(self, row: dict) -> int:
        before = self.row(row["id"]) if row.get("id") is not None else None
        row = {**(before or {}), **row}
        if row == before:
            return row["id"]
        done = self.con.execute(f"INSERT OR REPLACE INTO todos ({','.join(row)}) VALUES ({','.join('?' * len(row))})", list(row.values()))
        key = row.get("id") or done.lastrowid
        self.rows.append([key, before, self.row(key)])
        return key

    def drop(self, key) -> None:
        before = self.row(key)
        if before:
            self.con.execute("DELETE FROM todos WHERE id = ?", (key,))
            self.rows.append([key, before, None])


class Planner:
    def __init__(self, root: Path, now: Callable[[], datetime] = datetime.now):
        """root: the storage folder. The file is made at the first use."""
        self.root, self.path, self.now = Path(root), Path(root) / FOLDER / FILE, now

    @property
    def today(self) -> date:
        return self.now().date()

    @contextmanager
    def _open(self, write: bool = False):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        con.row_factory = sqlite3.Row
        try:
            if con.execute("PRAGMA user_version").fetchone()[0] == 0:
                con.execute("BEGIN IMMEDIATE")
                if con.execute("PRAGMA user_version").fetchone()[0] == 0:  # the other program may have been first
                    for statement in SCHEMA.split(";"):
                        con.execute(statement)
                con.execute("COMMIT")
            if con.execute("PRAGMA user_version").fetchone()[0] > VERSION:
                raise ValueError("this planner was made by a newer Argus: update Argus first")
            con.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield con
            con.execute("COMMIT")
        except BaseException:
            if con.in_transaction:
                con.execute("ROLLBACK")
            raise
        finally:
            con.close()

    def _rows(self, sql: str, *args) -> list[dict]:
        with self._open() as con:
            return [dict(r) for r in con.execute(sql, args)]

    def _change(self, label: str, work: Callable[[_Change], object]) -> tuple[Optional[int], object]:
        """Everything in `work` happens, or nothing. Returns (number for undo or None, what work returned)."""
        with self._open(write=True) as con:
            c = _Change(con)
            result = work(c)
            once: dict = {}  # a row changed twice counts as one step
            for key, before, after in c.rows:
                once[key] = [key, once[key][1] if key in once else before, after]
            rows = [r for r in once.values() if r[1] != r[2]]
            if not rows:
                return None, result
            done = con.execute("INSERT INTO changes (at, label, rows) VALUES (?,?,?)", (self.now().isoformat(timespec="seconds"), label, json.dumps(rows, ensure_ascii=False)))
            con.execute("DELETE FROM changes WHERE id <= ?", (done.lastrowid - KEEP_CHANGES,))
            return done.lastrowid, result

    def version(self) -> int:
        """Goes up with every change, also with an undo. The page asks for it to see whether chat changed something."""
        found = self._rows("SELECT COALESCE(MAX(id), 0) AS a, COALESCE(SUM(undone), 0) AS b FROM changes")[0]
        return found["a"] * 1000 + found["b"]

    # ---------------------------------------------------------------- lists

    def lists(self) -> list[str]:
        used = [r["list"] for r in self._rows("SELECT DISTINCT list FROM todos WHERE list != '' ORDER BY list")]
        low = {u.lower() for u in used}
        return used + [n for n in LISTS if n.lower() not in low]

    def _list(self, name) -> str:
        text = _text(name, "list", 30).lstrip("#")
        return next((x for x in self.lists() if x.lower() == text.lower()), text)

    # ---------------------------------------------------------------- to-dos

    def _checked(self, a: dict, old: Optional[dict] = None) -> dict:
        """A complete row from what was given, on top of the old one. Only what is in `a` changes."""
        row = dict(old or {"title": "", "note": "", "date": None, "time": "", "remind": 0, "rep": "", "anchor": 0, "list": ""})
        if "title" in a or not old:
            row["title"] = _text(a.get("title"), "title", MAX_TITLE)
            if not row["title"]:
                raise ValueError("what is there to do? The title is missing")
        if "note" in a:
            row["note"] = _text(a["note"], "note", MAX_NOTE, lines=True)
        if "list" in a:
            row["list"] = self._list(a["list"])
        if "date" in a:
            row["date"] = dates.day(a["date"]).isoformat() if a["date"] else None
        if "time" in a:
            row["time"] = dates.clock(a["time"]) if a["time"] else ""
        if "rep" in a:
            row["rep"] = dates.repeat(a["rep"])
        if "remind" in a:
            r = a["remind"]
            if r is not None and (isinstance(r, bool) or not isinstance(r, int) or not 0 <= r <= MAX_REMIND):
                raise ValueError("remind is how many minutes before: 0 for at that time, null for no reminder")
            row["remind"] = r
        if not row["date"] and (row["time"] or row["rep"]):
            if "date" in a and old:  # the day was taken away: the rest goes with it
                row["time"] = row["rep"] = ""
            else:
                raise ValueError("a time or a repeat needs a day")
        if row["date"]:
            if row["rep"]:
                row["date"] = dates.fits(dates.day(row["date"]), row["rep"]).isoformat()
            if not old or "date" in a or "rep" in a:
                row["anchor"] = int(row["date"][8:])
        else:
            row["remind"] = None
        if not old or any(row[k] != old[k] for k in TIMING):
            row["armed"] = self._stamp()
        return row

    def _stamp(self) -> str:
        return self.now().isoformat(timespec="seconds")

    def _need(self, c: _Change, key) -> dict:
        row = c.row(key)
        if row is None:
            raise ValueError("that to-do isn't there any more")
        return row

    def read(self, text: str) -> dict:
        """What the words mean, without saving anything."""
        got = words.read(text, self.now(), self.lists())
        return {**got, **self._extra({**got, "done": None})}

    def add(self, items, source: str = "page") -> dict:
        """Items: {"text": "in plain words"} and/or title, date, time, remind, rep, list, note. Given fields win over the words."""
        if not isinstance(items, list) or not 1 <= len(items) <= MAX_ITEMS:
            raise ValueError(f"give 1 to {MAX_ITEMS} to-dos")
        rows = []
        for item in items:
            if not isinstance(item, dict):
                raise ValueError("each to-do must be an object")
            got = words.read(item["text"], self.now(), self.lists()) if item.get("text") else {}
            if got and not got["date"] and not got["quiet"]:
                del got["remind"]  # the day may come from `item`: then it reminds you like any other
            rows.append({**self._checked({**got, **{k: v for k, v in item.items() if k != "text"}}), "done": None, "source": source, "created": self._stamp()})
        change, ids = self._change(f"Added {rows[0]['title']}" if len(rows) == 1 else f"Added {len(rows)} to-dos", lambda c: [c.put(r) for r in rows])
        return {"change": change, "todos": self._by_id(ids)}

    def change(self, key, a: dict) -> dict:
        def work(c: _Change):
            old = self._need(c, key)
            c.put(self._checked(a, old))
            return old["title"]
        change, _ = self._change("Changed a to-do", work)
        return {"change": change, "todos": self._by_id([key])}

    def done(self, ids, yes: bool = True) -> dict:
        """Ticks off. A repeating one moves to its next day, and what you did stays in the list of done ones."""
        moved = []

        def work(c: _Change):
            for key in self._ids(ids):
                row = self._need(c, key)
                if bool(row["done"]) == yes:
                    continue
                now = self._stamp()
                if yes and row["rep"]:
                    copy = {**row, "rep": "", "remind": None, "done": now}
                    del copy["id"]
                    c.put(copy)
                    nxt = dates.after(dates.day(row["date"]), row["rep"], row["anchor"], self.today if row["date"] < self.today.isoformat() else dates.day(row["date"]))
                    c.put({"id": key, "date": nxt.isoformat(), "armed": now})
                    moved.append(key)
                else:
                    c.put({"id": key, "done": now if yes else None, **({} if yes else {"armed": now})})
        change, _ = self._change("Ticked off" if yes else "Not done after all", work)
        return {"change": change, "next": self._by_id(moved)}

    def delete(self, ids) -> dict:
        def work(c: _Change):
            titles = [self._need(c, k)["title"] for k in self._ids(ids)]
            for k in self._ids(ids):
                c.drop(k)
            return titles
        change, titles = self._change("Deleted to-dos", work)
        return {"change": change, "deleted": titles}

    def clear_done(self) -> dict:
        return self.delete([r["id"] for r in self._rows("SELECT id FROM todos WHERE done IS NOT NULL ORDER BY id")][:5000] or [0])

    def since(self, at: str) -> dict:
        """The changes made since then that can still be undone: after a chat answer the page offers Undo for them."""
        start = datetime.fromisoformat(at.replace("Z", "+00:00"))
        start = start.astimezone().replace(tzinfo=None) if start.tzinfo else start  # the browser says UTC, the notebook local time
        rows = self._rows("SELECT id, label FROM changes WHERE undone = 0 AND at >= ? ORDER BY id DESC LIMIT 20", start.isoformat(timespec="seconds"))
        return {"changes": rows}

    def undo(self, change=None) -> dict:
        """Takes back one change (the last one by default). Refuses if a to-do was changed again since: that would lose the newer change."""
        with self._open(write=True) as con:
            found = con.execute("SELECT * FROM changes WHERE undone = 0 AND id = ?", (change,)).fetchone() if change else con.execute("SELECT * FROM changes WHERE undone = 0 ORDER BY id DESC LIMIT 1").fetchone()
            if found is None:
                raise ValueError("there is nothing to undo" if not change else "that was already undone")
            c = _Change(con)
            rows = json.loads(found["rows"])
            for key, _, after in rows:
                if c.row(key) != after:
                    raise ValueError("it was changed again since then, so it can't be undone. Change it by hand")
            for key, before, _ in rows:
                c.drop(key)
                if before:
                    c.put(before)
            con.execute("UPDATE changes SET undone = 1 WHERE id = ?", (found["id"],))
        return {"undone": found["label"]}

    @staticmethod
    def _ids(ids) -> list[int]:
        ids = ids if isinstance(ids, list) else [ids]
        if not ids or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
            raise ValueError("say which to-dos: a list of their ids")
        return list(dict.fromkeys(ids))

    # ---------------------------------------------------------------- looking

    def _extra(self, t: dict) -> dict:
        """What the page and the agent shouldn't have to work out themselves."""
        now, at = self.now(), dates.moment(t["date"], t["time"], t["remind"]) if t["date"] and t["remind"] is not None else None
        due = datetime.fromisoformat(f"{t['date']}T{t['time'] or '23:59'}") if t["date"] else None
        return {"late": bool(due and not t["done"] and (due < now if t["time"] else t["date"] < now.date().isoformat())),
                "remind_at": at.isoformat(timespec="minutes") if at and not t["done"] else None,
                "repeats": dates.says(t["rep"], dates.day(t["date"]) if t["date"] else None)}

    def _show(self, row: dict) -> dict:
        return {**{k: v for k, v in row.items() if k not in ("anchor", "source", "created", "armed")}, **self._extra(row)}

    def _by_id(self, ids) -> list[dict]:
        rows = {r["id"]: r for r in self._rows(f"SELECT * FROM todos WHERE id IN ({','.join('?' * len(ids))})", *ids)} if ids else {}
        return [self._show(rows[i]) for i in ids if i in rows]

    def find(self, text: str = "", start: str = "", end: str = "", list_: str = "", done: bool = False, limit: int = 100) -> dict:
        """Open to-dos (or done ones), the next one first. start/end: days, inclusive."""
        where, args = ["done IS NOT NULL" if done else "done IS NULL"], []
        if start:
            where.append("date >= ?"), args.append(dates.day(start).isoformat())
        if end:
            where.append("date <= ?"), args.append(dates.day(end).isoformat())
        if list_:
            where.append("lower(list) = ?"), args.append(list_.lstrip("#").lower())
        rows = self._rows(f"SELECT * FROM todos WHERE {' AND '.join(where)} ORDER BY {'done DESC, id DESC' if done else "date IS NULL, date, time = '', time, id"}", *args)
        want = str(text or "").lower().split()
        rows = [r for r in rows if all(w in f"{r['title']} {r['note']} {r['list']}".lower() for w in want)]
        return {"todos": [self._show(r) for r in rows[:limit]], "total": len(rows)}

    # ---------------------------------------------------------------- reminders (web/backend/reminders.py asks)

    @staticmethod
    def _bells(t: dict, start: datetime, end: datetime):
        """Every (moment, day) this to-do reminds you in (start, end]. A repeating one goes on ringing, also if you never tick it off."""
        first, lead = dates.day(t["date"]), timedelta(minutes=t["remind"])
        d, near = first, (start + lead).date() - timedelta(days=1)
        if t["rep"] and d < near:
            d = dates.after(first, t["rep"], t["anchor"], near)
        while (at := dates.moment(d.isoformat(), t["time"], t["remind"])) <= end:
            if at > start:
                yield at, d
            if not t["rep"]:
                return
            d = dates.after(first, t["rep"], t["anchor"], d)

    def _with_bell(self) -> list[dict]:
        return self._rows("SELECT * FROM todos WHERE done IS NULL AND date IS NOT NULL AND remind IS NOT NULL ORDER BY id")

    def due(self) -> list[dict]:
        """To-dos whose reminder time has come and that didn't ring yet: each once, with its newest moment.
        A time that was already over when you set it never rings."""
        now, out = self.now(), []
        rang = {(r["todo_id"], r["at"]) for r in self._rows("SELECT todo_id, at FROM rang")}
        for t in self._with_bell():
            start = datetime.fromisoformat(t["armed"])
            bells = list(self._bells(t, max(start, now - timedelta(days=400)) if t["rep"] else start, now))
            if bells and (t["id"], (at := bells[-1][0].isoformat(timespec="minutes"))) not in rang:
                out.append({**self._show(t), "at": at, "day": bells[-1][1].isoformat()})
        return sorted(out, key=lambda t: t["at"])

    def claim(self, todo_id: int, at: str) -> bool:
        """True for the first one who asks: two copies of Argus never remind twice."""
        with self._open(write=True) as con:
            con.execute("DELETE FROM rang WHERE claimed < ?", ((self.now() - timedelta(days=500)).isoformat(timespec="seconds"),))
            return con.execute("INSERT OR IGNORE INTO rang VALUES (?,?,?)", (todo_id, at, self._stamp())).rowcount == 1

    def release(self, todo_id: int, at: str) -> None:
        """It couldn't be shown: try again."""
        with self._open(write=True) as con:
            con.execute("DELETE FROM rang WHERE todo_id = ? AND at = ?", (todo_id, at))

    def ahead(self, days: int, most: int) -> list[dict]:
        """The next reminders, the nearest first."""
        now, out = self.now(), []
        for t in self._with_bell():
            out += [{"todo_id": t["id"], "title": t["title"], "time": t["time"], "at": at.isoformat(timespec="minutes"), "day": d.isoformat()}
                    for at, d in self._bells(t, max(now, datetime.fromisoformat(t["armed"])), now + timedelta(days=days))]
        return sorted(out, key=lambda b: (b["at"], b["todo_id"]))[:most]

    def mails(self) -> list[dict]:
        """Reminder emails that wait at the mail service. remote = its number there, "" while that isn't known yet.
        once = the word that keeps the service from sending it twice if we have to ask again."""
        return self._rows("SELECT * FROM mails ORDER BY at")

    def keep_mail(self, key: str, todo_id: int, at: str, remote: str, once: str) -> None:
        with self._open(write=True) as con:
            con.execute("INSERT OR REPLACE INTO mails VALUES (?,?,?,?,?)", (key, todo_id, at, remote, once))

    def drop_mail(self, key: str) -> None:
        with self._open(write=True) as con:
            con.execute("DELETE FROM mails WHERE key = ?", (key,))

    def note(self, name: str, default=None):
        """A setting of the page. Undo leaves it alone."""
        saved = self._rows("SELECT value FROM settings WHERE name=?", name)
        return json.loads(saved[0]["value"]) if saved else default

    def keep(self, name: str, value) -> None:
        with self._open(write=True) as con:
            con.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (name, json.dumps(value, ensure_ascii=False)))

    def state(self) -> dict:
        """Everything the page shows."""
        done = self.find(done=True, limit=50)
        return {"version": self.version(), "today": self.today.isoformat(), "now": f"{self.now():%H:%M}", "todos": self.find(limit=1000)["todos"],
                "done": done["todos"], "done_total": done["total"], "lists": self.lists(), "repeats": list(dates.REPEATS)}
