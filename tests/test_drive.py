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
import permission as P  # noqa: E402
import reader as R  # noqa: E402


class FakeDrive:
    """Stands in for subprocess.run: answers gwscli commands from an in-memory Drive."""

    def __init__(self):
        self.files, self.calls = {}, []
        self.signed_in, self.fail_on, self.search_lags = True, None, False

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
                f for f in self.files.values()
                if any(f"value = '{p['value']}'" in flags["query"] for p in f["appProperties"])]
            return done(json.dumps({"files": hits}))
        if action == "create_file":
            tag = json.loads(flags["addAppProperties"])
            return done(json.dumps(self.files[self.add(flags["title"], tag["value"], flags.get("parentId", "mydrive"))]))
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
        for service, action in (("drive", "share_file"), ("drive", "trash_file"), ("drive", "update_file"), ("gmail", "send_message"), ("auth", "login")):
            with self.assertRaises(G.DriveError):
                self.gws.call(service, action)
        self.assertEqual(self.drive.calls, [])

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
    ARGS = {"words": "resume"}

    def setUp(self):
        self.now = 0.0
        self.p = P.ReadPermission(clock=lambda: self.now)

    def ask(self, args=ARGS, session="s1", turn="t1"):
        return self.p.before_call("drive_search", args, session, turn, "x")

    def test_one_yes_covers_the_rest_of_the_request(self):
        self.assertEqual(self.ask()["action"], "approve")
        self.p.check_in("drive_search", self.ARGS, "s1")  # Hermes runs the tool = the user said yes
        self.assertIsNone(self.p.before_call("drive_read", {"file_id": "a"}, "s1", "t1", "x"))
        self.p.check_in("drive_read", {"file_id": "a"}, "s1")

    def test_a_new_message_session_or_ten_minutes_asks_again(self):
        self.ask()
        self.p.check_in("drive_search", self.ARGS, "s1")
        self.assertIsNotNone(self.ask(turn="t2"))
        self.assertIsNotNone(self.ask(session="s2"))
        self.now = P.GRANT_SECONDS + 1
        self.assertEqual(self.ask()["action"], "approve")

    def test_a_no_opens_nothing(self):
        self.ask()  # denied: Hermes never runs the tool
        for args in (self.ARGS, {"words": "other"}):
            self.assertEqual(self.ask(args)["action"], "block")
        with self.assertRaises(P.NoPermission):  # the blocked call left no ticket either
            self.p.check_in("drive_search", {"words": "other"}, "s1")
        self.assertEqual(self.ask(turn="t2")["action"], "approve")  # a new message may ask again

    def test_side_by_side_calls_show_one_card(self):
        self.assertEqual(self.ask()["action"], "approve")
        self.assertEqual(self.ask({"words": "cv"})["action"], "block")  # the first card is still open
        self.p.check_in("drive_search", self.ARGS, "s1")  # yes
        self.assertIsNone(self.ask({"words": "cv"}))

    def test_tool_refuses_if_the_hook_never_ran(self):
        with self.assertRaises(P.NoPermission):
            self.p.check_in("drive_search", self.ARGS, "s1")

    def test_ticket_is_for_one_exact_call(self):
        self.ask()
        for tool, args, session in (("drive_read", self.ARGS, "s1"), ("drive_search", {"words": "bank"}, "s1"), ("drive_search", self.ARGS, "s2")):
            with self.assertRaises(P.NoPermission):
                self.p.check_in(tool, args, session)
        self.p.check_in("drive_search", self.ARGS, "s1")
        with self.assertRaises(P.NoPermission):
            self.p.check_in("drive_search", self.ARGS, "s1")

    def test_without_ids_every_call_asks(self):
        for _ in range(2):
            self.assertIsNotNone(self.ask(session="", turn=""))
            self.p.check_in("drive_search", self.ARGS, "")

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
        for bad in ({}, {"kind": "exe"}, {"days": 0}, {"words": "   "}):
            with self.assertRaises(ValueError):
                R.build_query(**bad)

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

    def test_prompt_text_is_one_short_line(self):
        text = R.describe("drive_search", {"words": "a\nb\" " + "z" * 500, "days": 7})
        self.assertNotIn("\n", text)
        self.assertLess(len(text), 160)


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

    def test_asks_then_runs_then_does_not_ask_again(self):
        ids = {"session_id": "s", "turn_id": "t", "task_id": "k"}
        self.assertEqual(self.hook("drive_search", {"words": "cv"}, **ids)["action"], "approve")
        self.assertEqual(json.loads(self.tools["drive_search"]({"words": "cv"}, session_id="s", task_id="k"))["count"], 0)
        self.assertIsNone(self.hook("drive_read", {"file_id": "a"}, **ids))

    def test_never_reaches_google_without_the_hook(self):
        for name, args in (("drive_search", {"words": "cv"}), ("drive_read", {"file_id": "a"})):
            self.assertIn("permission", json.loads(self.tools[name](args, session_id="s"))["error"])
        self.assertEqual(self.reached, [])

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
                           ("read_file", {"path": r"C:\Users\x\AppData\Roaming\gwscli\token.json"})):
            self.assertIn("blocked", guard.check(tool, args) or "", tool)

    def test_everything_else_is_untouched(self):
        for tool, args in (("terminal", {"command": "dir"}), ("terminal", None), ("delegate_task", {"goal": "what is gwscli?"})):
            self.assertIsNone(guard.check(tool, args))

    def test_known_gap_disguised_command(self):
        """A text check, not a sandbox. If this starts failing, the guard got better: update guard.py."""
        self.assertIsNone(guard.check("terminal", {"command": "& $HOME/bin/gws*i.exe auth status"}))


if __name__ == "__main__":
    unittest.main()
