"""The safety code Gmail shares with Drive and Calendar: plugins/drive/gws.py and permission.py.

One copy on purpose (see plugins/google-calendar/shared.py): same sign-in, same program, same rules.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


def _load(name: str):
    full = f"google_mail_shared_{name}"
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

APP = "Gmail"
READS = ("search_threads", "get_thread", "get_message", "list_drafts", "get_draft", "list_labels", "list_filters")
WRITES = ("send_message", "reply", "forward", "create_draft", "update_draft", "label_thread", "unlabel_thread", "trash_thread",
          "untrash_thread", "mark_thread_spam", "create_label", "create_filter")
ALLOWED = frozenset({("auth", "status"), *(("gmail", c) for c in READS + WRITES)})


def Gws(exe=None, **kw):
    return gws.Gws(exe, allowed=ALLOWED, app=APP, **kw)
