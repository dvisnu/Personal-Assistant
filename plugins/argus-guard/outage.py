"""When a specialist couldn't run, Argus stops and says so (Lesson 19).

The SOUL already said "if a delegation fails, say so". The model that was in charge when it mattered
(the weakest fallback, because the main model was down too) kept trying for five minutes. So: after a
failed delegation, the tools it could use for a workaround are blocked until the user's next message.
Still allowed: web search (the SOUL lets Argus answer a research question itself, marked unverified)
and OTHER specialists. Hermes already retried and tried the fallback model, so no second try here.
"""
from __future__ import annotations

import json
import threading
import time
from typing import Any, Callable, Optional

FAILED = {"failed", "error", "timeout"}
BLOCKED = {"terminal", "process", "execute_code", "read_file", "search_files", "write_file", "patch", "computer_use"}
BLOCKED_PREFIX = "browser_"
KEEP_SECONDS = 3600


def _tasks(args: Any) -> list[dict]:
    """delegate_task takes {"tasks": [...]} or one flat {"profile", "goal"}."""
    args = args if isinstance(args, dict) else {}
    tasks = args.get("tasks")
    if isinstance(tasks, str):
        try:
            tasks = json.loads(tasks)
        except ValueError:
            tasks = None
    return [t if isinstance(t, dict) else {} for t in tasks] if isinstance(tasks, list) and tasks else [args]


def _profile(task: dict) -> str:
    return str(task.get("profile") or "").strip().lower()


def failures(args: Any, result: Any) -> dict[str, str]:
    """{specialist: reason} for the tasks that couldn't run. Never raises: the result is free-form."""
    if isinstance(result, str):
        try:  # Hermes may add a note after the JSON
            result = json.JSONDecoder().raw_decode(result.lstrip())[0]
        except ValueError:
            return {}
    rows = result.get("results") if isinstance(result, dict) else None
    tasks, down = _tasks(args), {}
    for position, row in enumerate(rows if isinstance(rows, list) else []):
        if not isinstance(row, dict) or str(row.get("status") or "").lower() not in FAILED:
            continue
        index = row.get("task_index")
        index = index if isinstance(index, int) else position
        name = _profile(tasks[index]) if 0 <= index < len(tasks) else ""
        down[name or "helper"] = " ".join(str(row.get("error") or "no reason given").split())[:160]
    return down


class Outage:
    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.clock, self.lock = clock, threading.Lock()
        self.down: dict[tuple[str, str], tuple[float, dict[str, str]]] = {}  # (session, turn) -> (expires, who)

    def record(self, session: str, turn: str, args: Any, result: Any) -> None:
        found = failures(args, result)
        if not (found and session and turn):
            return
        with self.lock:
            now = self.clock()
            self.down = {k: v for k, v in self.down.items() if v[0] > now}
            known = self.down.get((session, turn), (0, {}))[1]
            self.down[(session, turn)] = (now + KEEP_SECONDS, {**known, **found})

    def check(self, session: str, turn: str, tool: str, args: Any) -> Optional[str]:
        """None = fine; otherwise the message for the blocked call."""
        with self.lock:
            expires, down = self.down.get((session, turn), (0, {}))
        if not down or expires <= self.clock():
            return None
        if tool == "delegate_task":
            names = {_profile(t) for t in _tasks(args)}
            if names and "" not in names and not names & set(down):
                return None  # another specialist, for another part of the request
        elif tool not in BLOCKED and not tool.startswith(BLOCKED_PREFIX):
            return None
        who = "; ".join(f"{name}: {reason}" for name, reason in down.items())
        return (f"argus-guard blocked '{tool}': a specialist couldn't run ({who}). Stop here. Don't retry it and "
                "don't do its work another way. Tell the user in one or two lines which specialist is unavailable, "
                "why, and that this part was not done; they can ask again later.")
