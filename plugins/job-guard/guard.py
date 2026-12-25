"""What a scheduled job may do, enforced in code. One file, no Hermes imports: other plugins and the web server load it too.

A PASS belongs to one run of one job. The web server writes it before the run starts and closes it at the end. It names
the job's Hermes session; specialists get their own sessions, which are linked to it when they start (subagent_start),
or found through Hermes's own list of sessions.

`may` is what the user said yes to, a list of:
  {"app": "email", "to": ["ann@example.com"], "most": 1}            send emails, only to these addresses
  {"app": "files", "do": ["add", "change", "trash"], "in": "notes", "most": 10}
  {"app": "mailbox" | "calendar" | "drive" | "money" | "planner", "do": [...], "most": 10}     calendar also "to": guests
`most` counts per run. Reading needs no entry. What isn't in here can't be allowed at all: commands, scripts, making or
changing jobs, Gmail rules, spam, deleting from the money notebook.
"""
from __future__ import annotations

import json
import re
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Optional

FILE = Path("argus") / "passes.db"
SCHEMA = """
CREATE TABLE IF NOT EXISTS passes (session TEXT PRIMARY KEY, run INTEGER NOT NULL, may TEXT NOT NULL, ends REAL NOT NULL, open INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS used (run INTEGER NOT NULL, entry INTEGER NOT NULL, n INTEGER NOT NULL, PRIMARY KEY (run, entry));
CREATE TABLE IF NOT EXISTS log (id INTEGER PRIMARY KEY AUTOINCREMENT, run INTEGER NOT NULL, tool TEXT NOT NULL, what TEXT NOT NULL, ok INTEGER NOT NULL);
"""
READ = frozenset("""kb_list kb_read kb_search news_headlines weather_forecast fs_list fs_read drive_search drive_read drive_report
calendar_events calendar_free mail_search mail_read mail_waiting mail_list money_list money_overview money_trends money_plan money_bills money_afford
planner_find job_list web_search web_extract skills_list skill_view todo_list tool_search tool_describe""".split())
READERS = ("research", "knowledge", "news", "weather", "drive", "calendar", "email", "finance")  # specialists a job may always ask
APPS = {"email": (), "mailbox": ("add", "change", "trash"), "calendar": ("add", "change", "trash"), "drive": ("add", "change", "trash"),
        "files": ("add", "change", "trash"), "money": ("add", "change"), "planner": ("add", "change")}
TOOLS = {  # tool -> (app, what it does). None = depends on the arguments, see _verbs
    "mail_send": ("email", "send"), "mail_draft": ("mailbox", "add"), "mail_sort": ("mailbox", None),
    "calendar_add": ("calendar", "add"), "calendar_change": ("calendar", "change"), "calendar_delete": ("calendar", "trash"), "calendar_reply": ("calendar", "change"),
    "drive_create": ("drive", "add"), "drive_create_folder": ("drive", "add"), "drive_copy": ("drive", "add"), "drive_backup": ("drive", "add"), "drive_restore": ("drive", "add"),
    "drive_edit_doc": ("drive", "change"), "drive_edit_sheet": ("drive", "change"), "drive_move": ("drive", "change"), "drive_trash": ("drive", "trash"),
    "fs_mkdir": ("files", "add"), "fs_write": ("files", None), "fs_move": ("files", "change"), "fs_delete": ("files", "trash"),
    "money_add": ("money", "add"), "money_export": ("money", "add"), "money_change": ("money", "change"), "money_budget": ("money", "change"),
    "money_bill": ("money", "change"), "money_goal": ("money", "change"), "money_people": ("money", "change"),
    "planner_add": ("planner", "add"), "planner_change": ("planner", "change")}
GOOGLE = ("mail_", "calendar_", "drive_")  # counted after their plan is checked (plugins/drive/permission.py), the others here
MANY = {"emails", "events", "entries", "todos", "budgets", "thread_ids", "event_ids", "file_ids", "ids"}
EMAIL = re.compile(r"[A-Za-z0-9._%+'-]{1,64}@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")
MOST, MAX_TO = 50, 20
STOP = " Don't try it another way. Do the rest of the job, and say in your report what you left out and why."
CRON = "job-guard blocked '{tool}': scheduled jobs are made with job_add, which shows the user an example and asks them. Use job_add, job_list and job_change."


