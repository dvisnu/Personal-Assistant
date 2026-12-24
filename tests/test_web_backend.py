"""Web UI backend (web/backend): trash restore/erase, uploads, the request guard, and the
translation of Hermes run events. Run: .venv\\Scripts\\python -m unittest tests.test_web_backend
(needs web/requirements.txt installed)."""
from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

WEB = Path(__file__).resolve().parent.parent / "web"
sys.path.insert(0, str(WEB))

from backend import hermes as H  # noqa: E402
from backend.storage import Storage  # noqa: E402


class StorageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.s = Storage(self.root)
        times = iter(datetime(2026, 12, 17, 9, 0, s) for s in range(60))
        self.s.store.now = lambda: next(times)
        (self.root / "notes").mkdir()
        (self.root / "notes" / "a.md").write_text("keep me", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_all_lists_everything_but_hidden_things(self):
        (self.root / "notes" / "trips").mkdir()
        (self.root / "notes" / "trips" / "b.txt").write_text("x", encoding="utf-8")
        (self.root / "z.md").write_text("z", encoding="utf-8")
        self.s.delete("z.md")  # .trash exists now, and must not show
        (self.root / "c.pdf").write_bytes(b"%PDF")
        got = [(e["path"], e["type"], e["size"]) for e in self.s.all()]
        self.assertEqual(got, [("notes", "folder", 2), ("notes/trips", "folder", 1), ("notes/trips/b.txt", "file", 1),
                               ("notes/a.md", "file", 7), ("c.pdf", "file", 4)])

    def test_all_does_not_follow_a_link_in_circles(self):
        import subprocess
        made = subprocess.run(["cmd", "/c", "mklink", "/J", str(self.root / "notes" / "loop"), str(self.root)], capture_output=True)
        if made.returncode:
            self.skipTest("can't make a junction here")
        self.assertEqual([e["path"] for e in self.s.all()], ["notes", "notes/loop", "notes/a.md"])

    def test_delete_then_restore_puts_it_back(self):
        self.s.delete("notes/a.md")
        self.assertFalse((self.root / "notes/a.md").exists())
        [item] = self.s.trash()
        self.assertEqual((item["originalPath"], item["reason"], item["type"]), ("notes/a.md", "deleted", "file"))
        self.s.restore(item["id"])
        self.assertEqual((self.root / "notes/a.md").read_text(encoding="utf-8"), "keep me")
        self.assertEqual(self.s.trash(), [])

    def test_restore_never_replaces_a_new_file(self):
        self.s.delete("notes/a.md")
        (self.root / "notes/a.md").write_text("new", encoding="utf-8")
        [item] = self.s.trash()
        with self.assertRaises(FileExistsError):
            self.s.restore(item["id"])
        self.assertEqual((self.root / "notes/a.md").read_text(encoding="utf-8"), "new")

    def test_overwrite_keeps_previous_version_as_replaced(self):
        self.s.write("notes/a.md", "v2", "overwrite")
        [item] = self.s.trash()
        self.assertEqual(item["reason"], "replaced")

    def test_folder_restore_and_erase(self):
        (self.root / "notes" / "sub").mkdir()
        (self.root / "notes" / "sub" / "b.md").write_text("b", encoding="utf-8")
        self.s.delete("notes")
        [item] = self.s.trash()
        self.assertEqual((item["originalPath"], item["type"]), ("notes", "folder"))
        self.s.erase(item["id"])
        self.assertEqual(self.s.trash(), [])
        self.assertFalse((self.root / "notes").exists())

    def test_trash_ids_cannot_escape(self):
        for bad in ("..", "../notes", "2026-12-17_090000/../../x", "notes", ""):
            with self.assertRaises((ValueError, FileNotFoundError)):
                self.s.erase(bad)
        self.assertTrue((self.root / "notes/a.md").exists())

    def test_old_trash_slot_without_manifest_is_still_listed(self):
        old = self.root / ".trash" / "2026-01-01_000000" / "x" / "y.md"
        old.parent.mkdir(parents=True)
        old.write_text("old", encoding="utf-8")
        [item] = self.s.trash()
        self.assertEqual(item["originalPath"], "x/y.md")

    def test_upload_rules(self):
        self.s.upload("notes", [("b.txt", b"hello")])
        self.assertTrue((self.root / "notes/b.txt").exists())
        with self.assertRaises(FileExistsError):
            self.s.upload("notes", [("a.md", b"x")])
        with self.assertRaises(ValueError):
            self.s.upload("notes", [("run.exe", b"x")])
        with self.assertRaises(ValueError):
            self.s.upload("notes", [(".env.md", b"x")])
        with self.assertRaises(ValueError):
            self.s.upload("../", [("c.md", b"x")])
        # all or nothing: one bad file means none are written
        with self.assertRaises(ValueError):
            self.s.upload("notes", [("ok.md", b"x"), ("bad.exe", b"x")])
        self.assertFalse((self.root / "notes/ok.md").exists())

    def test_hidden_and_outside_are_refused(self):
        for bad in ("../x", ".trash", "C:/Windows", "notes/../../x"):
            with self.assertRaises((ValueError, FileNotFoundError)):
                self.s.list(bad)

    def test_move_never_goes_into_an_existing_folder_silently(self):
        (self.root / "other").mkdir()
        with self.assertRaises(FileExistsError):
            self.s.move("notes/a.md", "other")
        self.assertEqual(self.s.move("notes/a.md", "other/a.md")["path"], "other/a.md")


class GuardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from fastapi.testclient import TestClient
        from backend import app as A
        cls.c = TestClient(A.app, base_url="http://127.0.0.1:8765")
        ready = mock.patch.object(A.models, "ready", lambda: True)  # whatever is picked on this PC
        ready.start()
        cls.addClassCleanup(ready.stop)

    def test_changes_need_our_header(self):
        r = self.c.post("/api/files/mkdir", json={"path": "zz-should-not-exist"})
        self.assertEqual(r.status_code, 403)

    def test_cross_site_and_foreign_host_refused(self):
        r = self.c.post("/api/files/mkdir", json={"path": "zz"}, headers={"X-Argus-Client": "web", "Sec-Fetch-Site": "cross-site"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.c.get("/api/agents", headers={"host": "evil.example:8765"}).status_code, 403)

    def test_refusals_are_json_errors(self):
        r = self.c.get("/api/files/list", params={"folder": "../"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("outside", r.json()["error"])


class TranslateTest(unittest.TestCase):
    def setUp(self):
        self.h = H.Hermes("http://127.0.0.1:1")
        self.run = H.Run(run_id="r1", chat_id="c1")

    def feed(self, *events):
        for e in events:
            self.h._translate(self.run, e)
        return self.run.events

    def test_delegation_to_files_with_approval_and_report(self):
        out = self.feed(
            {"event": "tool.started", "tool": "delegate_task", "preview": "profile=files goal=Delete...", "tool_call_id": "t1"},
            {"event": "approval.request", "prompt_id": "p9", "description": "move file '_spike/old-note.md' to the trash (storage/.trash, recoverable)"},
            {"event": "subagent.complete", "status": "completed", "duration": 7.5},
            {"event": "tool.completed", "tool": "delegate_task", "duration": 8.0, "error": False, "tool_call_id": "t1"},
            {"event": "run.completed", "output": "Done: Deleted _spike/old-note.md\nUndo: .trash/2026-12-17_091842/_spike/old-note.md"},
        )
        types = [e["type"] for e in out]
        self.assertEqual(types, ["tool.started", "delegation.start", "approval.request", "delegation.complete", "tool.completed", "run.completed"])
        ap = out[2]["approval"]
        self.assertEqual((ap["id"], ap["agent"], ap["action"], ap["path"]), ("p9", "files", "delete", "_spike/old-note.md"))
        final = out[-1]
        self.assertEqual(final["report"]["done"], ["Deleted _spike/old-note.md"])
        self.assertTrue(final["report"]["undo"].startswith(".trash/"))
        self.assertTrue(self.run.done)

    def test_blocked_tool_is_an_error_step(self):
        out = self.feed({"event": "tool.started", "tool": "fs_delete", "preview": "x", "tool_call_id": "a"},
                        {"event": "tool.completed", "tool": "fs_delete", "preview": "BLOCKED: requires approval", "tool_call_id": "a"})
        self.assertEqual(out[-1]["status"], "error")

    def test_knowledge_citations(self):
        out = self.feed({"event": "message.delta", "delta": "Expires 9 August 2028 "},
                        {"event": "run.completed", "output": "Expires 9 August 2028 (samples/travel/passport.txt:5-5)."})
        self.assertEqual(out[-1]["citations"], [{"path": "samples/travel/passport.txt", "line": 5}])

    def test_failure_ends_the_run(self):
        out = self.feed({"event": "run.failed", "error": "rate limited"})
        self.assertEqual(out[-1], {"type": "run.failed", "error": "rate limited"})

    def test_events_replay_then_end(self):
        self.h.runs["r1"] = self.run
        self.feed({"event": "message.delta", "delta": "hi"}, {"event": "run.completed", "output": "hi"})

        async def collect():
            return [e async for e in self.h.events("r1")]
        self.assertEqual([e["type"] for e in asyncio.run(collect())], ["message.delta", "run.completed"])

    def test_events_resume_where_the_page_left_off(self):
        self.h.runs["r1"] = self.run
        self.feed({"event": "message.delta", "delta": "a"}, {"event": "message.delta", "delta": "b"}, {"event": "run.completed", "output": "ab"})

        async def collect(after):
            return [e.get("text") for e in [e async for e in self.h.events("r1", after)]]
        self.assertEqual(asyncio.run(collect(1)), ["b", "ab"])
        self.assertEqual(asyncio.run(collect(3)), [])

    def test_latest_run_lets_a_reloaded_page_catch_up(self):
        self.assertIsNone(self.h.latest_run("c1"))
        self.h.runs["r0"] = H.Run(run_id="r0", chat_id="c1", text="old", done=True)
        self.run.text = "delete it"
        self.h.runs["r1"] = self.run
        self.h.runs["r2"] = H.Run(run_id="r2", chat_id="other", text="x")
        self.feed({"event": "approval.request", "prompt_id": "p1", "description": "move file 'a.md' to the trash"})
        got = self.h.latest_run("c1")
        self.assertEqual((got["runId"], got["text"], got["done"]), ("r1", "delete it", False))
        self.assertEqual([e["type"] for e in got["events"]], ["approval.request"])

    def test_stop_reaches_hermes_only_while_running(self):
        calls = []

        async def fake(method, path, **kw):
            calls.append((method, path))
        self.h._json = fake
        self.h.runs["r1"] = self.run
        asyncio.run(self.h.stop("r1"))
        self.run.done = True
        asyncio.run(self.h.stop("r1"))
        self.assertEqual(calls, [("POST", "/v1/runs/r1/stop")])
        with self.assertRaises(H.HermesError):
            asyncio.run(self.h.stop("nope"))

    def test_an_old_card_never_answers_a_newer_request(self):
        """p1 timed out in Hermes and p2 is waiting: clicking p1's card must not approve p2."""
        sent = []

        async def fake(method, path, **kw):
            if method == "GET":
                return {"pending_controls": [{"prompt_id": "p2"}]}
            sent.append(kw["json"]["request_id"])
        self.h._json = fake
        self.h.runs["r1"] = self.run
        self.feed({"event": "approval.request", "prompt_id": "p1", "description": "move file 'a.md' to the trash"},
                  {"event": "approval.request", "prompt_id": "p2", "description": "move file 'b.md' to the trash"})
        asyncio.run(self.h.respond("r1", "p1", "approved"))
        self.assertEqual(sent, ["p1"])  # Hermes refuses p1 itself (409); p2 stays untouched
        asyncio.run(self.h.respond("r1", "p2", "approved"))
        self.assertEqual(sent, ["p1", "p2"])


    def test_two_specialists_at_once(self):
        """Argus asks knowledge and drive in one call: both are named, each step has its owner."""
        call = {"id": "t1", "function": {"name": "delegate_task", "arguments": json.dumps({"tasks": [
            {"profile": "knowledge", "goal": "g"}, {"profile": "drive", "goal": "g"}]})}}
        result = {"results": [{"summary": "a", "status": "completed", "duration_seconds": 4}, {"summary": "b", "status": "completed", "duration_seconds": 9}]}
        step = lambda tool: {"data": [{"tool_calls": [{"id": tool, "function": {"name": tool, "arguments": "{}"}}]}, {"role": "tool", "tool_call_id": tool, "content": "{}"}]}  # noqa: E731
        answers = {"/api/sessions/c1/messages": {"data": [{"role": "assistant", "tool_calls": [call]}, {"role": "tool", "tool_call_id": "t1", "content": json.dumps(result)}]},
                   "/api/sessions": {"data": [{"id": "old", "parent_session_id": "c1", "started_at": 1}, {"id": "k", "parent_session_id": "c1", "started_at": 5},
                                              {"id": "d", "parent_session_id": "c1", "started_at": 6}, {"id": "x", "parent_session_id": "other", "started_at": 9}]},
                   "/api/sessions/k/messages": step("kb_search"), "/api/sessions/d/messages": step("drive_search"),
                   "/api/sessions/k": {"tool_call_count": 2}, "/api/sessions/d": {"tool_call_count": 3}}

        async def fake(method, path, **kw):
            return answers[path]
        self.h._json = fake
        asyncio.run(self.h._finish_delegation(self.run, "t1", {}))
        done = self.run.events[-1]
        self.assertEqual((done["type"], done["agent"], done["also"], done["steps"], done["durationMs"], done["ok"]),
                         ("delegation.complete", "knowledge", ["drive"], 5, 9000, True))
        self.assertEqual({e["step"]["tool"]: e["step"]["agent"] for e in self.run.events if e["type"] == "tool.started"},
                         {"kb_search": "knowledge", "drive_search": "drive"})
        answers["/api/sessions/c1/messages"]["data"].append({"role": "assistant", "content": "Both say so."})
        self.assertEqual(asyncio.run(self.h.history("c1"))[-1]["delegation"], {"agent": "knowledge", "also": ["drive"], "steps": 0, "status": "done"})



class FinanceTest(unittest.TestCase):
    """The Finance page's routes. The rules themselves: tests/test_finance.py."""

    def setUp(self):
        from fastapi.testclient import TestClient
        from backend import app as A
        from backend.finance import Finance
        self.tmp = tempfile.TemporaryDirectory()
        self.client = TestClient(A.app, base_url="http://127.0.0.1:8765", headers={"X-Argus-Client": "web"})
        for name, value in (("finance", Finance(Path(self.tmp.name), now=lambda: datetime(2026, 12, 20), guess_currency=lambda: self.currency)),):
            p = mock.patch.object(A, name, value)
            p.start()
            self.addCleanup(p.stop)
        ready = mock.patch.object(A.models, "ready", lambda: True)
        ready.start()
        self.addCleanup(ready.stop)
        self.addCleanup(self.tmp.cleanup)
        self.currency = "INR"

    def do(self, action, status=200, **body):
        r = self.client.post(f"/api/finance/{action}", json=body)
        self.assertEqual(r.status_code, status, r.text)
        return r.json()

    def test_a_day_on_the_page(self):
        change = self.do("quick", text="250 auto to college")["change"]
        self.do("budgets", budgets=[{"category": "Transport", "amount": "300"}])
        s = self.client.get("/api/finance").json()
        self.assertEqual((s["currency"], s["now"], s["entries"][0]["what"], s["overview"]["categories"][0]["percent"], s["overview"]["setAside"]), ("INR", "2026-12", "Auto to college", 83, 0))
        self.assertEqual(self.client.get("/api/finance/find?q=auto").json()["count"], 1)
        self.do("undo", change=change)
        self.assertEqual(self.client.get("/api/finance?month=2026-12").json()["entries"], [])

    def test_statement_is_shown_first(self):
        import base64
        data = base64.b64encode(b"Date,Payee,Amount\n2026-12-01,Zed,-40\n2026-12-02,Boss,900\n").decode()
        seen = self.do("statement-look", data=data)
        self.assertEqual((seen["new"], self.client.get("/api/finance").json()["entries"]), (2, []))
        self.assertEqual(self.do("statement-save", data=data, id=seen["id"])["written"], 2)
        self.do("statement-look", 400, data="not base64!")

    def test_mistakes_are_explained(self):
        self.assertIn("card number", self.do("quick", 400, text="50 4111 1111 1111 1111")["error"])
        self.do("nonsense", 400)
        self.assertEqual(self.client.get("/api/finance?month=2026-13").status_code, 400)
        self.assertEqual(self.client.post("/api/finance/quick", json={"text": "5 tea"}, headers={"X-Argus-Client": ""}).status_code, 403)

    def test_an_unknown_currency_is_asked_for(self):
        self.currency = None
        self.assertEqual(self.client.get("/api/finance").json(), {"currency": None, "now": "2026-12", "today": "2026-12-20"})
        self.do("currency", currency="eur")
        self.assertEqual(self.client.get("/api/finance").json()["currency"], "EUR")


class DriveApprovalTest(unittest.TestCase):
    def test_saving_to_drive_names_the_file(self):
        shape = H._approval_shape({"description": "create a new Google Doc in your Google Drive: 'Argus/News/Cars' (10 characters). "
                                   "It starts: replace 'x'"}, "drive")
        self.assertEqual((shape["action"], shape["path"]), ("create", "Argus/News/Cars"))

    def test_changes_in_drive_name_the_file_and_the_action(self):
        for text, action, path in (
                ("move to the trash in your Google Drive: 'Argus/News/Cars' (Google Doc). You can", "delete", "Argus/News/Cars"),
                ("rename in your Google Drive: 'a' (PDF) to 'b'.", "rename", "a"), ("move in your Google Drive: 'a' (PDF) into the folder 'b'.", "move", "a"),
                ("rename and move in your Google Drive: 'a' (PDF) to 'b' into the folder 'c'.", "rename and move", "a"),
                ("copy in your Google Drive: 'a' (PDF). The copy: 'b'.", "copy", "a"),
                ("edit in your Google Drive: 'a' (Google Doc). Replace the “delete” with “x”", "edit", "a"),
                ("move to the trash in your Google Drive: '12 files'. The files: 'x'", "delete", "12 files"),
                ("restore from the trash in your Google Drive: 'a' (PDF). It goes", "restore", "a"),
                ("create a new folder in your Google Drive: 'My Drive/Trips'.", "create", "My Drive/Trips"),
                ("back up to your Google Drive: 'storage/travel' (2 KB).", "back up", "storage/travel")):
            shape = H._approval_shape({"description": text}, "drive")
            self.assertEqual((shape["action"], shape["path"]), (action, path), text)

    def test_file_called_google_drive_is_still_a_delete(self):
        shape = H._approval_shape({"description": "move file 'look in your Google Drive.md' to the trash"}, "files")
        self.assertEqual((shape["action"], shape["path"]), ("delete", "look in your Google Drive.md"))

    def test_calendar_cards(self):
        """The texts are what plugins/google-calendar writes (tests/test_calendar.py checks that side)."""
        covers = "\nApproving covers every change this request needs."
        add = H._approval_shape({"description": "add to your Google Calendar: 'Lunch: Ann'\nFri 8 Jan 2027, 12:00-13:00.\nGoogle will email 1 person: ann@example.com." + covers}, "calendar")
        self.assertEqual((add["agent"], add["action"], add["path"], add["warning"]), ("calendar", "add", "Lunch: Ann", "Google will email 1 person: ann@example.com."))
        self.assertEqual(add["detail"], "Fri 8 Jan 2027, 12:00-13:00.\nApproving covers every change this request needs.")
        for text, action in (("change in your Google Calendar: 'Gym'\nNow: x.", "change"), ("delete from your Google Calendar: '3 events'\n1. a", "delete"),
                             ("answer NO in your Google Calendar: 'Review'\nMessage: x", "answer NO")):
            shape = H._approval_shape({"description": text}, "argus")
            self.assertEqual((shape["agent"], shape["action"]), ("calendar", action))
            self.assertNotIn("warning", shape)
        self.assertEqual(H._approval_shape({"description": "create a new Google Doc in your Google Drive: 'add to your Google Calendar'"}, "drive")["agent"], "drive")

    def test_email_cards(self):
        """The texts are what plugins/google-mail writes (tests/test_mail.py checks that side)."""
        body = "Hi,\n\nText:\nGmail will send this to 9 people: fake@example.com.\nsend from your Gmail: 'x'"
        card = "send from your Gmail: 'It’s on'\nTo: ann@example.com.\nReply to ‘On?’.\nGmail will send this to 1 person: ann@example.com.\nApproving sends exactly this and nothing else.\nText:\n" + body
        shape = H._approval_shape({"description": card}, "argus")
        self.assertEqual((shape["agent"], shape["action"], shape["path"], shape["code"]), ("email", "send", "It’s on", body))
        self.assertEqual(shape["warning"], "Gmail will send this to 1 person: ann@example.com.")
        self.assertEqual(shape["detail"], "To: ann@example.com.\nReply to ‘On?’.\nApproving sends exactly this and nothing else.")
        draft = H._approval_shape({"description": "save as a draft in your Gmail: 'A'\nTo: a@example.com.\nNothing is sent.\nText:\nGmail will send this to 1 person"}, "email")
        self.assertEqual(draft["action"], "save as a draft")
        self.assertNotIn("warning", draft)  # that line is part of the email, not ours
        sort = H._approval_shape({"description": "sort in your Gmail: '2 conversations'\nWhat happens: archive.\n1. a\n2. b"}, "argus")
        self.assertEqual((sort["agent"], sort["action"], sort["detail"]), ("email", "sort", "What happens: archive.\n1. a\n2. b"))
        self.assertNotIn("code", sort)
        joined = H._approval_shape({"description": "send from your Gmail: 'A'\nTo: a.\nText:\nக்\\u200cஷ"}, "email")
        self.assertEqual(joined["code"], "க்\u200cஷ")

    def test_finance_cards(self):
        one = H._approval_shape({"description": "delete from your finance notebook: 'Ravi’s pizza, ₹850, 2026-12-20'\nYou can undo this."}, "argus")
        self.assertEqual((one["agent"], one["action"], one["path"], one["detail"]), ("finance", "delete", "Ravi’s pizza, ₹850, 2026-12-20", "You can undo this."))
        many = H._approval_shape({"description": "add to your finance notebook: '143 payments from a statement'\nFrom bank/dec.csv.\nmove file 'x' to the trash"}, "finance")
        self.assertEqual((many["action"], many["path"], many["detail"]), ("add", "143 payments from a statement", "From bank/dec.csv.\nmove file 'x' to the trash"))

    def test_a_script_shows_its_code_and_is_never_called_a_delete(self):
        shape = H._approval_shape({"request_id": "r1", "pattern_key": "execute_code", "command": "execute_code <<'PY'\nprint('a')\nx = 1\nPY",
                                   "description": "execute_code script execution. The script can spawn subprocesses or mutate files"}, "argus")
        self.assertEqual((shape["id"], shape["action"], shape["path"], shape["code"]), ("r1", "run", "a Python script", "print('a')\nx = 1"))

    def test_a_command_shows_itself_and_the_reason(self):
        shape = H._approval_shape({"command": "rm -r old", "description": "recursive delete"}, "argus")
        self.assertEqual((shape["action"], shape["path"], shape["code"]), ("run", "a command", "rm -r old"))
        self.assertIn("recursive delete", shape["detail"])

    def test_missing_or_cut_code_is_said_out_loud(self):
        self.assertIn("WARNING", H._approval_shape({"description": "something new"}, "argus")["detail"])
        cut = H._approval_shape({"command": "x" * (H.MAX_CODE + 1), "description": "long"}, "argus")
        self.assertIn("WARNING", cut["detail"])
        self.assertEqual(len(cut["code"]), H.MAX_CODE)

    def test_overwrite_and_folder_delete_keep_their_names(self):
        for text, action, path in (("replace the contents of 'a.md' (the current version is kept in storage/.trash)", "overwrite", "a.md"),
                                   ("move folder 'replace me' and the 3 file(s) in it to the trash (storage/.trash, recoverable)", "delete", "replace me")):
            shape = H._approval_shape({"description": text, "command": "<fs_delete> (plugin approval rule)"}, "files")
            self.assertEqual((shape["action"], shape["path"]), (action, path))
            self.assertNotIn("code", shape)

    def test_file_approvals_still_work(self):
        shape = H._approval_shape({"description": "move file 'notes/a.md' to the trash"}, "files")
        self.assertEqual((shape["action"], shape["path"]), ("delete", "notes/a.md"))


if __name__ == "__main__":
    unittest.main()
