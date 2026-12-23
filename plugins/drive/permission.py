"""Permission for Google Drive, enforced in code: once per request for reading, EVERY time for a change.

Two checks, because Hermes ignores a hook that crashes ("hook failures never block"):
  1. before_call (the pre_tool_call hook) asks the user, and leaves a one-time TICKET for this
     exact call (same session, tool and arguments).
  2. check_in (inside the tool) must find that ticket, or the tool refuses. No hook, no ticket,
     no Drive.
Hermes runs the tool only after a yes, so check_in is also where we learn the user agreed. It then
opens a GRANT for the rest of this request: same session, same turn. A new message, another
specialist run or 10 minutes later: ask again.

ONE question per request: once asked, further calls in the same turn are blocked until a yes is
known. So a no is final (live test: the model asked up to three times after a no), and calls made
side by side don't each show a card.

rule_key is random on purpose: Hermes's own "session" and "always" answers are stored per rule_key,
so they can never turn into a standing permission for Drive.
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from typing import Callable, Optional

GRANT_SECONDS = 600
TICKET_SECONDS = 1800  # the user may take a while to answer
NO_YES = ("Google Drive stays closed: the user was already asked for this request and hasn't said yes. "
          "Only if another Drive call of yours has just returned results, repeat this call. Otherwise the "
          "answer was no: stop, and don't ask again.")


class NoPermission(RuntimeError):
    """The tool was reached without the permission step."""


def _call_key(session: str, tool: str, args: Optional[dict]) -> tuple:
    return session or "", tool, json.dumps(args or {}, sort_keys=True, default=str)


class Permission:
    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.clock, self.lock = clock, threading.Lock()
        self.tickets: dict[tuple, tuple] = {}                 # call -> (turn, expires, plan)
        self.grants: dict[tuple[str, str], float] = {}     # (session, turn) -> expires
        self.asked: dict[tuple[str, str], float] = {}      # (session, turn) -> expires

    def _clean(self) -> None:
        now = self.clock()
        self.tickets = {k: v for k, v in self.tickets.items() if v[1] > now}
        self.grants = {k: v for k, v in self.grants.items() if v > now}
        self.asked = {k: v for k, v in self.asked.items() if v > now}

    def before_call(self, tool: str, args: Optional[dict], session: str, turn: str, first_step: str) -> Optional[dict]:
        """None = already allowed for this request; otherwise what Hermes should do: ask, or block."""
        request = (session, turn)
        with self.lock:
            self._clean()
            granted = request in self.grants
            if session and turn and not granted:
                if request in self.asked:
                    return {"action": "block", "message": NO_YES}
                self.asked[request] = self.clock() + TICKET_SECONDS
            self.tickets[_call_key(session, tool, args)] = (turn or "", self.clock() + TICKET_SECONDS, None)
            if granted:
                return None
        return self._question(tool, f"look in your Google Drive for this request (search and read only). First step: {first_step}")

    def before_change(self, tool: str, args: Optional[dict], session: str, turn: str, message: str,
                      plan=None) -> dict:
        """Always asks: neither a reading grant nor an earlier change covers this one. The ticket keeps
        the plan the prompt was written from, so what runs is what the user saw."""
        request = (session, turn)
        with self.lock:
            self._clean()
            if session and turn:
                if request in self.asked:
                    return {"action": "block", "message": NO_YES}
                self.asked[request] = self.clock() + TICKET_SECONDS
            self.tickets[_call_key(session, tool, args)] = (turn or "", self.clock() + TICKET_SECONDS, plan)
        return self._question(tool, message)

    @staticmethod
    def _question(tool: str, message: str) -> dict:
        return {"action": "approve", "rule_key": f"{tool}:{uuid.uuid4().hex}", "message": message}

    def check_in(self, tool: str, args: Optional[dict], session: str, *, change: bool = False):
        """Raises NoPermission, or returns the approved plan (None for reading)."""
        with self.lock:
            self._clean()
            ticket = self.tickets.pop(_call_key(session, tool, args), None)
            if ticket is None:
                raise NoPermission("Google Drive was not opened: the user's permission step didn't run. "
                                   "Don't try again; report this.")
            turn = ticket[0]
            if not (session and turn):
                return ticket[2]
            if change:  # a yes to one change is a yes to that change only
                self.asked.pop((session, turn), None)
            elif (session, turn) not in self.grants:
                self.grants[(session, turn)] = self.clock() + GRANT_SECONDS
                self.asked.pop((session, turn), None)  # when the grant runs out, asking again is fine
            return ticket[2]