# ---------------------------------------------------------------- what a yes can say

def _folder(value) -> str:
    text = str(value or "").replace("\\", "/").strip().strip("/")
    text = re.sub(r"^(storage/)+", "", text + "/", flags=re.I).strip("/")
    parts = [p for p in text.split("/") if p not in ("", ".")]
    if ".." in parts or any(p.startswith(".") or ":" in p for p in parts):
        raise ValueError(f"'{value}' is not a folder in storage")
    return "/".join(parts)


def check_may(value) -> list[dict]:
    """`may` in its one spelling, or ValueError with what is wrong."""
    if value in (None, ""):
        return []
    if not isinstance(value, list) or len(value) > 10 or not all(isinstance(x, dict) for x in value):
        raise ValueError("may must be a list of at most 10 permissions")
    out = []
    for x in value:
        app = str(x.get("app") or "").lower()
        if app not in APPS:
            raise ValueError(f"may: app must be one of {', '.join(APPS)}")
        if any(o["app"] == app for o in out):
            raise ValueError(f"may: '{app}' is in the list twice: put it into one entry")
        most = x.get("most", 1 if app == "email" else 10)
        if isinstance(most, bool) or not isinstance(most, int) or not 1 <= most <= MOST:
            raise ValueError(f"may: most is a whole number from 1 to {MOST}: how many per run")
        entry: dict = {"app": app, "most": most}
        to = x.get("to") or []
        to = list(dict.fromkeys(str(a).strip().lower() for a in (to if isinstance(to, list) else [to])))
        if to and app not in ("email", "calendar"):
            raise ValueError("may: to is only for email and calendar")
        if any(not EMAIL.fullmatch(a) for a in to) or len(to) > MAX_TO:
            raise ValueError(f"may: to must be up to {MAX_TO} complete email addresses. Never guess one")
        if app == "email" and not to:
            raise ValueError("may: email needs to: the exact addresses it may send to")
        if to:
            entry["to"] = to
        if app != "email":
            do = x.get("do") or []
            do = do if isinstance(do, list) else [do]
            if not do or any(d not in APPS[app] for d in do):
                raise ValueError(f"may: do for {app} must be one or more of {', '.join(APPS[app])}")
            entry["do"] = [d for d in APPS[app] if d in do]
        if x.get("in") and app != "files":
            raise ValueError("may: in is only for files")
        if app == "files":
            entry["in"] = _folder(x.get("in"))
        out.append(entry)
    return out


WORDS = {"mailbox": {"add": "save drafts", "change": "sort emails (archive, label, star, mark)", "trash": "move emails to the trash"},
         "calendar": {"add": "add events", "change": "change events and answer invitations", "trash": "delete events"},
         "drive": {"add": "add files and folders", "change": "change, move and rename files", "trash": "move files to the trash"},
         "files": {"add": "add files and folders", "change": "change, move and rename files", "trash": "move files to the trash"},
         "money": {"add": "write down entries", "change": "change entries, budgets, bills and goals"},
         "planner": {"add": "add to-dos", "change": "change, tick off and delete to-dos"}}
WHERE = {"mailbox": "in your Gmail", "calendar": "in your Google Calendar", "drive": "anywhere in your Google Drive", "money": "in your finance notebook", "planner": "in your Planner"}


def _join(items) -> str:
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def says(may: list[dict]) -> list[str]:
    """Each permission in plain words, for the card and the page."""
    out = []
    for m in may:
        if m["app"] == "email":
            out.append(f"Send {'one email' if m['most'] == 1 else 'up to ' + str(m['most']) + ' emails'} from your Gmail, only to {_join(m['to'])}")
            continue
        where = (f"in storage/{m['in']}" if m["in"] else "anywhere in storage") if m["app"] == "files" else WHERE[m["app"]]
        words = _join(WORDS[m["app"]][d] for d in m["do"])
        out.append(f"{words[:1].upper()}{words[1:]} {where}, at most {m['most']}" + (f". Google may email only {_join(m['to'])}" if m.get("to") else ""))
    return out


