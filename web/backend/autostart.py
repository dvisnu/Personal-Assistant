"""Start Argus when you sign in to Windows: one entry in the list Task Manager shows under Startup apps.

Only for this Windows user, no administrator rights. Switching it off removes the entry.
"""
from __future__ import annotations

import sys
from pathlib import Path

from .config import REPO

RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
SWITCHED = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"  # where Task Manager remembers "Disabled"
NAME = "Argus"


def command() -> list[str]:
    python = Path(sys.executable).with_name("pythonw.exe")  # the same Python, without a window
    return [str(python), str(REPO / "scripts" / "start.py"), "--background"]


def _value(folder: str, name: str):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, folder) as key:
            return winreg.QueryValueEx(key, name)[0]
    except OSError:
        return None


def _drop(folder: str, name: str) -> None:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, folder, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, name)
    except FileNotFoundError:
        pass


def on(name: str = NAME) -> bool:
    if not _value(RUN, name):
        return False
    switched = _value(SWITCHED, name)
    return not (isinstance(switched, bytes) and switched and switched[0] & 1)  # odd = switched off in Task Manager


def switch(yes: bool, name: str = NAME) -> None:
    import winreg
    if not yes:
        _drop(RUN, name)
        return
    _drop(SWITCHED, name)
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN) as key:
        winreg.SetValueEx(key, name, 0, winreg.REG_SZ, " ".join(f'"{part}"' if " " in part or part.endswith((".exe", ".py")) else part for part in command()))
