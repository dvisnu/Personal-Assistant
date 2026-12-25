"""The scheduled jobs: what you said yes to, when it runs next, and what every run did.

A job is one of two kinds:
  email   a finished email, sent word for word at its time. No AI is involved.
  task    an instruction for Argus. It comes with an example you saw, and with `may`: what it is allowed to change.
The notebook lives in Hermes's own folder, not in storage/: no tool of Argus can write there, so a job can't appear, and
its permission can't grow, without your yes. The web server looks what is due (web/backend/jobs.py).
"""
from __future__ import annotations

import importlib.util
import json
import sqlite3
import sys
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable, Optional

if __package__:
    from . import dates
else:  # tests
    import dates


def _load_guard():
    name = "planner_job_guard"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parent.parent / "job-guard" / "guard.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


guard = _load_guard()
FILE = Path("argus") / "jobs.db"
SCHEMA = """
CREATE TABLE jobs (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, task TEXT NOT NULL, email TEXT NOT NULL, may TEXT NOT NULL,
  example TEXT NOT NULL, tell TEXT NOT NULL, date TEXT NOT NULL, time TEXT NOT NULL, rep TEXT NOT NULL, anchor INTEGER NOT NULL,
  state TEXT NOT NULL, created TEXT NOT NULL);
CREATE TABLE runs (id INTEGER PRIMARY KEY AUTOINCREMENT, job_id INTEGER NOT NULL, due TEXT NOT NULL, state TEXT NOT NULL, asked INTEGER NOT NULL,
  started TEXT, ended TEXT, session TEXT NOT NULL, text TEXT NOT NULL, problem TEXT NOT NULL, did TEXT NOT NULL, cost REAL, UNIQUE (job_id, due));
CREATE TABLE version (n INTEGER NOT NULL);
INSERT INTO version VALUES (1);
PRAGMA user_version = 1;
"""
MAX_TITLE, MAX_TASK, MAX_TEXT, MAX_JOBS = 100, 4000, 15_000, 50
RUNS_A_DAY = 20
LATE_OUTSIDE, LATE = timedelta(hours=1), timedelta(hours=12)  # later than this: ask first / don't run any more
STUCK = timedelta(minutes=40)
# on: waits for its time. paused. done: ran its only time. deleted: can be brought back.
STATES = ("on", "paused", "done", "deleted")
# queued -> running -> done | check (it wanted more than it may) | failed.  asks: too late to go ahead alone. missed. skipped.


def _line(value, name: str, most: int) -> str:
    text = " ".join("".join(c if c.isprintable() else " " for c in str(value or "")).split())
    if not text:
        raise ValueError(f"{name} is missing")
    if len(text) > most:
        raise ValueError(f"{name} is longer than {most:,} characters")
    return text


def _long(value, name: str, most: int = MAX_TEXT) -> str:
    text = "".join(c for c in str(value or "").replace("\r\n", "\n") if c.isprintable() or c in "\n\t").strip()
    if not text:
        raise ValueError(f"{name} is missing")
    if len(text) > most:
        raise ValueError(f"{name} is longer than {most:,} characters")
    return text


def _people(value, name: str) -> list[str]:
    value = value if isinstance(value, list) else [value] if value else []
    out = list(dict.fromkeys(str(v).strip() for v in value))
    bad = next((v for v in out if not guard.EMAIL.fullmatch(v)), None)
    if bad is not None:
        raise ValueError(f"{name}: '{bad[:60]}' is not an email address. Never guess one: ask the user, or let the email specialist look for it")
    return out


def when_words(d: str, time: str, rep: str, today: date) -> str:
    """'Every day at 14:00, first today' / 'Today at 14:00'"""
    x = dates.day(d)
    name = "today" if x == today else "tomorrow" if x == today + timedelta(days=1) else f"{x:%A} {x.day} {x:%B}" + (f" {x.year}" if x.year != today.year else "")
    return f"{dates.says(rep, x)} at {time}, first {name if name in ('today', 'tomorrow') else 'on ' + name}" if rep else f"{name[:1].upper()}{name[1:]} at {time}"