def outside(may: list[dict]) -> list[str]:
    """Everybody else this can write to."""
    return list(dict.fromkeys(a for m in may for a in m.get("to", [])))


# ---------------------------------------------------------------- one tool call against it

def _verbs(tool: str, args: dict) -> list[str]:
    app, verb = TOOLS[tool]
    if verb:
        return [verb]
    if tool == "fs_write":
        return ["add" if str(args.get("mode") or "create") == "create" else "change"]
    actions = args.get("actions")  # mail_sort
    actions = [str(a) for a in (actions if isinstance(actions, list) else [actions]) if a]
    return ["never"] if "spam" in actions else sorted({"trash" if a == "trash" else "change" for a in actions}) or ["change"]


def _count(args: dict) -> int:
    return max([len(v) for k, v in args.items() if k in MANY and isinstance(v, list)] or [1]) or 1


def _inside(args: dict, folder: str) -> bool:
    paths = [args[k] for k in ("file", "folder", "path", "source", "destination") if args.get(k)]
    try:
        clean = [_folder(p).lower() for p in paths]
    except ValueError:
        return False
    return bool(clean) and all(not folder or p == folder.lower() or p.startswith(folder.lower() + "/") for p in clean)


def _what(tool: str, args: dict) -> str:
    """One line for the run's history. From the arguments, so it is short and says only what was asked for."""
    if tool == "mail_send":
        mails = args.get("emails") if isinstance(args.get("emails"), list) else [args.get("emails")]
        return "Sent " + _join([f"'{m.get('subject') or 'a reply'}' to {', '.join(m.get('to') or []) or 'its sender'}" for m in mails if isinstance(m, dict)] or ["an email"])
    app, _ = TOOLS[tool]
    name = next((str(args[k]) for k in ("title", "file", "path", "name", "new_name") if args.get(k)), "")
    if tool == "fs_move":
        name = f"{args.get('source')} to {args.get('destination')}"
    elif tool == "fs_mkdir":
        name = str(args.get("folder") or "")
    many = _count(args)
    verbs = _verbs(tool, args)
    done = {"add": "Added", "change": "Changed", "trash": "Moved to the trash", "never": "Changed"}
    words = " and ".join(done[v] for v in verbs)
    if tool == "fs_move":
        words = "Moved"
    thing = {"mailbox": "email", "calendar": "event", "drive": "Drive file", "files": "file", "money": "entry", "planner": "to-do"}[app]
    return f"{words}: {name or (f'{many} {thing}s' if many > 1 else f'1 {thing}')}"[:300]


