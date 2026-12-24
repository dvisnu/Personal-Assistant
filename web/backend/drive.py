"""The Connect buttons for Google Drive, Calendar and Gmail: install gwscli, register the Google client, sign in,
make the Drive folders.

The user clicks; this file does what would otherwise be terminal commands. gwscli prints a sign-in
link and waits on a local port. We hand that link to the browser and wait for gwscli to finish.
Passwords and tokens never pass through here: the user types them on Google's page, and gwscli
stores the result.

One sign-in for all: gwscli keeps a single login with a list of what the user allowed. So connecting
Gmail asks Google for Drive AND Gmail when Drive is already connected (otherwise Drive would be
lost), and signing out ends everything. What is connected is read from that list, never assumed: on Google's
page the user can leave a box unticked.

Sign-in is refused until the Drive guard runs in Hermes (guard_ready): otherwise Argus's terminal
could use the new login without asking.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import threading
import urllib.request
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urlparse

import yaml

from .config import HERMES_HOME, gws, layout

DOWNLOAD = "https://dl.google.com/workspace-cli/windows/gwscli.exe"
# "Personal mode": only this Google account can sign in, no app review, no weekly re-login.
CLIENT_PAGE = ("https://console.cloud.google.com/auth/overview/personal"
               "?apis=ws,wsmcp,tasksmcp&clientType=desktop&isAgent=true")
SERVICES = {"drive": ("drive", "docs", "sheets"), "calendar": ("calendar",), "gmail": ("gmail",)}  # what each button asks for
SCOPE = {"drive": {"drive.file"}, "calendar": {"calendar"}, "gmail": {"gmail.modify", "gmail.send"}}  # the permissions that show it was allowed
NAMES = {"drive": "Google Drive", "calendar": "Google Calendar", "gmail": "Gmail"}
GUARD_FILES = {"drive": ("drive/__init__.py", "drive/guard.py", "drive/permission.py"),
               "calendar": ("google-calendar/__init__.py", "google-calendar/changes.py"),
               "gmail": ("google-mail/__init__.py", "google-mail/changes.py")}
PLUGIN = {"drive": "drive", "calendar": "google-calendar", "gmail": "google-mail"}
TRY = {"calendar": ("list_calendars", {"pageSize": 1}), "gmail": ("list_labels", {})}  # one harmless question, to see that it works
MAX_DOWNLOAD = 100_000_000
URL_WAIT = 90  # seconds until gwscli prints Google's link. It looks up each command's permissions first: 3 s for Calendar, 26 s measured with Gmail


class ConnectError(RuntimeError):
    status = 409


def _flags() -> dict:
    return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0),
            "env": {**os.environ, "GWSCLI_TELEMETRY_ENABLED": "0"}}


def signed_by_google(path: Path) -> bool:
    """Windows checks the file's signature: untouched since Google LLC signed it?"""
    script = ("$s = Get-AuthenticodeSignature -LiteralPath $env:ARGUS_CHECK; "
              "if ($s.Status -eq 'Valid') { $s.SignerCertificate.Subject }")
    result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                            capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                            env={**os.environ, "ARGUS_CHECK": str(path)})
    return re.search(r"(^|, )O=Google LLC(,|$)", result.stdout.strip()) is not None


def install_cli(verify: Callable[[Path], bool] = signed_by_google, url: str = DOWNLOAD) -> str:
    """Download gwscli.exe to where Google's own installer puts it. Runs only if Google signed it."""
    target = Path.home() / "bin" / "gwscli.exe"
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name("gwscli.download.exe")
    try:
        with urllib.request.urlopen(url, timeout=60) as response:
            data = response.read(MAX_DOWNLOAD + 1)
        if len(data) > MAX_DOWNLOAD:
            raise ConnectError("the download from Google is far bigger than expected, so it was dropped")
        temp.write_bytes(data)
        if not verify(temp):
            raise ConnectError("the downloaded tool isn't signed by Google, so it was not installed")
        os.replace(temp, target)
    except OSError as exc:
        raise ConnectError(f"couldn't install Google's Drive tool: {exc}") from None
    finally:
        temp.unlink(missing_ok=True)
    return str(target)


def check_client(data: bytes) -> None:
    """Is this the file Google's page gives you? The addresses matter: a doctored file could send
    the sign-in, and the client secret, to someone else's server."""
    wrong = "that isn't the client file from Google's page (a JSON file for a Desktop app)"
    try:
        client = json.loads(data)["installed"]
        auth, token = urlparse(client["auth_uri"]), urlparse(client["token_uri"])
        ok = str(client["client_id"]).endswith(".apps.googleusercontent.com") and bool(client["client_secret"])
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ValueError(wrong) from None
    if not ok:
        raise ValueError(wrong)
    if (auth.scheme, auth.hostname, token.scheme, token.hostname) != (
            "https", "accounts.google.com", "https", "oauth2.googleapis.com"):
        raise ValueError("that client file doesn't point to Google's sign-in servers, so it was not used")


