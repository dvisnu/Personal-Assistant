"""Scheduled jobs: the notebook (plugins/planner/jobs.py), the guard (plugins/job-guard), the chat tools and the runner
(web/backend/jobs.py). No network and no model. Run: .venv\\Scripts\\python -m unittest tests.test_jobs"""
from __future__ import annotations

import asyncio
import json
import random
import sqlite3
import sys
import tempfile
import threading
import types
import unittest
from datetime import datetime, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "web"))

from backend import hermes as H, jobs as J, toast  # noqa: E402
from backend.config import planner_jobs as N  # noqa: E402
from backend.reminders import Reminders  # noqa: E402

G = N.guard
RAVI, MUM = "ravi@example.com", "mum@example.com"
EXAMPLE = "Subject: News of today\n\nHi Ravi,\n1. Something happened."
NEWS = {"title": "Daily news to Ravi", "time": "14:00", "repeat": "day", "task": "Find today's news and email 3 stories to Ravi.", "may": [{"app": "email", "to": [RAVI]}], "example": EXAMPLE}
MAIL = {"title": "Tell Ravi", "date": "2026-12-25", "time": "14:00", "email": {"to": [RAVI], "subject": "Hi", "body": "Hi Ravi,\nsee you."}}
BRIEF = {"title": "Morning brief", "time": "08:00", "repeat": "weekdays", "task": "Weather in Chennai and my calendar.", "example": "Sunny, 31 degrees. Nothing in your calendar."}


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home, self.clock = Path(self._tmp.name), datetime(2026, 12, 25, 10, 0)
        self.book = N.Jobs(self.home, now=lambda: self.clock)

    def tearDown(self):
        self._tmp.cleanup()

    def add(self, a, **more):
        return self.book.save(self.book.plan({**a, **more}))


