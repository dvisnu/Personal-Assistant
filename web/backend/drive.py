"""The Connect Google Drive button: install gwscli, register the Google client, sign in, make folders.

The user clicks; this file does what would otherwise be terminal commands. gwscli prints a sign-in
link and waits on a local port. We hand that link to the browser and wait for gwscli to finish.
Passwords and tokens never pass through here: the user types them on Google's page, and gwscli
stores the result.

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
SERVICES = ("drive", "docs", "sheets")
MAX_DOWNLOAD = 100_000_000
URL_WAIT = 20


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
        self.phase = "idle"  # idle -> waiting (the user is on Google's page) -> folders -> idle
        self.url: Optional[str] = None
        self.error: Optional[str] = None
        self.process = None

    # ---------------------------------------------------------------- state

    def guard_ready(self) -> bool:
        """Is the guard enabled for Argus AND was Hermes started after it was installed?
        (Hermes loads plugin code only at start.)"""
        try:
            config = yaml.safe_load((self.home / "config.yaml").read_text(encoding="utf-8")) or {}
            enabled = (config.get("plugins") or {}).get("enabled") or []
            newest = max((self.home / "plugins" / "drive" / f).stat().st_mtime for f in ("__init__.py", "guard.py"))
            return "drive" in enabled and (self.home / "gateway.pid").stat().st_mtime > newest
        except (OSError, yaml.YAMLError, AttributeError):
            return False

    def signed_in(self) -> bool:
        exe = self.find_exe()
        if not exe or not self.credentials.is_file():
            return False
        try:
            gws.Gws(exe, run=self.run).check_login()
            return True
        except gws.DriveError:
            return False

    def status(self) -> dict:
        with self.lock:
            phase, url, error = self.phase, self.url, self.error
        ids = layout.load_ids(self.ids_file)
        if phase != "idle":
            state = phase
        elif not self.credentials.is_file():
            state = "setup"
        else:
            state = "connected" if self.signed_in() else "ready"
        return {
            "state": state, "guardReady": self.guard_ready(), "error": error,
            "url": url if state == "waiting" else None, "clientPage": CLIENT_PAGE, "notice": layout.NOTICE,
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

    def connect(self) -> dict:
        """Start the sign-in. Returns {url}: Google's page, for the browser to open."""
        with self.lock:
            if self.phase == "waiting" and self.url:
                return {"url": self.url}
            if self.phase != "idle":
                raise ConnectError("a sign-in is already running")
            if not self.guard_ready():
                raise ConnectError("the Drive safety guard isn't running in Hermes yet: deploy it and restart Hermes first")
            if not self.credentials.is_file():
                raise ConnectError("do the one-time Google setup first")
            exe = self.find_exe() or self.install()
            try:
                process = self.popen([exe, "auth", "login", *SERVICES], stdin=subprocess.DEVNULL,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                     encoding="utf-8", errors="replace", **_flags())
            except OSError as exc:
                raise ConnectError(f"couldn't start gwscli: {exc}") from None
            self.process, self.phase, self.url, self.error = process, "waiting", None, None
        found = threading.Event()
        threading.Thread(target=self._follow, args=(process, exe, found), daemon=True).start()
        found.wait(URL_WAIT)
        with self.lock:
            if self.process is process and self.url:
                return {"url": self.url}
            error = self.error
        self.cancel()
        raise ConnectError(error or "gwscli gave no sign-in link")

    def _follow(self, process, exe: str, found: threading.Event) -> None:
        """Runs beside the server: picks up the link, waits for the sign-in, then makes the folders."""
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
                self.phase = "folders"
        found.set()
        if code == 0:
            self._make_folders(exe)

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
            self.phase = "folders"
        self._make_folders(self.find_exe())
        return self.status()

    def cancel(self) -> None:
        with self.lock:
            process, self.process = self.process, None
            if process is not None:
                self.phase, self.url, self.error = "idle", None, None
        if process is not None and process.poll() is None:
            process.kill()

    def disconnect(self) -> dict:
        """Revoke the login at Google. Files and folders in Drive stay."""
        self.cancel()
        with self.lock:
            if self.phase != "idle":
                raise ConnectError("still creating the folders; try again in a moment")
            exe = self.find_exe()
            if exe:
                try:
                    self.run([exe, "auth", "logout"], input="Y\n", capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=60, **_flags())
                except (OSError, subprocess.TimeoutExpired) as exc:
                    raise ConnectError(f"couldn't sign out: {exc}") from None
            if self.signed_in():
                raise ConnectError("Google still shows this PC as signed in; try again")
            self.error = None
        return self.status()
