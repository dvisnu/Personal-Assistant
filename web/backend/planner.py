"""The Planner page: your to-dos. Same code as the plugin (plugins/planner), so page and chat follow the same rules.

On the page you pressed the button yourself: everything happens at once, and the page offers Undo.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from . import autostart, toast
from .config import HERMES_HOME, HOST, PORT, STORAGE, gws, planner_book, read_env
from .finance import camel
from .models import write_env_key
from .jobs import Jobs
from .reminders import Reminders
from .resend import KEY, Resend, ResendError


logger = logging.getLogger("argus.planner")
EMAIL = re.compile(r"[^@\s<>,;\"]+@[^@\s<>,;\"]+\.[^@\s<>,;\"]+")


def own_gmail(to: str, subject: str, text: str) -> None:
    """From the user's Gmail to the user: only ever to the address that sends it."""
    door = gws.Gws(allowed=frozenset({("auth", "status"), ("gmail", "search_threads"), ("gmail", "send_message")}), app="Gmail")
    mine = ""
    for thread in door.call("gmail", "search_threads", query="in:sent", pageSize=3).get("threads") or []:
        for m in thread.get("messages") or []:
            found = EMAIL.search(str(m.get("sender") or ""))
            if "SENT" in (m.get("labelIds") or []) and found:  # the thread also holds what others answered
                mine = found[0]
    if not mine:
        raise RuntimeError("your own address isn't known yet")
    door.call("gmail", "send_message", confirmed=True, subject=subject, body=text, to=[mine])


class Planner:
    def __init__(self, root: Path = STORAGE, home: Path = HERMES_HOME, notify: Callable = toast.show, make: Callable = Resend, starter=autostart, gmail: Callable = None, hermes=None, ready: Callable = lambda: True, send: Callable = None, **kw):
        self.book, self.env, self.make, self.starter = planner_book.Planner(root, **kw), home / ".env", make, starter
        self.reminders = Reminders(self.book, notify, self._key, gmail or own_gmail, f"http://{HOST}:{PORT}", make)
        self.jobs = Jobs(self.reminders, home, hermes, ready=ready, **({"send": send} if send else {}), **kw)

    def _key(self):
        return read_env(self.env).get(KEY) or None

    def state(self) -> dict:
        return camel({**self.book.state(), **self.jobs.state(), "version": self.version(), "reach": self.reach()})

    def version(self) -> str:
        return f"{self.book.version()}.{self.jobs.book.version()}"

    def reach(self) -> dict:
        """How reminders get to you."""
        return {**self.reminders.status(), "autostart": self.starter.on()}

    def _ways(self, a: dict) -> dict:
        self.reminders.set_ways(**{k: a[k] for k in ("pc", "email") if k in a})
        if "autostart" in a:
            self.starter.switch(bool(a["autostart"]))
        return self.reach()

    def _connect(self, key: str, to: str) -> dict:
        """Keeps the key only after Resend delivered a first email with it: that proves the key AND the address."""
        key, to = key.strip() or self._key() or "", to.strip()
        if not key or not key.isascii() or any(c.isspace() for c in key):
            raise ValueError("paste the whole key from Resend: it starts with re_")
        if not EMAIL.fullmatch(to):
            raise ValueError("write the email address of your Resend account")
        resend = self.make(key)
        try:
            state = resend.cancel(resend.send(to, "Argus test, please ignore", "Argus used this email to check whether it can cancel a reminder.", datetime.now() + timedelta(days=2)), tries=7)
        except ResendError as exc:
            logger.warning("Resend, first check (%s): %s", exc.status, EMAIL.sub("(address)", str(exc)))
            if "testing emails" in str(exc).lower():  # Resend names the right address itself
                own = EMAIL.search(str(exc))
                raise ValueError(f"this key belongs to another address{': ' + own[0].strip('()`.') if own else ''}. Without a web domain, Resend only sends to the address you signed up with: enter that one") from None
            if "restricted" in str(exc).lower():
                raise ValueError("this key may only send. Make one with Full access: Argus also has to cancel a reminder when you change a to-do") from None
            raise
        resend.send(to, "Argus can reach you now", "Your reminders will arrive from this address. If this email is in your spam folder, mark it as not spam: then the next ones land in your inbox.")
        if state != "canceled":
            logger.warning("Resend, first check: the test email couldn't be cancelled, its state is %r. Emails go out at their time instead of waiting at Resend.", state)
        write_env_key(self.env, KEY, key)
        self.book.keep("mail_to", to)
        self.book.keep("mail_ahead", state == "canceled")
        self.reminders.wake()
        return self.reach()

    def _disconnect(self) -> dict:
        self.reminders.forget()
        write_env_key(self.env, KEY, None)
        return self.reach()

    def do(self, action: str, a: dict) -> dict:
        b = self.book
        fields = {k: a[k] for k in ("title", "note", "date", "time", "remind", "rep", "list") if k in a}
        actions = {
            "read": lambda: b.read(a.get("text") or ""),
            "version": lambda: {"version": self.version()},
            "add": lambda: b.add([{**fields, **({"text": a["text"]} if a.get("text") else {})}]),
            "change": lambda: b.change(a.get("id"), fields),
            "done": lambda: b.done(a.get("ids") or [], a.get("yes") is not False),
            "delete": lambda: b.delete(a.get("ids") or []),
            "clear-done": b.clear_done,
            "undo": lambda: b.undo(a.get("change")),
            "since": lambda: b.since(str(a.get("at") or "")),
            "ways": lambda: self._ways(a),
            "test": lambda: {"sent": self.reminders.test()["sent"], **self.reach()},
            "mail-connect": lambda: self._connect(str(a.get("key") or ""), str(a.get("to") or "")),
            "mail-disconnect": self._disconnect,
        }
        if action.startswith("job-"):
            return camel(self.jobs.do(action[4:], a))
        if action not in actions:
            raise ValueError(f"unknown action: {action}")
        try:
            return camel(actions[action]())
        except ResendError as exc:
            raise ValueError(str(exc)) from None