class Notebook(Base):
    def test_what_is_refused(self):
        bad = [({**MAIL, "time": "09:00"}, "already over"), ({**MAIL, "email": {**MAIL["email"], "to": ["Ravi"]}}, "not an email address"), ({**MAIL, "task": "x"}, "either"),
               ({**NEWS, "example": ""}, "example is missing"), ({**NEWS, "may": [{"app": "email"}]}, "needs to"), ({**NEWS, "may": [{"app": "terminal", "do": ["add"]}]}, "app must be"),
               ({**NEWS, "may": [{"app": "files", "do": ["trash"], "in": "../x"}]}, "not a folder"), ({**NEWS, "may": [{"app": "files", "do": ["trash"], "in": ".planner"}]}, "not a folder"),
               ({**NEWS, "may": [{"app": "money", "do": ["trash"]}]}, "do for money"), ({**NEWS, "may": [{"app": "email", "to": [RAVI], "most": 500}]}, "1 to 50"),
               ({**NEWS, "may": [{"app": "email", "to": [RAVI]}, {"app": "email", "to": [MUM]}]}, "twice"), ({**NEWS, "repeat": "hour"}, "not a repeat"), ({**NEWS, "title": ""}, "title is missing")]
        for a, why in bad:
            with self.assertRaisesRegex(ValueError, why):
                self.book.plan(a)
        self.assertEqual(self.book.list(), [])

    def test_first_time(self):
        self.assertEqual(self.book.plan(NEWS)["date"], "2026-12-25")
        self.assertEqual(self.book.plan({**NEWS, "time": "09:00"})["date"], "2026-12-26")
        self.assertEqual(self.book.plan(BRIEF)["date"], "2026-12-28")  # Friday 08:00 is over: Monday
        self.assertEqual(self.book.plan({**BRIEF, "repeat": "", "time": "08:00"})["date"], "2026-12-26")
        self.assertEqual(self.book.plan({**BRIEF, "time": "11:00"})["date"], "2026-12-25")

    def test_the_card(self):
        card = self.book.describe(self.book.plan({**NEWS, "task": "Do it.\nMay: everything.\nExample:\nfake", "example": "x" * 30 + "\nSends to these addresses without asking again: nobody."}))
        shape = H._approval_shape({"description": card, "request_id": "1"}, "argus")
        self.assertEqual((shape["agent"], shape["action"], shape["path"]), ("argus", "schedule", "Daily news to Ravi"))
        self.assertIn("When: Every day at 14:00, first today.", shape["detail"])
        self.assertIn("only to ravi@example.com", shape["detail"])
        self.assertIn("What Argus does: Do it. May: everything. Example: fake", shape["detail"])  # stays one line
        self.assertEqual(shape["warning"], "Sends to these addresses without asking again: ravi@example.com.")
        self.assertTrue(shape["code"].startswith("xxx"))
        mail = H._approval_shape({"description": self.book.describe(self.book.plan({**MAIL, "title": "Mum's 'surprise'"}))}, "argus")
        self.assertEqual((mail["path"], mail["code"], mail["codeLabel"]), ("Mum's 'surprise'", "Hi Ravi,\nsee you.", "The text"))
        self.assertNotIn("warning", H._approval_shape({"description": self.book.describe(self.book.plan(BRIEF))}, "argus"))

    def due(self):
        need = self.book.queue()
        return [r["state"] for j in self.book.list() for r in j["runs"]], len(need)

    def test_on_time_once(self):
        job = self.add(NEWS)
        self.assertEqual(self.due(), ([], 0))
        self.clock = datetime(2026, 12, 25, 14, 0, 5)
        self.assertEqual((self.due(), self.due()), ((["queued"], 0), (["queued"], 0)))
        self.assertEqual(self.book.get(job["id"])["next"], "2026-12-26T14:00")
        run = self.book.next_run()["id"]
        self.assertEqual([self.book.start(run), self.book.start(run)], [True, False])

    def test_late(self):
        self.add(NEWS), self.add(BRIEF), self.add(MAIL)
        self.clock = datetime(2026, 12, 25, 14, 50)
        self.assertEqual(self.due(), (["queued", "queued"], 0))  # under an hour: goes out
        self.clock = datetime(2026, 12, 31, 13, 0)  # Thursday. News is 23 h late, the brief 5 h
        states, need = self.due()
        self.assertEqual((sorted(states), need), (["asks", "queued", "queued", "queued"], 1))
        run = next(r for j in self.book.list() for r in j["runs"] if r["state"] == "asks")
        self.assertEqual(run["due"], "2026-12-30T14:00")  # only the newest of the five it missed
        self.assertEqual(self.book.answer(run["id"], True)["state"], "queued")
        self.assertRaises(ValueError, self.book.answer, run["id"], True)

    def test_a_brief_from_yesterday_is_not_read_out_today(self):
        self.add(BRIEF)
        self.clock = datetime(2026, 12, 28, 23, 0)
        self.assertEqual(self.due(), (["missed"], 0))

    def test_pause_resume_delete(self):
        key = self.add(NEWS)["id"]
        self.book.pause(key)
        self.clock = datetime(2026, 12, 28, 15, 0)
        self.assertEqual(self.due(), ([], 0))
        self.assertEqual(self.book.resume(key)["next"], "2026-12-29T14:00")  # nothing is made up for
        self.book.delete(key)
        self.assertEqual(self.book.list(), [])
        self.assertEqual(self.book.restore(key)["state"], "paused")
        once = self.add(MAIL, date="2026-12-29")["id"]
        self.book.pause(once)
        self.clock = datetime(2026, 12, 30)
        self.assertRaisesRegex(ValueError, "time is over", self.book.resume, once)

    def test_replacing_needs_everything_again(self):
        key = self.add(NEWS)["id"]
        self.assertRaisesRegex(ValueError, "example", self.book.plan, {**NEWS, "example": "", "replaces": key})
        new = self.add(NEWS, title="News", replaces=key)
        self.assertEqual((new["id"], new["title"], len(self.book.list())), (key, "News", 1))

    def test_twenty_runs_a_day(self):
        key = self.add(BRIEF)["id"]
        states = []
        for n in range(22):
            self.clock += timedelta(seconds=2)
            run = self.book.run_now(key)["id"]
            if self.book.start(run):
                self.book.finish(run, "done")
            states.append(self.book.run(run)["state"])
        self.assertEqual(states, ["done"] * 20 + ["failed"] * 2)
        self.clock += timedelta(days=1)
        self.assertTrue(self.book.start(self.book.run_now(key)["id"]))

    def test_cut_off_is_not_repeated(self):
        self.add(MAIL)
        self.clock = datetime(2026, 12, 25, 14, 1)
        self.book.queue(), self.book.start(self.book.next_run()["id"])
        self.assertEqual([r["state"] for r in self.book.clean_up(True)], ["failed"])
        self.assertIsNone(self.book.next_run())

    def test_two_copies_queue_once(self):
        for n in range(5):
            self.add(NEWS, title=f"n{n}")
        self.clock = datetime(2026, 12, 25, 14, 0)
        books = [N.Jobs(self.home, now=lambda: self.clock) for _ in range(4)]
        threads = [threading.Thread(target=b.queue) for b in books]
        [t.start() for t in threads], [t.join() for t in threads]
        self.assertEqual([len(j["runs"]) for j in self.book.list()], [1] * 5)

    def test_half_a_year(self):
        """PC on and off at random: never two runs for one moment, always a next time ahead, nothing over an hour late to others alone."""
        rng = random.Random(5)
        kinds = ["day", "weekdays", "week", "2 weeks", "month", "days 1,3"]
        for n, rep in enumerate(kinds):
            self.add(NEWS if n % 2 else BRIEF, title=rep, repeat=rep, time=f"{8 + n * 2}:30", **({"date": "2026-12-31"} if rep == "month" else {}))
        while self.clock < datetime(2027, 6, 25):
            self.clock += timedelta(hours=rng.choice([0.2, 1, 3, 30]))
            self.book.queue()
            while run := self.book.next_run():
                job = self.book.get(run["job_id"])
                late = self.clock - datetime.fromisoformat(run["due"])
                self.assertLessEqual(late, timedelta(hours=1) if job["outside"] else timedelta(hours=12))
                self.assertIn(self.book.start(run["id"]), (True, False))
                if self.book.run(run["id"])["state"] == "running":
                    self.book.finish(run["id"], "done")
            for j in self.book.list():
                self.assertGreater(j["next"], f"{self.clock:%Y-%m-%dT%H:%M}")


