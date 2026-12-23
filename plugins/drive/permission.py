"""Permission for Google Drive, enforced in code: EVERY change asks, reading never does.

(User decision 2026-12-23. Until then reading asked too, once per request.)

Two checks, because Hermes ignores a hook that crashes ("hook failures never block"):
  1. before_change (the pre_tool_call hook) asks the user, and leaves a one-time TICKET for this
     exact call (same session, tool and arguments).
  2. check_in (inside the tool) must find that ticket, or the tool refuses. No hook, no ticket,
     no change.

ONE open question per request: once asked, further changes in the same turn are blocked until a yes
is known. So a no is final (live test: the model asked up to three times after a no), and changes
made side by side don't each show a card.

rule_key is random on purpose: Hermes's own "session" and "always" answers are stored per rule_key,
so they can never turn into a standing permission for Drive.
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from typing import Callable, Optional

TICKET_SECONDS = 1800  # the user may take a while to answer
NO_YES = ("Nothing was changed: the user was already asked about a change in this request and hasn't said yes. "
          "Only if another change of yours has just succeeded, repeat this call. Otherwise the answer was no: "
          "stop, and don't ask again.")


class NoPermission(RuntimeError):
    """The tool was reached without the permission step."""


def _call_key(session: str, tool: str, args: Optional[dict]) -> tuple:
    return session or "", tool, json.dumps(args or {}, sort_keys=True, default=str)


class Permission:
    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.clock, self.lock = clock, threading.Lock()
        self.tickets: dict[tuple, tuple] = {}          # call -> (turn, expires, plan)
        self.asked: dict[tuple[str, str], float] = {}  # (session, turn) -> expires

    def _clean(self) -> None:
        now = self.clock()
        self.tickets = {k: v for k, v in self.tickets.items() if v[1] > now}
        self.asked = {k: v for k, v in self.asked.items() if v > now}

    def before_change(self, tool: str, args: Optional[dict], session: str, turn: str, message: str,
                      plan=None) -> dict:
        """What Hermes should do: ask, or block. An earlier yes never covers this change. The ticket
        keeps the plan the prompt was written from, so what runs is what the user saw."""
        request = (session, turn)
        with self.lock:
            self._clean()
            if session and turn:
                if request in self.asked:
                    return {"action": "block", "message": NO_YES}
                self.asked[request] = self.clock() + TICKET_SECONDS
            self.tickets[_call_key(session, tool, args)] = (turn or "", self.clock() + TICKET_SECONDS, plan)
        return {"action": "approve", "rule_key": f"{tool}:{uuid.uuid4().hex}", "message": message}

    def check_in(self, tool: str, args: Optional[dict], session: str):
        """Raises NoPermission, or returns the approved plan. Hermes runs the tool only after a yes."""
        with self.lock:
            self._clean()
            ticket = self.tickets.pop(_call_key(session, tool, args), None)
            if ticket is None:
                raise NoPermission("Google Drive was not changed: the user's permission step didn't run. "
                                   "Don't try again; report this.")
            self.asked.pop((session, ticket[0]), None)  # answered: the next change may ask
            return ticket[2]
