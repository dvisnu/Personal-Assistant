"""Windows notifications, with Windows' own Snooze. No extra program: PowerShell hands the text to Windows.

The text goes in as data (an environment variable with XML), never as part of a command. A click opens the
Planner in the browser; it never changes anything by itself.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

APP = "Argus.Assistant"  # Windows shows its DisplayName and icon on the notification
ICON = Path(__file__).with_name("argus.png")
SNOOZE = ((5, "5 minutes"), (15, "15 minutes"), (60, "1 hour"), (240, "4 hours"))
SCRIPT = """
$ErrorActionPreference = 'Stop'
$null = [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
$null = [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime]
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml($env:ARGUS_TOAST)
$notifier = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:ARGUS_APP)
$notifier.Show((New-Object Windows.UI.Notifications.ToastNotification $xml))
Write-Output $notifier.Setting
"""


class ToastError(RuntimeError):
    pass


def _clean(text: str) -> str:
    return escape("".join(c for c in text if c.isprintable()))


def xml(title: str, lines: list[str], url: str, snooze: bool = True) -> str:
    choices = "".join(f'<selection id="{m}" content="{name}"/>' for m, name in SNOOZE)
    actions = (f'<actions><input id="t" type="selection" defaultInput="15">{choices}</input>'
               '<action activationType="system" arguments="snooze" hint-inputId="t" content=""/>'
               '<action activationType="system" arguments="dismiss" content=""/></actions>') if snooze else ""
    stays = 'scenario="reminder" ' if snooze else ""  # until you close it
    return (f'<toast {stays}activationType="protocol" launch={quoteattr(url)}><visual><binding template="ToastGeneric">'
            f'<text>{_clean(title)}</text>{"".join(f"<text>{_clean(x)}</text>" for x in lines[:3])}</binding></visual>{actions}</toast>')


def _register() -> None:
    """Tells Windows the name and picture. Only for this Windows user."""
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\AppUserModelId\{APP}") as key:
        winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, "Argus")
        winreg.SetValueEx(key, "IconUri", 0, winreg.REG_SZ, str(ICON))


def show(title: str, lines: list[str], url: str, snooze: bool = True, run=subprocess.run) -> None:
    """Raises ToastError if Windows wouldn't show it."""
    try:
        _register()
        done = run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", SCRIPT], capture_output=True, text=True, encoding="utf-8", errors="replace",
                   timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), env={**os.environ, "ARGUS_TOAST": xml(title, lines, url, snooze), "ARGUS_APP": APP})
    except (OSError, subprocess.SubprocessError) as exc:
        raise ToastError(f"Windows couldn't show the notification: {exc}") from None
    if done.returncode:
        raise ToastError("Windows couldn't show the notification: " + ((done.stderr or "").strip().splitlines() or ["no reason given"])[0][:200])
    setting = (done.stdout or "").strip()
    if setting and setting != "Enabled":
        raise ToastError("Notifications from Argus are switched off in Windows: Settings > System > Notifications")
