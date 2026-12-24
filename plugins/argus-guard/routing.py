"""Every delegation must name a specialist, in the form Hermes listens to (Lesson 24).

Hermes reads `profile` only inside `tasks`. In the short form delegate_task(profile=..., goal=...) it drops
the profile without a word: the helper then runs as a copy of Argus, with Argus's tools and without
specialist-guard's limits. Gemini did that in a fresh install, both times it delegated (2026-12-24).
"""
from __future__ import annotations

from typing import Any, Optional

from .outage import _profile, _tasks

CONTROL = {"list", "steer", "stop", "continue"}  # these start nothing new


def check(tool: str, args: Any) -> Optional[str]:
    """None = fine; otherwise the message for the blocked call."""
    if tool != "delegate_task":
        return None
    args = args if isinstance(args, dict) else {}
    if str(args.get("action") or "").strip().lower() in CONTROL:
        return None
    if args.get("tasks") and all(_profile(t) for t in _tasks(args)):
        return None
    return ("argus-guard blocked 'delegate_task': nothing ran, because no specialist was named where Hermes looks for it. "
            "Call it again with the profile INSIDE tasks: {\"tasks\": [{\"profile\": \"<specialist>\", \"goal\": \"<self-contained goal>\"}]}")
