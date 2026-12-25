"""planner: to-dos and scheduled jobs in chat (the `planner` toolset). Argus uses these tools itself: no specialist needed.

  words.py   reads "tomorrow at 6, every week" (no AI)
  dates.py   days, times, repeats
  book.py    the to-dos, every change, undo
  jobs.py    the scheduled jobs and their runs

Asking first: making a job, and everything that lets one do more (switching it on, another time, running it now). Pausing
and deleting never ask. The hook leaves a ticket for that exact call and the tool refuses without one
(plugins/drive/permission.py).

Config: plugins.entries.planner.settings.root: <absolute path of storage/>
"""
from __future__ import annotations

import importlib.util
import json
import logging
import sys
from pathlib import Path

from . import dates
from .book import MAX_ITEMS, Planner
from .jobs import Jobs, guard, when_words

logger = logging.getLogger(__name__)


def _load_permission():
    """The same rules as for Drive, Calendar, Gmail and Finance: plugins/drive/permission.py."""
    full = "planner_shared_permission"
    if full not in sys.modules:
        spec = importlib.util.spec_from_file_location(full, Path(__file__).resolve().parent.parent / "drive" / "permission.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[full] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            del sys.modules[full]
            raise
    return sys.modules[full]


permission = _load_permission()


def _schema(name: str, description: str, properties: dict, required=()) -> dict:
    return {"name": name, "description": description, "parameters": {"type": "object", "properties": properties, "required": list(required)}}


def S(description: str, **more) -> dict:
    return {"type": "string", "description": description, **more}


REPEAT = S(f"One of: {', '.join(dates.REPEATS)}; or 'days 0,2' for named weekdays (Monday = 0). Empty: once.")
FIELDS = {"title": S("Short, in the user's words: 'Pay the hostel fees'."), "date": S("YYYY-MM-DD. Leave out if the user named no day."), "time": S("HH:MM, 24 hours. Leave out if the user named no time."),
          "remind": {"type": "integer", "description": "Minutes before. Default 0: at that time (09:00 if there is no time). -1: no reminder."},
          "repeat": REPEAT, "list": S("Personal, Work, Home, or one the user made."), "note": S("Details the user gave.")}
PEOPLE = {"type": "array", "items": {"type": "string"}, "description": "Email addresses. Never guess one."}
MAY = {"type": "array", "description": "Only for task: what it may CHANGE. As little as the task needs. Reading needs nothing. Leave out if it only reports to the user.", "items": {"type": "object", "required": ["app"], "properties": {
    "app": S("email = send emails from the user's Gmail. mailbox = drafts, sorting, trash.", enum=list(guard.APPS)),
    "do": {"type": "array", "items": {"type": "string", "enum": ["add", "change", "trash"]}, "description": "For every app but email."},
    "to": {**PEOPLE, "description": "email: the only addresses it may send to. calendar: the only guests Google may email."},
    "in": S("files only: the folder in storage it stays in. Empty: all of storage."), "most": {"type": "integer", "description": "How many per run. Default 1 email, 10 of the rest."}}}}

SCHEMAS = [
    _schema("planner_add", "Add to-dos to the user's Planner: things THEY will do, also 'remind me to...'. Reminds them by itself, by Windows notification and email. Saved at once, can be undone. All of a request in one call.", {
        "todos": {"type": "array", "description": f"1 to {MAX_ITEMS}.", "items": {"type": "object", "required": ["title"], "properties": FIELDS}}}, ["todos"]),
    _schema("planner_find", "The user's to-dos, the next one first, with their ids.", {
        "text": S("Words in the title, note or list."), "from": S("YYYY-MM-DD"), "to": S("YYYY-MM-DD"), "list": S("Only this list."), "done": {"type": "boolean", "description": "true: the ones already done."}}),
    _schema("planner_change", "Change to-dos: done, not_done, delete, or edit (give only what changes). A repeating one moves to its next day when done. Can be undone.", {
        "ids": {"type": "array", "items": {"type": "integer"}, "description": "From planner_find or planner_add."}, "action": S("", enum=["done", "not_done", "delete", "edit"]),
        **{k: v for k, v in FIELDS.items()}}, ["ids", "action"]),
    _schema("planner_undo", "Take back a change to the to-dos, with the number from its result.", {"change": {"type": "integer", "description": "The change number."}}, ["change"]),
    _schema("job_add", "Schedule something ARGUS does at a later time, once or repeating, also with nobody at the PC. Either email (a finished text, sent word for word) or task (worked out fresh each time: needs an example). "
            "Hermes shows the user everything and asks: don't ask yourself. The yes covers every run.", {
        "title": S("Short: 'Daily news to Ravi'."), "date": S("First day, YYYY-MM-DD. Leave out: the next time the clock shows `time`."), "time": S("HH:MM, 24 hours."), "repeat": REPEAT,
        "email": {"type": "object", "required": ["to", "subject", "body"], "description": "The complete email, for a text that is the same whenever it is sent.", "properties": {"to": PEOPLE, "cc": PEOPLE, "bcc": PEOPLE, "subject": S("Subject."), "body": S("The whole text, plain, with greeting and name.")}},
        "task": S("Complete instruction to yourself, which must make sense without this conversation: what to find or do, for whom, how long, which tone, and what to do if there is nothing."),
        "may": MAY,
        "example": S("With task. What this job would produce right now: do the work first (ask the specialists), WITHOUT sending or changing anything. The finished email with subject, the finished report, or the list of what would be changed."),
        "tell": S("What the user gets after each run. full = the whole result by email and notification. short = a notification. Default: full if it only reports to the user, else short.", enum=["full", "short"]),
        "replaces": {"type": "integer", "description": "To change what an existing job does: its id. Give everything again, with a new example."}}, ["title", "time"]),
    _schema("job_list", "The user's scheduled jobs with their ids, when they run next, what they may do, and how the last runs went.", {"id": {"type": "integer", "description": "One job, with the full text of its last runs."}}),
    _schema("job_change", "pause, delete, restore (back, but paused): at once. resume, run_now, or when (new date, time or repeat): Hermes asks the user. To change what a job does: job_add with replaces.", {
        "id": {"type": "integer", "description": "From job_list."}, "action": S("", enum=["pause", "resume", "when", "run_now", "delete", "restore"]), "date": S("With when."), "time": S("With when."), "repeat": REPEAT}, ["id", "action"]),
]
EMOJI = dict(zip([s["name"] for s in SCHEMAS], "✅ 🔎 ✏️ ↩️ ⏰ 📋 🔧".split()))


def _todo(a: dict) -> dict:
    if not isinstance(a, dict):
        raise ValueError("each to-do must be an object")
    out = {**{k: a[k] for k in ("title", "note", "date", "time", "remind", "list") if k in a}, **({"rep": a["repeat"]} if "repeat" in a else {})}
    if out.get("remind") == -1:
        out["remind"] = None
    return out


def _brief(job: dict, runs: int = 3, most: int = 300) -> dict:
    cut = lambda t: t if len(t) <= most else t[:most] + "..."  # noqa: E731
    return {**{k: job[k] for k in ("id", "title", "state", "next", "repeats", "may_words", "tell") if job[k]}, **({"task": job["task"]} if job["task"] else {"email": job["email"]}),
            "last_runs": [{k: cut(r[k]) if k == "text" else r[k] for k in ("due", "state", "text", "problem", "did") if r[k]} for r in job["runs"][:runs]]}


FREE = ("pause", "delete", "restore")  # a job does less, or nothing yet


def question(jobs: Jobs, tool: str, a: dict):
    """(card, plan) if this call must ask, None if not. Raises ValueError with the reason if the call is wrong."""
    if tool == "job_add":
        row = jobs.plan(a)
        return jobs.describe(row), row
    if tool != "job_change" or a.get("action") in FREE:
        return None
    job = jobs.get(a.get("id"))
    if a["action"] == "run_now":
        words = "Runs once now, besides its normal times."
    elif a["action"] == "resume":
        words = "Switches it on again."
    elif a["action"] == "when":
        if not any(a.get(k) for k in ("date", "time")) and "repeat" not in a:
            raise ValueError("say what changes: date, time or repeat")
        rep = dates.repeat(a["repeat"]) if "repeat" in a else job["rep"]
        words = "New time: " + when_words(dates.fits(dates.day(a.get("date") or max(job["date"], jobs.now().date().isoformat())), rep).isoformat(), dates.clock(a.get("time") or job["time"]), rep, jobs.now().date()) + "."
    else:
        raise ValueError("unknown action")
    may = [f"May: {w}." for w in job["may_words"]]
    others = [f"Sends to these addresses without asking again: {', '.join(job['outside'])}."] if job["outside"] else []
    body = f"\n{'Text' if job['email'] else 'Example'}:\n{job['email']['body'] if job['email'] else job['example']}"
    return "\n".join([f"{'run now' if a['action'] == 'run_now' else 'change'} in your Planner: '{job['title']}'", words, *may, *others]) + body, None


def run(book: Planner, jobs: Jobs, tool: str, a: dict, plan=None) -> dict:
    if tool == "planner_add":
        items = a.get("todos")
        return book.add([_todo(t) for t in (items if isinstance(items, list) else [items])], source="chat")
    if tool == "planner_find":
        found = book.find(a.get("text") or "", a.get("from") or "", a.get("to") or "", a.get("list") or "", a.get("done") is True)
        return {**found, "today": book.today.isoformat()}
    if tool == "planner_change":
        ids, action = a.get("ids") or [], a.get("action")
        if action in ("done", "not_done"):
            return book.done(ids, action == "done")
        if action == "delete":
            return book.delete(ids)
        fields = _todo(a)
        if action != "edit" or not fields:
            raise ValueError("say what to do: done, not_done, delete, or edit with what changes")
        if "title" in fields and len(ids) > 1:
            raise ValueError("a new title is for one to-do at a time")
        results = [book.change(i, fields) for i in book._ids(ids)]
        return {"change": results[0]["change"] if len(results) == 1 else None, "changes": [r["change"] for r in results], "todos": [t for r in results for t in r["todos"]]}
    if tool == "planner_undo":
        return book.undo(a.get("change"))
    if tool == "job_add":
        return {"scheduled": _brief(jobs.save(plan))}
    if tool == "job_list":
        return {"jobs": [_brief(jobs.get(a["id"]), 10, 4000)] if a.get("id") else [_brief(j) for j in jobs.list()], "now": f"{jobs.now():%Y-%m-%d %H:%M}"}
    act = {"pause": jobs.pause, "resume": jobs.resume, "delete": jobs.delete, "restore": jobs.restore, "run_now": lambda k: jobs.run_now(k) and jobs.get(k), "when": lambda k: jobs.when(k, a)}[a["action"]]
    return {"job": _brief(act(a.get("id")))}


def register(ctx) -> None:
    allow = permission.Permission(app="Your Planner")

    def book() -> Planner:
        root = ctx.get_config("root")
        if not root:
            raise RuntimeError("planner: settings.root is missing (scripts/deploy.py sets it)")
        return Planner(Path(root))

    def jobs() -> Jobs:
        from hermes_constants import get_routing_process_hermes_home

        return Jobs(Path(get_routing_process_hermes_home()))

    def handler_for(tool: str):
        def handler(args, session_id="", **kw):
            args = args if isinstance(args, dict) else {}
            try:
                j, plan = jobs(), None
                if tool == "job_add" or tool == "job_change" and args.get("action") not in FREE:
                    try:
                        plan = allow.check_in(tool, args, session_id)
                    except permission.NoPermission:
                        question(j, tool, args)  # a refused call was never asked about: raises the reason
                        raise
                return json.dumps(run(book(), j, tool, args, plan), ensure_ascii=False)
            except (permission.NoPermission, ValueError, TypeError, KeyError, OSError) as exc:
                return json.dumps({"error": str(exc)}, ensure_ascii=False)
            except Exception as exc:
                logger.exception("%s failed", tool)
                return json.dumps({"error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False)
        return handler

    def pre_tool_call(tool_name: str, args=None, session_id="", turn_id="", **kw):
        if tool_name not in ("job_add", "job_change"):
            return None
        try:
            asked = question(jobs(), tool_name, args if isinstance(args, dict) else {})
        except (ValueError, TypeError, KeyError, OSError):
            return None  # the tool finds the same problem, says why, and changes nothing
        return allow.before_change(tool_name, args, session_id, turn_id, asked[0], asked[1], 1, (), "", True) if asked else None

    for schema in SCHEMAS:
        ctx.register_tool(name=schema["name"], toolset="planner", schema=schema, handler=handler_for(schema["name"]), description=schema["description"], emoji=EMOJI[schema["name"]])
    ctx.register_hook("pre_tool_call", pre_tool_call)