class Guard:
    def __init__(self, home: Path):
        self.home, self.path = Path(home), Path(home) / FILE

    @contextmanager
    def _open(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        con.row_factory = sqlite3.Row
        try:
            con.executescript(SCHEMA)
            con.execute("BEGIN IMMEDIATE")
            yield con
            con.execute("COMMIT")
        except BaseException:
            if con.in_transaction:
                con.execute("ROLLBACK")
            raise
        finally:
            con.close()

    # ---------------------------------------------------------------- the web server

    def issue(self, run: int, session: str, may: list[dict], seconds: float) -> None:
        with self._open() as con:
            con.execute("DELETE FROM passes WHERE ends < ?", (time.time() - 90 * 86400,))
            con.execute("INSERT INTO passes VALUES (?,?,?,?,1)", (session, run, json.dumps(check_may(may)), time.time() + seconds))

    def close(self, run: int) -> None:
        """The run is over. Its sessions stay known, so nothing left running can do anything any more."""
        with self._open() as con:
            con.execute("UPDATE passes SET open = 0 WHERE run = ?", (run,))

    def log(self, run: int) -> list[dict]:
        with self._open() as con:
            return [dict(r) for r in con.execute("SELECT tool, what, ok FROM log WHERE run = ? ORDER BY id", (run,))]

    # ---------------------------------------------------------------- the hooks

    def child(self, parent: str, child: str) -> None:
        if not self.path.exists() or not parent or not child:
            return
        with self._open() as con:
            con.execute("INSERT OR IGNORE INTO passes SELECT ?, run, may, ends, open FROM passes WHERE session = ?", (child, parent))

    def _parent(self, session: str) -> str:
        """From Hermes's own list. A long conversation goes on in a new session, with the old one as its parent."""
        db = self.home / "state.db"
        if not db.exists():
            return ""
        con = sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True, timeout=5)
        try:
            found = con.execute("SELECT parent_session_id FROM sessions WHERE id = ?", (session,)).fetchone()
            return (found[0] if found else "") or ""
        finally:
            con.close()

    def look(self, session: str) -> Optional[dict]:
        """The pass of this session, or None: not a job, so nothing here applies."""
        if not self.path.exists():
            return None
        with self._open() as con:
            find = lambda s: con.execute("SELECT * FROM passes WHERE session = ?", (s,)).fetchone()  # noqa: E731
            found = find(session)
            if found is None:
                if not con.execute("SELECT 1 FROM passes WHERE open = 1 AND ends > ?", (time.time(),)).fetchone():
                    return None  # no job is running, so this can't be one
                if not session:
                    raise PermissionError("a scheduled job is running, and this call doesn't say which conversation it belongs to")
                up = session
                for _ in range(4):
                    up = self._parent(up)
                    if not up or (found := find(up)):
                        break
                if found is None:
                    return None
                con.execute("INSERT OR IGNORE INTO passes VALUES (?,?,?,?,?)", (session, found["run"], found["may"], found["ends"], found["open"]))
        return {**dict(found), "may": json.loads(found["may"])}

    def _problem(self, p: dict, tool: str, args: dict, people=None, count: bool = True) -> tuple[str, int, int]:
        """("" or why not, which entry allows it, how many it is). count: also look at what this run did before. Each tool is counted in
        ONE place, and only that place may look: Hermes runs the plugins in any order, so the other one may see this same call as used."""
        if not p["open"] or p["ends"] < time.time():
            return "its time is over", -1, 0
        if tool in READ:
            return "", -1, 0
        if tool == "delegate_task":
            tasks = args.get("tasks")
            if args.get("action") or not isinstance(tasks, list) or not tasks:
                return "a job only delegates with tasks", -1, 0
            allowed = {*READERS, *(["files"] if any(m["app"] == "files" for m in p["may"]) else [])}
            bad = [str(t.get("profile") if isinstance(t, dict) else t) for t in tasks if not isinstance(t, dict) or t.get("profile") not in allowed]
            return (f"it may not ask '{bad[0]}'" + (" (nothing in storage may be changed; to read notes, ask knowledge)" if bad[0] == "files" else "") if bad else ""), -1, 0
        if tool not in TOOLS:
            return f"'{tool}' is never allowed in a scheduled job", -1, 0
        app, verbs, n = TOOLS[tool][0], _verbs(tool, args), _count(args)
        i = next((i for i, m in enumerate(p["may"]) if m["app"] == app), None)
        if i is None:
            return ("it may not send emails" if app == "email" else f"it may not change anything {WHERE.get(app, 'in storage')}"), -1, n
        m = p["may"][i]
        if app != "email" and any(v not in m["do"] for v in verbs):
            return f"the user only allowed: {_join(says([m]))}", i, n
        if app == "files" and not _inside(args, m["in"]):
            return f"only files in storage/{m['in']} may be changed", i, n
        named = people if people is not None else _named(args)
        bad = [a for a in named if str(a).strip().lower() not in m.get("to", [])]
        if bad:
            return f"it may not write to {', '.join(map(str, bad))[:200]}", i, n
        used = None
        if count:
            with self._open() as con:
                used = con.execute("SELECT n FROM used WHERE run = ? AND entry = ?", (p["run"], i)).fetchone()
        if (used[0] if used else 0) + n > m["most"]:
            return f"that would be more than the {m['most']} per run the user allowed", i, n
        return "", i, n

    def _reserve(self, p: dict, i: int, n: int) -> bool:
        with self._open() as con:
            con.execute("INSERT OR IGNORE INTO used VALUES (?,?,0)", (p["run"], i))
            return con.execute("UPDATE used SET n = n + ? WHERE run = ? AND entry = ? AND n + ? <= ?", (n, p["run"], i, n, p["may"][i]["most"])).rowcount == 1

    def _refuse(self, p: dict, tool: str, args: dict, why: str) -> str:
        if tool in TOOLS:  # something the job wanted: the user hears about it
            with self._open() as con:
                con.execute("INSERT INTO log (run, tool, what, ok) VALUES (?,?,?,0)", (p["run"], tool, why))
        return f"job-guard blocked '{tool}': this is a scheduled job, and {why}." + STOP

    def before(self, session: str, tool: str, args: Optional[dict]) -> Optional[str]:
        """None = go ahead; otherwise the message for the blocked call."""
        if tool.startswith("cronjob"):
            return CRON.format(tool=tool)
        p = self.look(session)
        if p is None:
            return None
        args = args if isinstance(args, dict) else {}
        if tool == "tool_call":  # Hermes's wrapper for tools it keeps out of sight. It asks again for each one inside: only that counts
            calls = args.get("calls")
            inside = calls if isinstance(calls, list) else [args]
            for c in inside:
                name, given = (str(c.get("name") or ""), c.get("arguments")) if isinstance(c, dict) else ("", None)
                if why := self._problem(p, name, given if isinstance(given, dict) else {}, count=False)[0]:
                    return self._refuse(p, name or tool, given if isinstance(given, dict) else {}, why)
            return None
        why, i, n = self._problem(p, tool, args, count=not tool.startswith(GOOGLE))
        if not why and i >= 0 and not tool.startswith(GOOGLE) and not self._reserve(p, i, n):
            why = f"that would be more than the {p['may'][i]['most']} per run the user allowed"
        return self._refuse(p, tool, args, why) if why else None

    def covers(self, session: str, tool: str, args: Optional[dict], people=None, n: int = 1) -> Optional[str]:
        """For a tool that would ask the user: None = no job, so ask. "" = the yes of the job covers it. Otherwise why not.
        people: everybody Google would email, worked out by the tool itself, also the ones the model didn't name."""
        p = self.look(session)
        if p is None:
            return None
        args = args if isinstance(args, dict) else {}
        why, i, _ = self._problem(p, tool, args, people, count=tool.startswith(GOOGLE))
        if not why and tool.startswith(GOOGLE) and not self._reserve(p, i, n):
            why = f"that would be more than the {p['may'][i]['most']} per run the user allowed"
        return self._refuse(p, tool, args, why) if why else ""

    def after(self, session: str, tool: str, args: Optional[dict], result) -> None:
        """Writes down what was really done. A failed call gives its place back, but not one that reached Google: it may have worked."""
        if tool not in TOOLS or (p := self.look(session)) is None:
            return
        args = args if isinstance(args, dict) else {}
        try:
            data = json.loads(result) if isinstance(result, str) else result
        except ValueError:
            data = None
        failed = not isinstance(data, dict) or bool(data.get("error"))
        i = next((i for i, m in enumerate(p["may"]) if m["app"] == TOOLS[tool][0]), None)
        if i is None:
            return
        with self._open() as con:
            if not failed:
                con.execute("INSERT INTO log (run, tool, what, ok) VALUES (?,?,?,1)", (p["run"], tool, _what(tool, args)))
            elif not tool.startswith(GOOGLE):
                con.execute("UPDATE used SET n = MAX(0, n - ?) WHERE run = ? AND entry = ?", (_count(args), p["run"], i))


def _named(args: dict) -> list[str]:
    """Every address the model itself wrote into the call."""
    out: list[str] = []

    def walk(value, key=""):
        if isinstance(value, dict):
            for k, v in value.items():
                walk(v, k)
        elif isinstance(value, list):
            for v in value:
                walk(v, key)
        elif key in ("to", "cc", "bcc", "guests", "add_guests") and value:
            out.append(str(value))
    walk({k: v for k, v in args.items() if k != "to" or not isinstance(v, str) or "@" in v})
    return out
