"""Unit tests for plugins/drive (fake gwscli: no network, no login)."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "plugins" / "drive"))
import guard  # noqa: E402
import gws as G  # noqa: E402
import layout as L  # noqa: E402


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
        for service, action in (("drive", "share_file"), ("drive", "trash_file"), ("gmail", "send_message"), ("auth", "login")):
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
