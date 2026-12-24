"""The Connect Google Drive button (web/backend/drive.py), with a fake gwscli: no network, no login.
Run: .venv\\Scripts\\python -m unittest tests.test_drive_connect"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"
sys.path.insert(0, str(WEB))

from backend import drive as D  # noqa: E402

LINK = "https://accounts.google.com/o/oauth2/v2/auth?client_id=x"
CLIENT = {"client_id": "1-a.apps.googleusercontent.com", "client_secret": "s3cret",
          "auth_uri": "https://accounts.google.com/o/oauth2/auth", "token_uri": "https://oauth2.googleapis.com/token"}


def client(**changes) -> bytes:
    return json.dumps({"installed": {**CLIENT, **changes}}).encode()


class FakeLogin:
    """Stands in for the running `gwscli auth login`: prints lines, then waits for finish()."""

    def __init__(self, lines):
        self.lines, self.over, self.code, self.killed = lines, threading.Event(), None, False
        self.stdout = self._read()

    def _read(self):
        yield from (line + "\n" for line in self.lines)
        self.over.wait(5)

    def finish(self, code=0):
        self.code = code
        self.over.set()

    def poll(self):
        return self.code

    def wait(self):
        return self.code

    def kill(self):
        self.killed = True
        self.finish(1)


class ConnectTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.commands, self.logins, self.secret_files, self.made = [], [], [], 0
        self.scopes, self.calendar_fails, self.gmail_fails = "drive.file", False, False
        self.signed_in, self.fail_create, self.login_lines = False, False, ["Please open:", LINK, "Waiting..."]
        self.d = D.Drive(home=self.home, credentials=self.home / "client.json", find_exe=lambda: "gwscli.exe",
                         install=lambda: "gwscli.exe", run=self.run_cli, popen=self.start_login)

    def run_cli(self, command, **kw):
        self.commands.append(command[1:3])
        done = lambda out="{}", code=0: subprocess.CompletedProcess(command, code, out, "")  # noqa: E731
        action = command[2]
        if action == "setup":
            path = Path(command[3].split("=", 1)[1])
            self.secret_files.append((path, path.read_bytes(), kw["input"]))
            self.d.credentials.write_text("{}")
        elif action == "status":
            return done("Granted the following scopes:\n" + "\n".join(f"  - https://www.googleapis.com/auth/{s}" for s in self.scopes.split()) if self.signed_in else "No logged in user found.")
        elif action == "list_calendars":
            if self.calendar_fails:
                return done('{"content": [{"text": "Calendar API has not been used"}], "isError": true}', 1)
        elif action == "list_labels" and self.gmail_fails:
            return done('{"content": [{"text": "Gmail API has not been used"}], "isError": true}', 1)
        elif action == "logout":
            self.signed_in = False
        elif action == "search_files":
            return done('{"files": []}')
        elif action == "create_file":
            if self.fail_create:
                return done('{"content": [{"text": "quota"}], "isError": true}', 1)
            self.made += 1
            return done(json.dumps({"id": f"f{self.made}", "mimeType": D.layout.FOLDER}))
        return done()

    def start_login(self, command, **kw):
        self.commands.append(command[1:])
        self.logins.append(FakeLogin(self.login_lines))
        return self.logins[-1]

    def guard_on(self, plugin_age=60):
        plugin = self.home / "plugins" / "drive"
        plugin.mkdir(parents=True, exist_ok=True)
        (self.home / "config.yaml").write_text("plugins:\n  enabled: [file-ops, drive]\n")
        (self.home / "gateway.pid").write_text("{}")
        for name in ("__init__.py", "guard.py", "permission.py"):
            (plugin / name).write_text("")
            os.utime(plugin / name, (time.time() - plugin_age,) * 2)

    def ready(self):
        self.guard_on()
        self.d.register(client())

    def until_idle(self):
        for _ in range(200):
            if self.d.phase == "idle":
                return
            time.sleep(0.01)
        self.fail("never finished")

    # ---- one-time setup

    def test_register_hands_over_the_file_and_deletes_the_copy(self):
        self.assertEqual(self.d.status()["state"], "setup")
        self.assertEqual(self.d.register(client())["state"], "ready")
        [(path, data, answer)] = self.secret_files
        self.assertEqual((data, answer), (client(), "Y\n"))
        self.assertFalse(path.exists(), "the client secret was left in the temp folder")

    def test_wrong_or_doctored_files_are_refused(self):
        bad = [b"", b"[]", b"{}", b'{"web": {}}', b"\xff\xfe", client(client_id="x"), client(client_secret=""),
               client(token_uri="https://oauth2.googleapis.com.evil.com/token"), client(auth_uri="http://accounts.google.com/x"),
               client(auth_uri="https://accounts.google.com@evil.com/x")]
        for data in bad:
            with self.assertRaises(ValueError, msg=data):
                self.d.register(data)
        self.assertEqual(self.commands, [])

    def test_unsigned_download_is_never_installed(self):
        source = self.home / "download"
        source.write_bytes(b"MZ not google")
        old = {k: os.environ.get(k) for k in ("USERPROFILE", "HOME")}
        os.environ.update(USERPROFILE=str(self.home), HOME=str(self.home))
        try:
            with self.assertRaisesRegex(D.ConnectError, "isn't signed by Google"):
                D.install_cli(verify=lambda p: False, url=source.as_uri())
            self.assertEqual(list((self.home / "bin").iterdir()), [])
            D.install_cli(verify=lambda p: True, url=source.as_uri())
            self.assertEqual([p.name for p in (self.home / "bin").iterdir()], ["gwscli.exe"])
        finally:
            for k, v in old.items():
                os.environ.pop(k) if v is None else os.environ.update({k: v})

    # ---- the guard comes first

    def test_no_sign_in_without_a_running_guard(self):
        self.d.register(client())
        self.commands.clear()
        cases = {"not installed": lambda: None, "installed after Hermes started": lambda: self.guard_on(plugin_age=-60),
                 "not enabled": lambda: (self.guard_on(), (self.home / "config.yaml").write_text("plugins:\n  enabled: [file-ops]\n"))}
        for name, prepare in cases.items():
            prepare()
            with self.assertRaisesRegex(D.ConnectError, "guard", msg=name):
                self.d.connect()
        self.assertEqual(self.logins, [])

    # ---- the button

    def test_click_sign_in_folders_connected(self):
        self.ready()
        self.assertEqual(self.d.connect(), {"url": LINK})
        self.assertEqual(self.commands[-1], ["auth", "login", "drive", "docs", "sheets"])
        self.assertEqual((self.d.status()["state"], self.d.status()["url"]), ("waiting", LINK))
        self.assertEqual(self.made, 0)
        self.signed_in = True
        self.logins[0].finish()
        self.until_idle()
        status = self.d.status()
        self.assertEqual((status["state"], status["foldersReady"], status["error"]), ("connected", True, None))
        self.assertTrue(all(f["url"].startswith("https://drive.google.com/") for f in status["folders"]))

    def test_second_click_reuses_the_same_sign_in(self):
        self.ready()
        self.assertEqual(self.d.connect(), self.d.connect())
        self.assertEqual(len(self.logins), 1)
        self.d.cancel()

    def test_only_a_google_link_is_opened(self):
        self.ready()
        self.login_lines = ["https://evil.com/login", "http://accounts.google.com/x", "https://accounts.google.com.evil.com/"]
        old, D.URL_WAIT = D.URL_WAIT, 0.2
        try:
            with self.assertRaisesRegex(D.ConnectError, "no sign-in link"):
                self.d.connect()
        finally:
            D.URL_WAIT = old
        self.assertTrue(self.logins[0].killed)
        self.assertEqual(self.d.status()["state"], "ready")

    def test_cancel_then_try_again(self):
        self.ready()
        self.d.connect()
        self.d.cancel()
        self.assertTrue(self.logins[0].killed)
        time.sleep(0.05)
        self.assertEqual((self.d.status()["state"], self.d.status()["error"]), ("ready", None))
        self.assertEqual(self.d.connect(), {"url": LINK})
        self.d.cancel()

    def test_refused_sign_in_is_explained(self):
        self.ready()
        self.login_lines.append("Error: access_denied")
        self.d.connect()
        self.logins[0].finish(1)
        self.until_idle()
        self.assertIn("access_denied", self.d.status()["error"])
        self.assertEqual(self.made, 0)

    def test_folder_failure_can_be_retried(self):
        self.ready()
        self.d.connect()
        self.signed_in = self.fail_create = True
        self.logins[0].finish()
        self.until_idle()
        status = self.d.status()
        self.assertEqual((status["state"], status["foldersReady"]), ("connected", False))
        self.assertIn("quota", status["error"])
        self.fail_create = False
        self.assertTrue(self.d.make_folders()["foldersReady"])
        self.assertIsNone(self.d.status()["error"])

    def test_disconnect_revokes_and_touches_no_files(self):
        self.ready()
        self.signed_in = True
        self.commands.clear()
        self.assertEqual(self.d.disconnect()["state"], "ready")
        self.assertIn(["auth", "logout"], self.commands)
        self.assertFalse([c for c in self.commands if c[0] == "drive"])

    # ---- Calendar: the same sign-in

    def calendar_on(self):
        folder = self.home / "plugins" / "google-calendar"
        folder.mkdir(parents=True, exist_ok=True)
        old = time.time() - 60
        for name in ("__init__.py", "changes.py"):
            (folder / name).write_text("")
            os.utime(folder / name, (old, old))
        (self.home / "config.yaml").write_text("plugins:\n  enabled: [drive, google-calendar]\n")

    def finish(self, scopes):
        self.scopes, self.signed_in = scopes, True
        self.logins[-1].finish()
        self.until_idle()

    def test_calendar_needs_its_own_guard_too(self):
        self.ready()
        self.assertFalse(self.d.calendar_status()["guardReady"])
        with self.assertRaisesRegex(D.ConnectError, "Google Calendar safety guard"):
            self.d.connect("calendar")
        self.calendar_on()
        self.assertTrue(self.d.calendar_status()["guardReady"])

    def test_connecting_calendar_keeps_drive(self):
        self.ready()
        self.calendar_on()
        self.signed_in = True  # Drive is connected
        self.assertEqual((self.d.status()["state"], self.d.calendar_status()["state"]), ("connected", "ready"))
        self.assertEqual(self.d.connect("calendar"), {"url": LINK})
        self.assertEqual(self.commands[-1], ["auth", "login", "drive", "docs", "sheets", "calendar"])
        self.assertEqual((self.d.status()["state"], self.d.calendar_status()["state"], self.d.calendar_status()["url"]), ("connected", "waiting", LINK))
        self.d.cancel("drive")  # the other card's Cancel doesn't touch this sign-in
        self.assertEqual(self.d.calendar_status()["state"], "waiting")
        with self.assertRaisesRegex(D.ConnectError, "already running"):
            self.d.connect("drive")
        self.finish("drive.file calendar calendar.readonly")
        self.assertEqual((self.d.status()["state"], self.d.calendar_status()["state"], self.d.calendar_status()["error"]), ("connected", "connected", None))
        self.assertEqual(self.made, 0)  # no Drive folders for a calendar sign-in

    def test_calendar_alone_does_not_ask_for_drive(self):
        self.ready()
        self.calendar_on()
        self.d.connect("calendar")
        self.assertEqual(self.commands[-1], ["auth", "login", "calendar"])
        self.finish("calendar")
        self.assertEqual((self.d.status()["state"], self.d.calendar_status()["state"]), ("ready", "connected"))

    def test_unticked_box_or_dead_calendar_is_explained(self):
        self.ready()
        self.calendar_on()
        self.d.connect("calendar")
        self.finish("drive.file calendar.readonly")
        self.assertEqual(self.d.calendar_status()["state"], "ready")
        self.assertIn("tick every box", self.d.calendar_status()["error"])
        self.assertIsNone(self.d.status()["error"])
        self.calendar_fails = True
        self.d.connect("calendar")
        self.finish("drive.file calendar")
        self.assertIn("has not been used", self.d.calendar_status()["error"])

    # ---- Gmail: the same again

    def gmail_on(self):
        self.calendar_on()
        folder = self.home / "plugins" / "google-mail"
        folder.mkdir(parents=True, exist_ok=True)
        for name in ("__init__.py", "changes.py"):
            (folder / name).write_text("")
            os.utime(folder / name, (time.time() - 60,) * 2)
        (self.home / "config.yaml").write_text("plugins:\n  enabled: [drive, google-calendar, google-mail]\n")

    def test_connecting_gmail_keeps_drive_and_calendar(self):
        self.ready()
        self.calendar_on()
        with self.assertRaisesRegex(D.ConnectError, "Gmail safety guard"):
            self.d.connect("gmail")
        self.gmail_on()
        self.scopes, self.signed_in = "drive.file calendar", True
        self.d.connect("gmail")
        self.assertEqual(self.commands[-1], ["auth", "login", "drive", "docs", "sheets", "calendar", "gmail"])
        self.assertEqual((self.d.card_status("gmail")["state"], self.d.calendar_status()["state"]), ("waiting", "connected"))
        self.finish("drive.file calendar gmail.modify gmail.send")
        self.assertEqual([self.d.status()["state"], self.d.calendar_status()["state"], self.d.card_status("gmail")["state"]], ["connected"] * 3)

    def test_gmail_needs_both_permissions_and_must_answer(self):
        self.ready()
        self.gmail_on()
        self.d.connect("gmail")
        self.finish("gmail.modify")  # the box for sending wasn't ticked
        self.assertEqual(self.d.card_status("gmail")["state"], "ready")
        self.assertIn("access to Gmail wasn't allowed", self.d.card_status("gmail")["error"])
        self.gmail_fails = True
        self.d.connect("gmail")
        self.finish("gmail.modify gmail.send")
        self.assertIn("has not been used", self.d.card_status("gmail")["error"])

    def test_waits_long_enough_for_a_slow_link(self):
        """Google's tool needed 26 seconds for Drive + Calendar + Gmail; a wait of 20 made connecting impossible."""
        self.assertGreaterEqual(D.URL_WAIT, 60)

    def test_disconnect_ends_both(self):
        self.ready()
        self.scopes, self.signed_in = "drive.file calendar", True
        self.assertEqual(self.d.calendar_status()["state"], "connected")
        self.d.disconnect()
        self.assertEqual((self.d.status()["state"], self.d.calendar_status()["state"]), ("ready", "ready"))


if __name__ == "__main__":
    unittest.main()
