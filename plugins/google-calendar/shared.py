"""The safety code Calendar shares with Drive: plugins/drive/gws.py and permission.py.

One copy on purpose: both use the same Google sign-in, the same program and the same rule (one yes per
request), so a fix in one place protects both. Plugins aren't importable from each other, so the files
are loaded by path; scripts/deploy.py always copies both folders side by side.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


def _load(name: str):
    full = f"google_calendar_shared_{name}"
    if full not in sys.modules:
        path = Path(__file__).resolve().parent.parent / "drive" / f"{name}.py"
        spec = importlib.util.spec_from_file_location(full, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[full] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            del sys.modules[full]
            raise
    return sys.modules[full]


gws, permission = _load("gws"), _load("permission")
GoogleError, NotConnected = gws.DriveError, gws.NotConnected
NoPermission = permission.NoPermission

APP = "Google Calendar"
READS = {("calendar", c) for c in ("list_calendars", "list_events", "get_event", "search_events", "suggest_time")}
ALLOWED = frozenset({("auth", "status"), *READS,
                     *(("calendar", c) for c in ("create_event", "update_event", "delete_event", "respond_to_event"))})


def Gws(exe=None, **kw):
    return gws.Gws(exe, allowed=ALLOWED, app=APP, **kw)