class Jobs:
    def __init__(self, home: Path, now: Callable[[], datetime] = datetime.now):
        self.path, self.now = Path(home) / FILE, now

    @contextmanager
    def _open(self, write: bool = False):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        con.row_factory = sqlite3.Row
        try:
            con.execute("BEGIN IMMEDIATE")
            if con.execute("PRAGMA user_version").fetchone()[0] == 0:
                for statement in SCHEMA.split(";"):
                    con.execute(statement)
            yield con
            if write:
                con.execute("UPDATE version SET n = n + 1")
            con.execute("COMMIT")
        except BaseException:
            if con.in_transaction:
                con.execute("ROLLBACK")
            raise
        finally:
            con.close()

    def _rows(self, sql: str, *args) -> list[dict]:
        if not self.path.exists():
            return []
        with self._open() as con:
            return [dict(r) for r in con.execute(sql, args)]

    def _stamp(self) -> str:
        return self.now().isoformat(timespec="seconds")

    def version(self) -> int:
        found = self._rows("SELECT n FROM version")
        return found[0]["n"] if found else 0

    # ---------------------------------------------------------------- making one

    def plan(self, a: dict) -> dict:
        """A complete, checked job from what was given. Saves nothing: the user is asked about exactly this."""
        now = self.now()
        rep, time = dates.repeat(a.get("repeat")), dates.clock(a.get("time"))
        first = dates.fits(dates.day(a["date"]) if a.get("date") else now.date(), rep)
        if datetime.fromisoformat(f"{first}T{time}") <= now:
            if a.get("date") and not rep:
                raise ValueError(f"{first} {time} is already over. It is {now:%Y-%m-%d %H:%M}")
            first = dates.after(first, rep or "day", first.day, now.date() if f"{now:%H:%M}" >= time else now.date() - timedelta(days=1))
        row = {"title": _line(a.get("title"), "title", MAX_TITLE), "task": "", "email": "", "may": "[]", "example": "", "tell": a.get("tell") or "",
               "date": first.isoformat(), "time": time, "rep": rep, "anchor": first.day, "state": "on", "created": self._stamp()}
        if bool(a.get("email")) == bool(a.get("task")):
            raise ValueError("give either email (a finished text, sent as it is) or task (an instruction to work out each time)")
        if a.get("email"):
            e = a["email"]
            if not isinstance(e, dict):
                raise ValueError("email must be an object with to, subject and body")
            mail = {"to": _people(e.get("to"), "to"), "cc": _people(e.get("cc"), "cc"), "bcc": _people(e.get("bcc"), "bcc"),
                    "subject": _line(e.get("subject"), "subject", 300), "body": _long(e.get("body"), "body")}
            if not mail["to"]:
                raise ValueError("to is missing: who should get it?")
            row["email"] = json.dumps(mail, ensure_ascii=False)
        else:
            row["task"], may = _line(a["task"], "task", MAX_TASK), guard.check_may(a.get("may"))
            if len(str(a.get("example") or "").strip()) < 20:
                raise ValueError("the example is missing. First do the task once now, with today's information and without sending or changing anything. "
                                 "Then call job_add again with the result as example: the finished email, or the list of what would be changed")
            row.update(may=json.dumps(may, ensure_ascii=False), example=_long(a["example"], "example"))
        if row["tell"] not in ("", "full", "short"):
            raise ValueError("tell is full or short")
        row["tell"] = row["tell"] or ("full" if row["task"] and not json.loads(row["may"]) else "short")
        if a.get("replaces") is not None:
            row["id"] = self._need(a["replaces"])["id"]
        return row

    def describe(self, row: dict) -> str:
        """The question. web/backend/hermes.py takes it apart again: the example comes last, after its mark, so nothing written in it can
        pose as one of these lines."""
        shown = self._show(row, [])
        lines = [f"{'change' if row.get('id') else 'schedule'} in your Planner: '{row['title']}'", f"When: {when_words(row['date'], row['time'], row['rep'], self.now().date())}."]
        if shown["email"]:
            e = shown["email"]
            lines.append("Sends this email as it is: To: " + ", ".join(e["to"]) + "".join(f". {n.capitalize()}: {', '.join(e[n])}" for n in ("cc", "bcc") if e[n]) + f". Subject: {e['subject']}")
        else:
            lines += [f"What Argus does: {row['task']}", *(f"May: {w}." for w in shown["may_words"])]
            if not shown["may_words"]:
                lines.append("May: only read and report to you.")
        lines.append(f"Your yes is for {'every run' if row['rep'] else 'this one time'}: Argus won't ask again. You can {'pause' if row['rep'] else 'change'} or delete it in the Planner.")
        if shown["outside"]:
            lines.append(f"Sends to these addresses without asking again: {', '.join(shown['outside'])}.")
        return "\n".join(lines) + ("\nText:\n" if shown["email"] else "\nExample:\n") + (shown["email"]["body"] if shown["email"] else row["example"])

    def save(self, row: dict) -> dict:
        with self._open(write=True) as con:
            if con.execute("SELECT COUNT(*) FROM jobs WHERE state IN ('on', 'paused')").fetchone()[0] >= MAX_JOBS and not row.get("id"):
                raise ValueError(f"there are {MAX_JOBS} jobs already: delete one first")
            if row.get("id"):
                sets = [k for k in row if k not in ("id", "created")]
                con.execute(f"UPDATE jobs SET {', '.join(f'{k} = ?' for k in sets)} WHERE id = ?", [row[k] for k in sets] + [row["id"]])
                key = row["id"]
            else:
                key = con.execute(f"INSERT INTO jobs ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values())).lastrowid
        return self.get(key)

    # ---------------------------------------------------------------- looking

    def _need(self, key) -> dict:
        found = self._rows("SELECT * FROM jobs WHERE id = ?", key) if isinstance(key, int) and not isinstance(key, bool) else []
        if not found:
            raise ValueError("that job isn't there")
        return found[0]

    def _show(self, row: dict, runs: list[dict]) -> dict:
        may, email = json.loads(row["may"]), json.loads(row["email"]) if row["email"] else None
        return {**{k: row.get(k) for k in ("id", "title", "task", "example", "tell", "date", "time", "rep", "state")}, "email": email, "may_words": guard.says(may),
                "outside": list(dict.fromkeys([*(email["to"] + email["cc"] + email["bcc"] if email else []), *guard.outside(may)])),
                "repeats": dates.says(row["rep"], dates.day(row["date"])), "next": f"{row['date']}T{row['time']}" if row["state"] == "on" else None, "runs": runs}

    @staticmethod
    def _run(r: dict) -> dict:
        return {**{k: r[k] for k in ("id", "job_id", "due", "state", "started", "ended", "text", "problem", "cost")}, "did": json.loads(r["did"])}

    def get(self, key) -> dict:
        row = self._need(key)
        return self._show(row, [self._run(r) for r in self._rows("SELECT * FROM runs WHERE job_id = ? ORDER BY due DESC, id DESC LIMIT 20", key)])

    def list(self, deleted: bool = False) -> list[dict]:
        rows = self._rows(f"SELECT * FROM jobs WHERE state {'=' if deleted else '!='} 'deleted' ORDER BY state != 'on', state != 'paused', date, time, id")
        return [self.get(r["id"]) for r in rows[:200]]

    # ---------------------------------------------------------------- changing

    def _set(self, key, **values) -> dict:
        self._need(key)
        with self._open(write=True) as con:
            con.execute(f"UPDATE jobs SET {', '.join(f'{k} = ?' for k in values)} WHERE id = ?", [*values.values(), key])
        return self.get(key)

    def pause(self, key) -> dict:
        if self._need(key)["state"] != "on":
            raise ValueError("this job isn't on")
        return self._set(key, state="paused")

    def _future(self, row: dict) -> dict:
        now = self.now()
        if datetime.fromisoformat(f"{row['date']}T{row['time']}") > now:
            return {"date": row["date"]}
        if not row["rep"]:
            raise ValueError("its time is over: give it a new day and time")
        d = dates.after(dates.day(row["date"]), row["rep"], row["anchor"], now.date() if f"{now:%H:%M}" >= row["time"] else now.date() - timedelta(days=1))
        return {"date": d.isoformat()}

    def resume(self, key) -> dict:
        """Goes on with the next time from now. What was missed meanwhile isn't made up for."""
        row = self._need(key)
        return self._set(key, state="on", **self._future(row))

    def when(self, key, a: dict) -> dict:
        """A new day, time or repeat. Also turns a job on that had ended."""
        row = self._need(key)
        rep = dates.repeat(a["repeat"]) if "repeat" in a else row["rep"]
        d = dates.fits(dates.day(a.get("date") or max(row["date"], self.now().date().isoformat())), rep)
        new = {"date": d.isoformat(), "time": dates.clock(a.get("time") or row["time"]), "rep": rep, "anchor": d.day}
        return self._set(key, **{**new, **self._future({**row, **new}), "state": "on" if row["state"] == "done" else row["state"]})

    def email(self, key, a: dict) -> dict:
        """The page only: you typed the new text yourself."""
        row = self._need(key)
        if not row["email"]:
            raise ValueError("this job writes its text each time: change it in the chat")
        old = json.loads(row["email"])
        plan = self.plan({"title": a.get("title") or row["title"], "time": "00:00", "repeat": "day", "email": {**old, **{k: a[k] for k in old if k in a}}})
        return self._set(key, email=plan["email"], title=plan["title"])

    def delete(self, key) -> dict:
        self._need(key)
        with self._open(write=True) as con:
            con.execute("UPDATE runs SET state = 'skipped', ended = ? WHERE job_id = ? AND state IN ('queued', 'asks')", (self._stamp(), key))
            con.execute("UPDATE jobs SET state = 'deleted' WHERE id = ?", (key,))
        return self.get(key)

    def restore(self, key) -> dict:
        """Back, but paused: it only runs again when you switch it on."""
        if self._need(key)["state"] != "deleted":
            raise ValueError("this job isn't deleted")
        return self._set(key, state="paused")

    # ---------------------------------------------------------------- the clock (web/backend/jobs.py)

    def _add_run(self, con, key: int, due: str, state: str, asked: bool = False, problem: str = "") -> Optional[int]:
        """None if this time is already in the list: a job never runs twice for the same moment."""
        ended = self._stamp() if state in ("missed", "failed") else None
        done = con.execute("INSERT OR IGNORE INTO runs (job_id, due, state, asked, ended, session, text, problem, did) VALUES (?,?,?,?,?,'','',?,'[]')", (key, due, state, asked, ended, problem))
        return done.lastrowid if done.rowcount == 1 else None

    def queue(self) -> list[dict]:
        """Everything whose time has come gets a run, once, and the job moves on to its next time. Returns the runs that need you."""
        now, need = self.now(), []
        for row in self._rows("SELECT * FROM jobs WHERE state = 'on' AND date || 'T' || time <= ? ORDER BY date, time, id", f"{now:%Y-%m-%dT%H:%M}"):
            due = datetime.fromisoformat(f"{row['date']}T{row['time']}")
            nxt = None
            if row["rep"]:
                nxt = dates.day(row["date"])
                while datetime.fromisoformat(f"{nxt}T{row['time']}") <= now:  # the PC was off: only the newest one counts
                    due = datetime.fromisoformat(f"{nxt}T{row['time']}")
                    nxt = dates.after(nxt, row["rep"], row["anchor"], nxt)
            state, problem = self._late(row, due)
            with self._open(write=True) as con:
                moved = con.execute("UPDATE jobs SET date = ?, state = ? WHERE id = ? AND state = 'on' AND date = ? AND time = ?",
                                    (nxt.isoformat() if nxt else row["date"], "on" if nxt else "done", row["id"], row["date"], row["time"]))
                if moved.rowcount != 1:
                    continue  # another copy of Argus was first, or you changed it just now
                if not (run := self._add_run(con, row["id"], due.isoformat(timespec="minutes"), state, problem=problem)):
                    continue
            if state == "asks":
                need.append(self.run(run))
        return need

    def _late(self, row: dict, due: datetime) -> tuple[str, str]:
        late, others = self.now() - due, bool(self._show(row, [])["outside"])
        if late > LATE_OUTSIDE and others:
            return "asks", "Your PC or Argus was off at that time. It writes to other people, so it waits for you."
        if late > LATE:
            return "missed" if row["rep"] else "asks", "Your PC or Argus was off at that time."
        return "queued", ""

    def still_good(self, run: dict) -> bool:
        """It may have waited in the queue for hours, because Hermes was down. Then the same rules count as for a PC that was off."""
        found = self._rows("SELECT asked FROM runs WHERE id = ?", run["id"])[0]
        state, problem = ("queued", "") if found["asked"] else self._late(self._need(run["job_id"]), datetime.fromisoformat(run["due"]))
        if state == "queued":
            return True
        with self._open(write=True) as con:
            con.execute("UPDATE runs SET state = ?, problem = ?, ended = ? WHERE id = ? AND state = 'queued'", (state, problem, self._stamp() if state == "missed" else None, run["id"]))
        return False

    def run_now(self, key) -> dict:
        row = self._need(key)
        if row["state"] == "deleted":
            raise ValueError("this job is deleted: bring it back first")
        if self._rows("SELECT 1 FROM runs WHERE job_id = ? AND state IN ('queued', 'running')", key):
            raise ValueError("it is running already")
        with self._open(write=True) as con:
            run = self._add_run(con, key, self._stamp(), "queued", asked=True)
        if not run:
            raise ValueError("it was started a moment ago")
        return self.run(run)

    def answer(self, run: int, yes: bool) -> dict:
        """You were asked about a late run."""
        with self._open(write=True) as con:
            done = con.execute("UPDATE runs SET state = ?, asked = 1, problem = '', ended = ? WHERE id = ? AND state = 'asks'", ("queued" if yes else "skipped", None if yes else self._stamp(), run))
            if done.rowcount != 1:
                raise ValueError("this one isn't waiting any more")
        return self.run(run)

    def run(self, run: int) -> dict:
        found = self._rows("SELECT * FROM runs WHERE id = ?", run)
        if not found:
            raise ValueError("that run isn't there")
        return self._run(found[0])

    def next_run(self) -> Optional[dict]:
        found = self._rows("SELECT * FROM runs WHERE state = 'queued' ORDER BY id LIMIT 1")
        return self._run(found[0]) if found else None

    def start(self, run: int) -> bool:
        """True for the first one who asks. Everything that can't be taken back happens after this."""
        midnight = f"{self.now():%Y-%m-%d}T00:00:00"
        with self._open(write=True) as con:
            if con.execute("SELECT COUNT(*) FROM runs WHERE started >= ?", (midnight,)).fetchone()[0] >= RUNS_A_DAY:
                con.execute("UPDATE runs SET state = 'failed', ended = ?, problem = ? WHERE id = ? AND state = 'queued'", (self._stamp(), f"There were {RUNS_A_DAY} runs today already: that is the limit, so a mistake can't get expensive.", run))
                return False
            return con.execute("UPDATE runs SET state = 'running', started = ? WHERE id = ? AND state = 'queued'", (self._stamp(), run)).rowcount == 1

    def session(self, run: int, session: str) -> None:
        with self._open() as con:
            con.execute("UPDATE runs SET session = ? WHERE id = ?", (session, run))

    def finish(self, run: int, state: str, text: str = "", problem: str = "", did=(), cost: Optional[float] = None) -> dict:
        with self._open(write=True) as con:
            con.execute("UPDATE runs SET state = ?, ended = ?, text = ?, problem = ?, did = ?, cost = ? WHERE id = ? AND state = 'running'",
                        (state, self._stamp(), text[:MAX_TEXT], problem[:1000], json.dumps(list(did)[:50], ensure_ascii=False), cost, run))
            con.execute("DELETE FROM runs WHERE ended < ?", ((self.now() - timedelta(days=180)).isoformat(timespec="seconds"),))
        return self.run(run)

    def clean_up(self, starting: bool = False) -> list[dict]:
        """Runs that were cut off. They aren't repeated: nobody knows how far they came."""
        limit = self._stamp() if starting else (self.now() - STUCK).isoformat(timespec="seconds")
        cut = self._rows("SELECT * FROM runs WHERE state = 'running' AND started <= ?", limit)
        return [self.finish(r["id"], "failed", problem="Argus was closed or stopped in the middle of it. Check what was already done before you run it again.") for r in cut]