class Drive:
    def __init__(self, home: Path = HERMES_HOME, credentials: Optional[Path] = None,
                 find_exe=gws.find_exe, install=install_cli, run=subprocess.run, popen=subprocess.Popen):
        self.home = home
        self.ids_file = home / "plugin-data" / "drive" / "folders.json"
        self.credentials = credentials or Path(os.environ.get("APPDATA") or Path.home()) / "gwscli" / "client_credentials.json"
        self.find_exe, self.install, self.run, self.popen = find_exe, install, run, popen
        self.lock = threading.RLock()
        self.phase = "idle"  # idle -> waiting (the user is on Google's page) -> folders or checking -> idle
        self.app = "drive"  # which button the phase and the error belong to
        self.url: Optional[str] = None
        self.error: Optional[str] = None
        self.process = None

    # ---------------------------------------------------------------- state

    def guard_ready(self, app: str = "drive") -> bool:
        """Is the guard enabled for Argus AND was Hermes started after it was installed?
        (Hermes loads plugin code only at start.) The others need their own plugin and Drive's guard."""
        needed = dict.fromkeys(("drive", app))
        try:
            config = yaml.safe_load((self.home / "config.yaml").read_text(encoding="utf-8")) or {}
            enabled = (config.get("plugins") or {}).get("enabled") or []
            newest = max((self.home / "plugins" / f).stat().st_mtime for a in needed for f in GUARD_FILES[a])
            return all(PLUGIN[a] in enabled for a in needed) and (self.home / "gateway.pid").stat().st_mtime > newest
        except (OSError, yaml.YAMLError, AttributeError):
            return False

    def allowed(self) -> set[str]:
        """What the user is signed in for: some of {"drive", "calendar", "gmail"}."""
        exe = self.find_exe()
        if not exe or not self.credentials.is_file():
            return set()
        try:
            text = gws.Gws(exe, run=self.run).login_status()
        except gws.DriveError:
            return set()
        scopes = set(re.findall(r"googleapis\.com/auth/([\w.]+)", text))
        return {app for app, scope in SCOPE.items() if scope <= scopes}

    def signed_in(self, app: str = "drive") -> bool:
        return app in self.allowed()

    def _state(self, app: str) -> tuple[str, Optional[str], Optional[str]]:
        """(state, sign-in link, error) of one card. The other card's sign-in doesn't show here."""
        with self.lock:
            mine = self.app == app
            phase, url, error = (self.phase, self.url, self.error) if mine else ("idle", None, None)
        if phase != "idle":
            return phase, url if phase == "waiting" else None, error
        if not self.credentials.is_file():
            return "setup", None, error
        return "connected" if self.signed_in(app) else "ready", None, error

    def card_status(self, app: str) -> dict:
        """Calendar or Gmail."""
        state, url, error = self._state(app)
        return {"state": state, "guardReady": self.guard_ready(app), "error": error, "url": url}

    def calendar_status(self) -> dict:
        return self.card_status("calendar")

    def status(self) -> dict:
        state, url, error = self._state("drive")
        ids = layout.load_ids(self.ids_file)
        return {
            "state": state, "guardReady": self.guard_ready(), "error": error,
            "url": url, "clientPage": CLIENT_PAGE, "notice": layout.NOTICE,
            "foldersReady": state == "connected" and set(ids) == set(layout.FOLDERS),
            "folders": [{"name": name, "purpose": purpose, "root": key == layout.ROOT,
                         "url": f"https://drive.google.com/drive/folders/{ids[key]}" if state == "connected" and key in ids else None}
                        for key, (name, purpose) in layout.FOLDERS.items()],
        }

    # ---------------------------------------------------------------- actions

    def register(self, data: bytes) -> dict:
        """One time: tell gwscli which Google client is ours."""
        check_client(data)
        with self.lock:
            if self.phase != "idle":
                raise ConnectError("a sign-in is already running")
            exe = self.find_exe() or self.install()
            fd, name = tempfile.mkstemp(suffix=".json")
            try:
                with os.fdopen(fd, "wb") as fh:
                    fh.write(data)
                result = self.run([exe, "auth", "setup", f"--oauth_client_file={name}"], input="Y\n",
                                  capture_output=True, text=True, encoding="utf-8", errors="replace",
                                  timeout=60, **_flags())
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise ConnectError(f"couldn't register the Google client: {exc}") from None
            finally:
                Path(name).unlink(missing_ok=True)  # it holds the client secret
            if result.returncode != 0 or not self.credentials.is_file():
                raise ConnectError("gwscli didn't accept the client file: "
                                   + ((result.stderr or result.stdout or "").strip()[-200:] or "no reason given"))
            self.error = None
        return self.status()

    def connect(self, app: str = "drive") -> dict:
        """Start the sign-in. Returns {url}: Google's page, for the browser to open."""
        also = self.allowed() - {app}  # already connected: ask for it again, or the new login would lack it
        with self.lock:
            if self.phase == "waiting" and self.url and self.app == app:
                return {"url": self.url}
            if self.phase != "idle":
                raise ConnectError("a sign-in is already running")
            if not self.guard_ready(app):
                raise ConnectError(f"the {NAMES[app]} safety guard isn't running in Hermes yet: deploy it and restart Hermes first")
            if not self.credentials.is_file():
                raise ConnectError("do the one-time Google setup first")
            exe = self.find_exe() or self.install()
            services = [s for a in SERVICES if a == app or a in also for s in SERVICES[a]]
            try:
                process = self.popen([exe, "auth", "login", *services], stdin=subprocess.DEVNULL,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                     encoding="utf-8", errors="replace", **_flags())
            except OSError as exc:
                raise ConnectError(f"couldn't start gwscli: {exc}") from None
            self.process, self.phase, self.url, self.error, self.app = process, "waiting", None, None, app
        found = threading.Event()
        threading.Thread(target=self._follow, args=(process, exe, found, app), daemon=True).start()
        found.wait(URL_WAIT)
        with self.lock:
            if self.process is process and self.url:
                return {"url": self.url}
            error = self.error
        self.cancel()
        raise ConnectError(error or f"Google's tool gave no sign-in link within {URL_WAIT} seconds: try again")

    def _follow(self, process, exe: str, found: threading.Event, app: str = "drive") -> None:
        """Runs beside the server: picks up the link, waits for the sign-in, then makes the folders or tries the app."""
        lines: list[str] = []
        for line in process.stdout:
            line = line.strip()
            parts = urlparse(line)
            if parts.scheme == "https" and parts.hostname == "accounts.google.com":
                with self.lock:
                    if self.process is process:
                        self.url = line
                found.set()
            elif line:
                lines.append(line)
        code = process.wait()
        with self.lock:
            if self.process is not process:  # cancelled, or a newer sign-in took over
                found.set()
                return
            self.process, self.url = None, None
            if code != 0:
                error = next((x for x in lines if x.lower().startswith("error")), "")
                self.phase, self.error = "idle", f"Google sign-in didn't finish. {error}".strip()[:300]
            else:
                self.phase = "folders" if app == "drive" else "checking"
        found.set()
        if code == 0:
            self._make_folders(exe) if app == "drive" else self._check(exe, app)

    def _check(self, exe: str, app: str) -> None:
        """Signed in isn't the same as working: ask one small thing before saying "connected"."""
        error = None
        try:
            if not self.signed_in(app):
                error = f"You signed in, but access to {NAMES[app]} wasn't allowed. Connect again and tick every box on Google's page."
            else:
                action, flags = TRY[app]
                gws.Gws(exe, run=self.run, allowed={(app, action)}, app=NAMES[app]).call(app, action, **flags)
        except Exception as exc:  # a background thread: an unreported error would look like "still working"
            error = f"Signed in, but {NAMES[app]} doesn't answer: {exc}"
        with self.lock:
            self.phase, self.error = "idle", error

    def _make_folders(self, exe: str) -> None:
        error = None
        try:
            layout.ensure(gws.Gws(exe, run=self.run), self.ids_file)
        except Exception as exc:  # a background thread: an unreported error would look like "still working"
            error = f"Signed in, but the folders aren't complete: {exc}"
        with self.lock:
            self.phase, self.error = "idle", error

    def make_folders(self) -> dict:
        """Try again after a failure: creates only what is missing."""
        with self.lock:
            if self.phase != "idle":
                raise ConnectError("a sign-in is already running")
            if not self.signed_in():
                raise ConnectError("connect Google Drive first")
            self.phase, self.app = "folders", "drive"
        self._make_folders(self.find_exe())
        return self.status()

    def cancel(self, app: Optional[str] = None) -> None:
        """app: only that card's sign-in (the other card may have started its own). None = whatever runs."""
        with self.lock:
            if app is not None and app != self.app:
                return
            process, self.process = self.process, None
            if process is not None:
                self.phase, self.url, self.error = "idle", None, None
        if process is not None and process.poll() is None:
            process.kill()

    def disconnect(self) -> dict:
        """Revoke the login at Google, for Drive, Calendar and Gmail together. Files, events and emails stay."""
        self.cancel()
        with self.lock:
            if self.phase != "idle":
                raise ConnectError("still finishing the sign-in; try again in a moment")
            exe = self.find_exe()
            if exe:
                try:
                    self.run([exe, "auth", "logout"], input="Y\n", capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=60, **_flags())
                except (OSError, subprocess.TimeoutExpired) as exc:
                    raise ConnectError(f"couldn't sign out: {exc}") from None
            if self.allowed():
                raise ConnectError("Google still shows this PC as signed in; try again")
            self.error = None
        return self.status()
