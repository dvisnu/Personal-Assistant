"""job-guard: a scheduled job does what you said yes to, and nothing else. The rules are in guard.py.

Hermes blocks the call if a pre_tool_call hook raises, so an error here fails closed.
"""
from __future__ import annotations

from pathlib import Path

from .guard import Guard


def register(ctx) -> None:
    def guard() -> Guard:
        from hermes_constants import get_routing_process_hermes_home

        return Guard(Path(get_routing_process_hermes_home()))  # the same folder for Argus and every specialist

    def pre_tool_call(tool_name: str, args=None, session_id="", **kw):
        message = guard().before(session_id or "", tool_name, args)
        return {"action": "block", "message": message} if message else None

    def post_tool_call(tool_name: str, args=None, result=None, session_id="", **kw):
        guard().after(session_id or "", tool_name, args, result)

    def subagent_start(parent_session_id="", child_session_id="", **kw):
        guard().child(parent_session_id or "", child_session_id or "")

    ctx.register_hook("pre_tool_call", pre_tool_call)
    ctx.register_hook("post_tool_call", post_tool_call)
    ctx.register_hook("subagent_start", subagent_start)