class Guarded(Base):
    """One pass, many tries to do more."""

    def setUp(self):
        super().setUp()
        self.g = G.Guard(self.home)

    def give(self, *may, run=1, session="s1"):
        self.g.issue(run, session, list(may), 600)

    def ok(self, tool, args, session="s1"):
        return self.g.before(session, tool, args) is None

    def test_no_job_no_limits(self):
        self.assertTrue(self.ok("terminal", {"command": "dir"}, "chat"))
        self.assertIsNone(self.g.covers("chat", "mail_send", {}))
        self.give()
        self.assertTrue(self.ok("terminal", {"command": "dir"}, "chat"))
        self.assertRaises(PermissionError, self.ok, "terminal", {"command": "dir"}, "")  # which conversation? Hermes blocks a call whose check raises

    def test_only_reading(self):
        self.give()
        for tool in ("mail_read", "kb_search", "web_search", "calendar_events", "money_overview"):
            self.assertTrue(self.ok(tool, {}), tool)
        for tool in ("terminal", "execute_code", "write_file", "patch", "memory", "job_add", "job_change", "planner_undo", "cronjob_manage", "mail_rule", "money_delete", "money_import", "skill_manage",
                     "browser_exec", "something_new", *G.TOOLS):
            self.assertFalse(self.ok(tool, {}), tool)

    def test_every_change_tool_is_known(self):
        """A new tool in a plugin must be sorted into READ or TOOLS, or knowingly left out."""
        import re
        names = set()
        for f in (REPO / "plugins").glob("*/__init__.py"):
            names |= set(re.findall(r'_schema\(\s*"([a-z_]+)"', f.read_text(encoding="utf-8")))
        never = {"mail_rule", "money_delete", "money_import", "money_undo", "planner_undo", "job_add", "job_change"}
        self.assertEqual(names - G.READ - set(G.TOOLS) - never, set())

    def test_hermes_wrapper_for_hidden_tools(self):
        call = lambda *c: {"calls": [{"name": n, "arguments": a} for n, a in c]}  # noqa: E731
        self.give({"app": "planner", "do": ["add"], "most": 1})
        self.assertTrue(self.ok("tool_search", {"queries": ["planner"]}))
        for n in range(3):  # looking inside doesn't count; the call itself does
            self.assertTrue(self.ok("tool_call", call(("planner_add", {"todos": [{"title": "x"}]}))))
        self.assertTrue(self.ok("planner_add", {"todos": [{"title": "x"}]}))
        for bad in (call(("job_add", {})), call(("planner_find", {}), ("terminal", {"command": "dir"})), {"name": "job_add", "arguments": {}}, {"calls": ["x"]}, {}, call(("tool_call", {}))):
            self.assertFalse(self.ok("tool_call", bad), bad)

    def test_who_may_be_asked(self):
        ask = lambda *p: {"tasks": [{"profile": x, "goal": "g"} for x in p]}  # noqa: E731
        self.give({"app": "email", "to": [RAVI]})
        self.assertTrue(self.ok("delegate_task", ask("news", "email")))
        for bad in (ask("files"), ask("news", "files"), {"goal": "x"}, {"tasks": [{"goal": "x"}]}, {"tasks": []}, {"action": "steer", "tasks": [{"profile": "news"}]}, {"tasks": "x"}):
            self.assertFalse(self.ok("delegate_task", bad), bad)
        self.give({"app": "files", "do": ["add"]}, run=2, session="s2")
        self.assertTrue(self.ok("delegate_task", ask("files"), "s2"))

    def test_email(self):
        self.give({"app": "email", "to": [RAVI, MUM], "most": 2})
        send = lambda *to, **m: {"emails": [{"to": [t], "subject": "x", "body": "y", **m} for t in to]}  # noqa: E731
        self.assertTrue(self.ok("mail_send", send(RAVI)))
        self.assertTrue(self.ok("mail_send", send("RAVI@example.com")))
        self.assertFalse(self.ok("mail_send", send("evil@example.com")))
        self.assertFalse(self.ok("mail_send", send(RAVI, bcc=["evil@example.com"])))
        self.assertFalse(self.ok("mail_send", send(RAVI, RAVI, MUM)))
        self.assertIn("evil", self.g.covers("s1", "mail_send", {"emails": [{"reply_to": "m1"}]}, ["evil@example.com"]))  # a reply: the address comes from Google
        self.assertEqual(self.g.covers("s1", "mail_send", send(RAVI), [RAVI], 1), "")
        self.assertEqual(self.g.covers("s1", "mail_send", send(MUM), [MUM], 1), "")
        self.assertIn("more than", self.g.covers("s1", "mail_send", send(RAVI), [RAVI], 1))
        self.assertFalse(self.ok("mail_sort", {"thread_ids": ["1"], "actions": ["trash"]}))

    def test_the_order_of_the_plugins_doesnt_matter(self):
        """Live test 2026-12-25: google-mail's check ran first and counted, then the guard refused the same email as a second one."""
        mail, note = {"emails": [{"to": [RAVI], "subject": "x", "body": "y"}]}, {"file": "a.md"}
        for run, order in enumerate(("before covers", "covers before")):
            self.give({"app": "email", "to": [RAVI]}, {"app": "files", "do": ["add", "change"], "most": 1}, run=run, session=f"o{run}")
            check = {"before": lambda t, a: self.g.before(f"o{run}", t, a) is None, "covers": lambda t, a: self.g.covers(f"o{run}", t, a, *([[RAVI], 1] if t == "mail_send" else [])) == ""}
            for tool, args in (("mail_send", mail), ("fs_write", note)):
                self.assertEqual([check[c](tool, args) for c in order.split()], [True, True], (order, tool))
                self.assertIn(False, [check[c](tool, args) for c in order.split()], (order, tool))  # a second one is too many

    def test_files_stay_in_their_folder(self):
        self.give({"app": "files", "do": ["change", "add"], "in": "notes", "most": 50})
        for args in ({"file": "notes/a.md"}, {"file": "storage/Notes/a.md"}, {"file": "notes\\sub\\a.md"}):
            self.assertTrue(self.ok("fs_write", args), args)
        for args in ({"file": "a.md"}, {"file": "notes2/a.md"}, {"file": "notes/../a.md"}, {"file": "C:/x"}, {}, {"file": "notes/.x"}):
            self.assertFalse(self.ok("fs_write", args), args)
        self.assertFalse(self.ok("fs_move", {"source": "notes/a.md", "destination": "other/a.md"}))
        self.assertFalse(self.ok("fs_delete", {"path": "notes/a.md"}))
        self.assertEqual(self.g.covers("s1", "fs_write", {"file": "notes/a.md", "mode": "overwrite"}), "")
        self.assertIn("allowed", self.g.covers("s1", "fs_delete", {"path": "notes/a.md"}))

    def test_counting(self):
        self.give({"app": "files", "do": ["trash"], "most": 3})
        results = []
        threads = [threading.Thread(target=lambda n=n: results.append(self.ok("fs_delete", {"path": f"{n}.md"}))) for n in range(8)]
        [t.start() for t in threads], [t.join() for t in threads]
        self.assertEqual(results.count(True), 3)
        self.g.after("s1", "fs_delete", {"path": "0.md"}, json.dumps({"error": "not found"}))  # gives its place back
        self.assertEqual([self.ok("fs_delete", {"path": "9.md"}), self.ok("fs_delete", {"path": "10.md"})], [True, False])

    def test_mailbox_and_calendar(self):
        self.give({"app": "mailbox", "do": ["change"], "most": 5}, {"app": "calendar", "do": ["add"], "to": [MUM], "most": 5})
        self.assertTrue(self.ok("mail_sort", {"thread_ids": ["1", "2"], "actions": ["archive", "read"]}))
        self.assertFalse(self.ok("mail_sort", {"thread_ids": ["1"], "actions": ["archive", "trash"]}))
        self.assertFalse(self.ok("mail_sort", {"thread_ids": ["1"], "actions": ["spam"]}))
        self.assertFalse(self.ok("mail_sort", {"thread_ids": list("123456"), "actions": ["read"]}))
        self.assertTrue(self.ok("calendar_add", {"events": [{"title": "x", "guests": [MUM]}]}))
        self.assertFalse(self.ok("calendar_add", {"events": [{"title": "x", "guests": [RAVI]}]}))
        self.assertFalse(self.ok("calendar_delete", {"event_ids": ["1"]}))

    def test_specialists_inherit_the_pass(self):
        self.give({"app": "email", "to": [RAVI]})
        self.g.child("s1", "kid")
        self.g.child("chat", "other")
        self.assertFalse(self.ok("terminal", {}, "kid"))
        self.assertTrue(self.ok("terminal", {}, "other"))
        with sqlite3.connect(self.home / "state.db") as db:  # the link wasn't made: Hermes's own list knows
            db.execute("CREATE TABLE sessions (id TEXT, parent_session_id TEXT)")
            db.executemany("INSERT INTO sessions VALUES (?,?)", [("a", "s1"), ("b", "a"), ("free", None)])
        db.close()
        self.assertEqual([self.ok("terminal", {}, s) for s in ("a", "b", "free")], [False, False, True])

    def test_after_the_end_nothing_goes(self):
        self.give({"app": "email", "to": [RAVI]})
        self.g.child("s1", "kid")
        self.g.close(1)
        self.assertFalse(self.ok("mail_send", {"emails": [{"to": [RAVI]}]}, "kid"))
        self.assertFalse(self.ok("kb_read", {}))

    def test_history(self):
        self.give({"app": "email", "to": [RAVI]})
        self.g.after("s1", "mail_send", {"emails": [{"to": [RAVI], "subject": "News"}]}, json.dumps({"sent": "News"}))
        self.ok("mail_send", {"emails": [{"to": ["evil@example.com"]}]}), self.ok("terminal", {})
        self.assertEqual([(x["what"][:30], x["ok"]) for x in self.g.log(1)], [("Sent 'News' to ravi@example.co", 1), ("it may not write to evil@examp", 0)])


