"""drive: Google Drive for the assistant. This step registers only the guard (guard.py); the
Drive tools and their permission prompt come next. The user connects in the web UI."""
from __future__ import annotations

from . import guard


def register(ctx) -> None:
    def pre_tool_call(tool_name: str, args=None, **kw):
        message = guard.check(tool_name, args)
        return {"action": "block", "message": message} if message else None

    ctx.register_hook("pre_tool_call", pre_tool_call)
