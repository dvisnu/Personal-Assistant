"""The only door to Google: runs Google's official CLI (`gwscli`), one command at a time.

Used by Drive and, each with its own list of allowed commands, by plugins/google-calendar and google-mail.

Why not call the Drive REST API ourselves: from 2027-02-01 Google requires AI-driven tools to use
its MCP servers or gwscli. gwscli also keeps the login (this code never sees a token).

Safety, in code:
  - ALLOWED lists every command we may run. Sharing a file is not on it, so no agent can.
  - gwscli asks a person before some actions (trash). Only `confirmed=True` answers yes, and only
    changes.trash passes it, after the user approved that exact file.
  - Arguments go as a list with shell=False: a file name can never become a shell command.
    That only holds for a real .exe. Windows runs .cmd/.bat files (what `npm install` creates)
    through cmd.exe, which would interpret characters like & in a file name, so we refuse those.
  - Each flag is one `--name=value` item: a value starting with '-' can't pose as another flag.
No Hermes imports: testable on its own.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Callable, Optional

ALLOWED = {
    ("auth", "status"),
    ("drive", "search_files"), ("drive", "get_file_metadata"), ("drive", "create_file"),
    ("drive", "read_file_content"),
    ("drive", "trash_file"), ("drive", "update_file"), ("drive", "copy_file"),
    ("docs", "read_doc"), ("docs", "update_doc"),
    ("sheets", "get_values"), ("sheets", "update_values"), ("sheets", "append_values"),
}
TIMEOUT = 60
MAX_COMMAND = 32_000  # Windows refuses command lines over 32,767 characters

Run = Callable[..., subprocess.CompletedProcess]


class DriveError(RuntimeError):
    """Google or gwscli refused, failed or timed out. The message is safe to show the user."""
    status = 502  # what the web backend answers with


class NotConnected(DriveError):
    """gwscli is missing, or nobody is signed in."""


def find_exe() -> Optional[str]:
    """gwscli.exe where Google's Windows installer puts it, or on PATH."""
    installed = Path.home() / "bin" / "gwscli.exe"
    return str(installed) if installed.is_file() else shutil.which("gwscli.exe")


def quote(text: str) -> str:
    """A value inside a Drive search query. Without this, a name like  x' or title contains '
    would change what the query means."""
    return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"


def _error_text(stdout: str, stderr: str) -> str:
    """gwscli reports API errors as JSON ({"content": [{"text": ...}], "isError": true})."""
    for raw in (stdout, stderr):
        start = raw.find("{")
        if start < 0:
            continue
        try:
            content = json.loads(raw[start:]).get("content") or []
            text = " ".join(str(part.get("text") or "") for part in content).strip()
        except (ValueError, AttributeError):
            continue
        if text:
            return text[:500]
    return (stderr.strip() or stdout.strip() or "no error message")[:500]


class Gws:
    def __init__(self, exe: Optional[str] = None, run: Run = subprocess.run, allowed=frozenset(ALLOWED), app: str = "Google Drive"):
        self.exe = exe or find_exe()
        self.allowed, self.app = allowed, app
        self._run = run

    def _raw(self, service: str, action: str, flags: dict, confirmed: bool = False, timeout: int = TIMEOUT) -> str:
        if (service, action) not in self.allowed:
            raise DriveError(f"'{service} {action}' is not an allowed {self.app} command")
        if not self.exe:
            raise NotConnected("gwscli (Google's Workspace CLI) is not installed")
        if self.exe.lower().endswith((".cmd", ".bat")):
            raise NotConnected("gwscli must be Google's .exe, not the npm version (see gws.py)")
        command = [self.exe, service, action]
        for name, value in flags.items():
            if value is True:
                command.append(f"--{name}")
            elif isinstance(value, (list, tuple)):  # a flag that may be given more than once
                command.extend(f"--{name}={item}" for item in value)
            elif value not in (None, False):
                command.append(f"--{name}={value}")
        if len(subprocess.list2cmdline(command)) > MAX_COMMAND:
            raise DriveError("the text is too long to send in one go: split it into smaller parts")
        try:
            result = self._run(command, capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=timeout, shell=False,
                               **({"input": "ALLOW_ONCE\n"} if confirmed else {"stdin": subprocess.DEVNULL}),
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), env={**os.environ, "GWSCLI_TELEMETRY_ENABLED": "0"})
        except subprocess.TimeoutExpired:
            raise DriveError(f"{self.app} did not answer within {timeout} seconds. The action may "
                             "still have gone through: check before trying again") from None
        except OSError as exc:
            raise NotConnected(f"could not start gwscli: {exc}") from None
        stdout, stderr = result.stdout or "", result.stderr or ""
        text = (stdout + stderr).lower()
        if "no logged in user" in text or "no valid cached token" in text:
            raise NotConnected(f"{self.app} isn't connected: connect it on the Connections page of the web UI")
        if "confirmation required" in text:
            raise DriveError("Google wants its own confirmation for this action. Nothing was changed.")
        if result.returncode != 0 or '"iserror": true' in text[-400:]:
            raise DriveError(_error_text(stdout, stderr))
        return stdout

    def call(self, service: str, action: str, /, *, confirmed: bool = False, timeout: int = TIMEOUT, **flags) -> dict:
        """Run one command and return its JSON answer. (The / : Gmail has a flag that is itself called `action`.)"""
        out = self._raw(service, action, flags, confirmed, timeout)
        if not out.strip():
            return {}
        try:
            data = json.loads(out)
        except ValueError:
            raise DriveError(f"unexpected answer from gwscli: {out[:200]}") from None
        return data if isinstance(data, dict) else {"result": data}

    def check_login(self) -> None:
        """Raises NotConnected if nobody is signed in. Doesn't touch the user's files."""
        self.login_status()

    def login_status(self) -> str:
        """gwscli's own words: which permissions the user gave. Raises NotConnected if nobody is signed in."""
        return self._raw("auth", "status", {})