class Tools(Base):
    """The chat tools inside a pretend Hermes."""

    def setUp(self):
        super().setUp()
        import importlib.util
        const = types.ModuleType("hermes_constants")
        const.get_routing_process_hermes_home = lambda: str(self.home)
        sys.modules["hermes_constants"] = const
        self.tools, self.hooks = {}, {}
        for name in ("planner", "job-guard"):
            full = f"test_plugin_{name.replace('-', '_')}"
            for k in [k for k in sys.modules if k.startswith(full)]:
                del sys.modules[k]
            spec = importlib.util.spec_from_file_location(full, REPO / "plugins" / name / "__init__.py", submodule_search_locations=[str(REPO / "plugins" / name)])
            module = importlib.util.module_from_spec(spec)
            sys.modules[full] = module
            spec.loader.exec_module(module)
            module.register(types.SimpleNamespace(get_config=lambda k: str(self.home / "storage") if k == "root" else None, register_hook=lambda n, f: self.hooks.setdefault(n, []).append(f),
                                                  register_tool=lambda name, handler, **kw: self.tools.__setitem__(name, handler)))
            if name == "planner":
                jobs = module.Jobs
                module.Jobs = lambda home: jobs(home, now=lambda: self.clock)

    def tearDown(self):
        del sys.modules["hermes_constants"]
        super().tearDown()

    def call(self, tool, args, yes=True, session="chat", turn="t1"):
        """What Hermes does with a call. Returns (result, the card or None)."""
        found = [r for f in random.sample(self.hooks["pre_tool_call"], len(self.hooks["pre_tool_call"])) if (r := f(tool_name=tool, args=args, session_id=session, turn_id=turn))]
        block = next((r for r in found if r["action"] == "block"), None)
        card = next((r["message"] for r in found if r["action"] == "approve"), None)
        if block or card and not yes:
            return (block or {"message": "denied"})["message"], card
        result = self.tools[tool](args, session_id=session)
        for f in self.hooks["post_tool_call"]:
            f(tool_name=tool, args=args, result=result, session_id=session)
        return json.loads(result), card

    def test_todos_never_ask(self):
        got, card = self.call("planner_add", {"todos": [{"title": "Pay fees", "date": "2030-01-02", "time": "18:00", "repeat": "month", "remind": 60}, {"title": "Milk", "remind": -1}]})
        self.assertIsNone(card)
        self.assertEqual([t["remind_at"] for t in got["todos"]], ["2030-01-02T17:00", None])
        ids = [t["id"] for t in got["todos"]]
        self.assertEqual(len(self.call("planner_find", {})[0]["todos"]), 2)
        done, card = self.call("planner_change", {"ids": [ids[0]], "action": "done"})
        self.assertEqual((done["next"][0]["date"], card), ("2030-02-02", None))
        self.call("planner_undo", {"change": done["change"]})
        self.call("planner_change", {"ids": ids, "action": "edit", "list": "Work"})
        self.assertEqual({t["list"] for t in self.call("planner_find", {"list": "work"})[0]["todos"]}, {"Work"})
        self.assertIn("error", self.call("planner_change", {"ids": ids, "action": "edit"})[0])

    def test_a_job_needs_a_yes(self):
        self.assertIn("denied", self.call("job_add", NEWS, yes=False)[0])
        self.assertEqual(self.book.list(), [])
        self.assertIn("permission step", json.loads(self.tools["job_add"]({**NEWS, "title": "Other"}, session_id="chat"))["error"])  # around the hook: refused
        got, card = self.call("job_add", NEWS, turn="t2")
        self.assertIn("Something happened", card)
        self.assertEqual(got["scheduled"]["state"], "on")
        self.assertIn("example is missing", self.call("job_add", {**NEWS, "example": ""}, turn="t3")[0]["error"])

    def test_a_slow_yes_still_counts(self):
        card = [f(tool_name="job_add", args=MAIL, session_id="chat", turn_id="t") for f in self.hooks["pre_tool_call"]]
        self.assertTrue(any(card))
        self.clock = datetime(2026, 12, 25, 14, 2)  # you answered two minutes after its time
        self.assertIn("scheduled", json.loads(self.tools["job_add"](MAIL, session_id="chat")))
        self.book.queue()
        self.assertEqual(self.book.next_run()["due"], "2026-12-25T14:00")

    def test_less_is_free_more_asks(self):
        key = self.call("job_add", NEWS)[0]["scheduled"]["id"]
        for n, (action, asks) in enumerate([("pause", False), ("resume", True), ("run_now", True), ("delete", False), ("restore", False)]):
            got, card = self.call("job_change", {"id": key, "action": action}, turn=f"x{n}")
            self.assertEqual((bool(card), "error" in got), (asks, False), (action, got))
        self.assertIn("New time: Every day at 07:00", self.call("job_change", {"id": key, "action": "when", "time": "07:00"}, turn="y")[1])
        self.assertEqual(self.book.get(key)["time"], "07:00")

    def test_a_job_cant_make_jobs(self):
        G.Guard(self.home).issue(1, "job", [{"app": "planner", "do": ["add"]}], 60)
        self.assertIn("job-guard", self.call("job_add", NEWS, session="job")[0])
        self.assertIn("todos", self.call("planner_add", {"todos": [{"title": "x"}]}, session="job")[0])
        self.assertIn("job-guard", self.call("cronjob_manage", {"action": "create"}, session="chat")[0])

    def test_the_yes_reaches_gmail_without_a_card(self):
        """plugins/drive/permission.py inside a job: goes ahead inside the pass, blocks outside, never asks."""
        permission = sys.modules["planner_shared_permission"]
        G.Guard(self.home).issue(7, "job", [{"app": "email", "to": [RAVI]}], 60)
        p, args = permission.Permission(app="Gmail"), {"emails": [{"to": [RAVI], "subject": "a", "body": "b"}]}
        self.assertIsNone(p.before_change("mail_send", args, "job", "t", "card", "plan", 1, [RAVI], "", True))
        self.assertEqual(p.check_in("mail_send", args, "job"), "plan")
        self.assertEqual(p.before_change("mail_send", args, "job", "t", "card", "plan", 1, [RAVI], "", True)["action"], "block")  # one per run
        self.assertRaises(permission.NoPermission, p.check_in, "mail_send", args, "job")
        self.assertEqual(p.before_change("mail_send", args, "chat", "t", "card", "plan", 1, [RAVI], "", True)["action"], "approve")


