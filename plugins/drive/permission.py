"""Permission for Google Drive, Calendar and Gmail, enforced in code: ONE yes per request covers every change in it.

(User decision 2026-12-23. Before that every change asked. Reading never asks.)

Two checks, because Hermes ignores a hook that crashes ("hook failures never block"):
  1. before_change (the pre_tool_call hook) asks the user, or finds that this request already has a
     yes. Either way it leaves a one-time TICKET for this exact call (session, tool, arguments).
  2. check_in (inside the tool) must find that ticket, or the tool refuses. No hook, no ticket,
     no change.

A yes belongs to one session AND one turn: the user's next message asks again. It ends after an hour
or MAX_CHANGES files, so one yes can't empty a whole Drive.
A yes never covers people the card didn't name (`people`: addresses Google would email). An email can't
be taken back, and text in a document or an invitation could try to add an address after the yes. So
that change asks once more.
An email the agent writes itself (`exact`) always has its own question: a yes is for that text and those
people only. It neither uses an earlier yes nor gives one for later changes.
A no is final for the request: once asked, further changes are blocked until a yes is known (live
test: the model asked up to three times after a no).

rule_key is random on purpose: Hermes's own "session" and "always" answers are stored per rule_key,
so they can never turn into a standing permission for Drive.

A scheduled job (plugins/job-guard) got its yes when the user made it: its calls never ask. They go ahead inside that
yes, or are blocked.
"""
from __future__ import annotations

import importlib.util
import json
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Callable, Optional

TICKET_SECONDS = 1800  # the user may take a while to answer
GRANT_SECONDS, MAX_CHANGES = 3600, 200
COVERS = " Approving covers every change this request needs: you won't be asked again for it."
NO_YES = ("Nothing was changed: the user was already asked about a change in this request and hasn't said yes. "
          "Only if another change of yours has just succeeded, repeat this call. Otherwise the answer was no: "
          "stop, and don't ask again.")


class NoPermission(RuntimeError):
    """The tool was reached without the permission step."""


def job_guard():
    """plugins/job-guard/guard.py for this Hermes, or None outside of Hermes (tests, the web server)."""
    try:
        from hermes_constants import get_routing_process_hermes_home
    except ImportError:
        return None
    name = "argus_job_guard"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parent.parent / "job-guard" / "guard.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            del sys.modules[name]
            raise
    return sys.modules[name].Guard(Path(get_routing_process_hermes_home()))


def _call_key(session: str, tool: str, args: Optional[dict]) -> tuple:
    return session or "", tool, json.dumps(args or {}, sort_keys=True, default=str)


class Permission:
    def __init__(self, clock: Callable[[], float] = time.monotonic, app: str = "Google Drive"):
        self.app = app
        self.clock, self.lock = clock, threading.Lock()
        self.tickets: dict[tuple, tuple] = {}           # call -> (turn, expires, plan, the yes it leaves behind)
        self.asked: dict[tuple[str, str], float] = {}   # (session, turn) -> expires
        self.grants: dict[tuple[str, str], tuple] = {}  # (session, turn) -> (expires, changes left)

    def _clean(self) -> None:
        now = self.clock()
        self.tickets = {k: v for k, v in self.tickets.items() if v[1] > now}
        self.asked = {k: v for k, v in self.asked.items() if v > now}
        self.grants = {k: v for k, v in self.grants.items() if v[0] > now}

    def before_change(self, tool: str, args: Optional[dict], session: str, turn: str, message: str,
                      plan=None, count: int = 1, people=(), covers: str = COVERS, exact: bool = False) -> Optional[dict]:
        """What Hermes should do: ask, block, or (None) go ahead under the yes already given. The
        ticket keeps the plan the prompt was written from, so what runs is what the user saw."""
        guard = job_guard()
        job = guard.covers(session, tool, args, people, count) if guard else None
        if job is not None:  # a scheduled job: nobody is there to ask
            if job:
                return {"action": "block", "message": job}
            with self.lock:
                self._clean()
                self.tickets[_call_key(session, tool, args)] = (turn or "", self.clock() + TICKET_SECONDS, plan, None)
            return None
        request, known = (session, turn), bool(session and turn)
        with self.lock:
            self._clean()
            nobody = (0, 0, frozenset())
            expires, left, named = self.grants.get(request, nobody) if known else nobody
            people = frozenset(p.lower() for p in people)
            granted = not exact and left >= count and people <= named
            earlier = None
            if granted:
                self.grants[request] = (expires, left - count, named)
            elif known:
                if request in self.asked:
                    return {"action": "block", "message": NO_YES}
                self.asked[request] = self.clock() + TICKET_SECONDS
                earlier = self.grants.pop(request, None)  # a new question: a no to it ends the request
            after = earlier if exact else (self.clock() + GRANT_SECONDS, MAX_CHANGES - count, people | named)
            self.tickets[_call_key(session, tool, args)] = (turn or "", self.clock() + TICKET_SECONDS, plan, after)
        if granted:
            return None
        return {"action": "approve", "rule_key": f"{tool}:{uuid.uuid4().hex}", "message": message + (covers if known else "")}

    def check_in(self, tool: str, args: Optional[dict], session: str):
        """Raises NoPermission, or returns the approved plan. Hermes runs the tool only after a yes."""
        with self.lock:
            self._clean()
            ticket = self.tickets.pop(_call_key(session, tool, args), None)
            if ticket is None:
                raise NoPermission(f"{self.app} was not changed: the user's permission step didn't run. "
                                   "Don't try again; report this.")
            turn, _, plan, after = ticket
            if self.asked.pop((session, turn), None) and after:  # this was the open question, and it got a yes
                self.grants[(session, turn)] = after
            return plan
