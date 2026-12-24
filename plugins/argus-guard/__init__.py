"""argus-guard: limits for Argus itself. See settings.py, outage.py and routing.py for the three rules.

Hermes blocks the call if a pre_tool_call hook raises, so an error here fails closed.
"""
from __future__ import annotations

from pathlib import Path

from . import outage, routing, settings


def register(ctx) -> None:
    outages = outage.Outage()

    def pre_tool_call(tool_name: str, args=None, session_id="", turn_id="", **kw):
        from hermes_constants import get_routing_process_hermes_home

        message = (settings.check(Path(get_routing_process_hermes_home()), tool_name, args)
                   or outages.check(session_id, turn_id, tool_name, args)
                   or routing.check(tool_name, args))
        return {"action": "block", "message": message} if message else None

    def post_tool_call(tool_name: str, args=None, result=None, session_id="", turn_id="", **kw):
        if tool_name == "delegate_task":
            outages.record(session_id, turn_id, args, result)

    ctx.register_hook("pre_tool_call", pre_tool_call)
    ctx.register_hook("post_tool_call", post_tool_call)