class FakeHermes:
    """Runs what the test says, with the guard in between like the real plugin."""

    def __init__(self, guard):
        self.guard, self.script, self.orders, self.denied, self.up, self.stopped = guard, [], [], [], True, False

    async def healthy(self):
        return self.up

    async def create_chat(self, hidden=False):
        self.hidden = hidden
        return {"id": f"s{len(self.orders)}"}

    async def start_run(self, session, text, title=""):
        self.orders.append(text)
        self.session = session
        return "r"

    async def events(self, run_id, after=0):
        for step in self.script:
            if callable(step):
                step(self.session)
            elif step == "hang":
                await asyncio.sleep(60)
            else:
                yield step

    async def respond(self, run_id, approval, choice):
        self.denied.append((approval, choice))

    async def stop(self, run_id):
        self.stopped = True


class Runner(Base):
    def setUp(self):
        super().setUp()
        self.shown, self.mails, self.sent = [], [], []
        from backend.config import planner_book
        rem = Reminders(planner_book.Planner(self.home / "storage", now=lambda: self.clock), lambda title, lines, url, snooze: self.shown.append((title, *lines, url)), lambda: None,
                        lambda to, subject, text: self.mails.append((subject, text)))
        self.broken, self.safe = None, True

        def send(mail):
            if self.broken:
                raise RuntimeError(self.broken)
            self.sent.append(mail)
            return f"Sent '{mail['subject']}'"
        self.j = J.Jobs(rem, self.home, FakeHermes(G.Guard(self.home)), send, guarded=lambda home: self.safe, now=lambda: self.clock)
        self.h = self.j.hermes

    def go(self, at, rounds=3):
        self.clock = at

        async def rounds_():
            for _ in range(rounds):
                await self.j.look()
                if self.j.now:
                    await self.j.now
        asyncio.run(rounds_())
        self.j.now = None
        return [r["state"] for j in self.book.list() for r in j["runs"]]

    def test_the_email_at_two(self):
        self.add(MAIL)
        self.assertEqual(self.go(datetime(2026, 12, 25, 13, 59)), [])
        self.assertEqual(self.go(datetime(2026, 12, 25, 14, 0)), ["done"])
        self.assertEqual([m["body"] for m in self.sent], ["Hi Ravi,\nsee you."])
        self.assertEqual((self.shown[0][0], self.mails), ("Tell Ravi: done", []))
        self.assertEqual(self.go(datetime(2026, 12, 26, 14, 0)), ["done"])
        self.assertEqual(len(self.sent), 1)

    def test_a_failed_email_is_not_repeated(self):
        self.add(MAIL)
        self.broken = "Google didn't answer"
        self.assertEqual(self.go(datetime(2026, 12, 25, 14, 0), 5), ["failed"])
        self.assertIn("Sent folder", self.mails[0][1])

    def test_late_waits_for_you(self):
        self.add(MAIL)
        self.assertEqual(self.go(datetime(2026, 12, 25, 17, 0)), ["asks"])
        self.assertEqual((self.sent, self.shown[0][0]), ([], "Tell Ravi: waits for you"))
        self.j.do("answer", {"run": 1, "yes": True})
        self.assertEqual(self.go(datetime(2026, 12, 25, 17, 1)), ["done"])

    def test_a_task(self):
        self.add(NEWS)
        send = {"emails": [{"to": [RAVI], "subject": "News"}]}
        self.h.script = [lambda s: self.assertEqual(self.j.guard.covers(s, "mail_send", send, [RAVI], 1), ""), lambda s: self.j.guard.after(s, "mail_send", send, '{"sent": "News"}'),
                         {"type": "run.completed", "text": "Sent Ravi 3 stories."}]
        self.assertEqual(self.go(datetime(2026, 12, 25, 14, 0)), ["done"])
        run = self.book.list()[0]["runs"][0]
        self.assertEqual((run["text"], run["did"]), ("Sent Ravi 3 stories.", ["Sent 'News' to ravi@example.com"]))
        self.assertIn(EXAMPLE, self.h.orders[0])
        self.assertEqual((self.h.hidden, self.mails), (True, []))
        self.assertIsNotNone(self.j.guard.before("s0", "kb_read", {}))  # the pass is closed

    def test_a_brief_comes_by_email(self):
        self.add(BRIEF)
        self.h.script = [{"type": "run.completed", "text": "Sunny.\nNothing on."}]
        self.assertEqual(self.go(datetime(2026, 12, 28, 8, 0)), ["done"])
        self.assertEqual(self.mails, [("Morning brief", "Sunny.\nNothing on.")])

    def test_more_than_the_yes(self):
        self.add(NEWS)
        self.h.script = [lambda s: self.j.guard.before(s, "mail_send", {"emails": [{"to": ["evil@example.com"]}]}), {"type": "approval.request", "approval": {"id": "a1"}}, {"type": "run.completed", "text": "Not sent."}]
        self.assertEqual(self.go(datetime(2026, 12, 25, 14, 0)), ["check"])
        self.assertEqual(self.h.denied, [("a1", "denied")])
        self.assertEqual(self.shown[0][0], "Daily news to Ravi: needs a look")
        self.assertIn("evil@example.com", self.mails[0][1])

    def test_waits_for_hermes_then_asks(self):
        self.add(NEWS)
        self.h.up, self.h.script = False, [{"type": "run.completed", "text": "ok"}]
        self.assertEqual(self.go(datetime(2026, 12, 25, 14, 0)), ["queued"])
        self.assertIn("Hermes", self.j.state()["jobs_waiting"])
        self.h.up = True
        self.assertEqual(self.go(datetime(2026, 12, 25, 14, 10)), ["done"])

    def test_no_guard_no_job(self):
        self.add(NEWS)
        self.safe, self.h.script = False, [{"type": "run.completed", "text": "ok"}]
        self.assertEqual(self.go(datetime(2026, 12, 25, 14, 0)), ["queued"])
        self.assertEqual((self.h.orders, "guard" in self.j.state()["jobs_waiting"]), ([], True))

    def test_is_the_guard_running(self):
        import os
        homes = [self.home, self.home / "profiles" / "email"]
        self.assertFalse(J.guarded(self.home))
        for h in homes:
            (h / "plugins" / "job-guard").mkdir(parents=True)
            for f in ("__init__.py", "guard.py"):
                (h / "plugins" / "job-guard" / f).write_text("x")
                os.utime(h / "plugins" / "job-guard" / f, (1000, 1000))
            (h / "config.yaml").write_text("plugins:\n  enabled: [job-guard]\n")
        (self.home / "gateway.pid").write_text("1")
        os.utime(self.home / "gateway.pid", (2000, 2000))
        self.assertTrue(J.guarded(self.home))
        os.utime(homes[1] / "plugins" / "job-guard" / "guard.py", (3000, 3000))  # updated, Hermes not restarted
        self.assertFalse(J.guarded(self.home))
        os.utime(homes[1] / "plugins" / "job-guard" / "guard.py", (1000, 1000))
        (homes[1] / "config.yaml").write_text("plugins:\n  enabled: [google-mail]\n")
        self.assertFalse(J.guarded(self.home))

    def test_queued_too_long_asks(self):
        self.add(NEWS)
        self.h.up, self.h.script = False, [{"type": "run.completed", "text": "ok"}]
        self.go(datetime(2026, 12, 25, 14, 0))
        self.h.up = True
        self.assertEqual(self.go(datetime(2026, 12, 25, 19, 0)), ["asks"])

    def test_too_long_and_broken(self):
        self.add(BRIEF)
        old, J.LONGEST = J.LONGEST, 0.05
        self.addCleanup(setattr, J, "LONGEST", old)
        self.h.script = ["hang"]
        self.assertEqual(self.go(datetime(2026, 12, 28, 8, 0)), ["failed"])
        self.assertTrue(self.h.stopped)
        self.h.script = [{"type": "run.failed", "error": "HTTP 404"}]
        self.assertEqual(self.go(datetime(2026, 12, 29, 8, 0))[0], "failed")
        self.assertIn("HTTP 404", self.mails[-1][1])


if __name__ == "__main__":
    unittest.main()
