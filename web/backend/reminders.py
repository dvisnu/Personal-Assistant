"""The clock: reminds you of your to-dos, by a Windows notification and by email.

It runs in the web server, also with no page open, and looks every 20 seconds. No AI is involved.
  - A reminder is claimed in the notebook before it goes out, so it never comes twice.
  - Emails are handed to Resend up to 7 days early and wait there: they arrive with the PC off. When a to-do changes,
    its waiting email is cancelled and a new one handed over.
  - No Resend key, or Resend fails: your own Gmail sends it, from you to you, if it is connected.
  - The PC was off: what you missed comes once, as soon as it is back.
"""
from __future__ import annotations

import hashlib
import logging
import threading
import time
import uuid
from datetime import datetime
from typing import Callable, Optional

from .resend import STILL_WAITING, Resend, ResendError
from .toast import ToastError

logger = logging.getLogger("argus.reminders")
EVERY, DAYS, WAITING = 20, 7, 40  # seconds; how far ahead; how many emails wait at Resend at most
TOGETHER = 4  # so many at once become one message
PAUSE = 300  # after a problem at Resend, before it is asked again
TRIES = 3


def _when(day: str, time_: str, today: str) -> str:
    name = "today" if day == today else f"{datetime.fromisoformat(day):%a} {int(day[8:])} {datetime.fromisoformat(day):%b}"
    return f"{name}, {time_}" if time_ else name


def _first(text: str) -> str:
    return text[:1].upper() + text[1:]


def letter(title: str, day: str, time_: str, sent: str) -> tuple[str, str]:
    """Subject and text. Your note stays out of it: the text is kept at Resend for 30 days."""
    when = _when(day, time_, sent)
    return f"Reminder: {title}, {when}", f"{title}\n{_first(when)}\n\nTo tick it off or move it, open the Planner on your PC."


class Reminders:
    def __init__(self, book, notify: Callable, key: Callable[[], Optional[str]], gmail: Callable[[str, str, str], None] = None,
                 page: str = "http://127.0.0.1:8765", make: Callable = Resend, tick: Callable[[], float] = time.monotonic):
        """notify(title, lines, url, snooze). gmail(to, subject, text) sends from the user's own Gmail, or raises."""
        self.book, self.notify, self.key, self.gmail, self.page, self.make, self.tick = book, notify, key, gmail, page, make, tick
        self.problem: dict[str, Optional[str]] = {"pc": None, "email": None}
        self.not_before, self.tries = 0.0, {}
        self.lock, self.stop, self.thread = threading.Lock(), threading.Event(), None

    # ---------------------------------------------------------------- settings

    def ways(self) -> dict:
        return {"pc": True, "email": True, **(self.book.note("ways") or {})}

    def address(self) -> str:
        return self.book.note("mail_to") or ""

    def status(self) -> dict:
        return {**self.ways(), "resend": bool(self.key()), "to": self.address(), "problems": {k: v for k, v in self.problem.items() if v}, "waiting": len(self.book.mails()), "ahead": self.ahead()}

    def ahead(self) -> bool:
        """May emails wait at Resend? Only if the first check showed that they can be cancelled again."""
        return self.book.note("mail_ahead", True)

    def set_ways(self, **ways) -> None:
        self.book.keep("ways", {**self.ways(), **{k: bool(v) for k, v in ways.items() if k in ("pc", "email")}})
        self.wake()

    def wake(self) -> None:
        """Something changed: don't wait for a pause that belongs to the old state."""
        self.not_before = 0.0

    # ---------------------------------------------------------------- the clock

    def start(self) -> None:
        self.thread = threading.Thread(target=self._loop, name="reminders", daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.stop.set()

    def _loop(self) -> None:
        while not self.stop.wait(EVERY):
            self.look()

    def look(self) -> None:
        """One round. Never raises: the clock must go on."""
        with self.lock:
            for part in (self.ring, self.hand_over):
                try:
                    part()
                except Exception:
                    logger.exception("reminders: %s failed", part.__name__)

    def ring(self) -> None:
        due = [t for t in self.book.due() if self.book.claim(t["id"], t["at"])]
        if not due:
            return
        ways, waiting = self.ways(), {(m["todo_id"], m["at"]) for m in self.book.mails() if m["remote"]}
        groups = [due] if len(due) >= TOGETHER else [[t] for t in due]
        for group in groups:
            ok = not (ways["pc"] or ways["email"])
            if ways["pc"]:
                ok = self._notify(group) or ok
            if ways["email"]:
                rest = [t for t in group if (t["id"], t["at"]) not in waiting]  # the others were sent by Resend, on time
                ok = not rest or self._mail_now(rest) or ok
            if not ok:
                self._again(group)

    def _again(self, group: list[dict]) -> None:
        for t in group:
            which = (t["id"], t["at"])
            self.tries[which] = self.tries.get(which, 0) + 1
            if self.tries[which] < TRIES:
                self.book.release(*which)

    def _notify(self, group: list[dict]) -> bool:
        today = self.book.today.isoformat()
        if len(group) == 1:
            t = group[0]
            title, lines, url = t["title"], [_first(_when(t["day"], t["time"], today))], f"{self.page}/planner?todo={t['id']}"
        else:
            title, lines, url = f"{len(group)} reminders", [", ".join(t["title"] for t in group)[:200]], f"{self.page}/planner"
        try:
            self.notify(title, lines, url, True)
        except ToastError as exc:
            self.problem["pc"] = str(exc)
            return False
        self.problem["pc"] = None
        return True

    # ---------------------------------------------------------------- email

    def _mail_now(self, group: list[dict]) -> bool:
        today = self.book.today.isoformat()
        if len(group) == 1:
            t = group[0]
            subject, text = letter(t["title"], t["day"], t["time"], today)
        else:
            subject = f"{len(group)} reminders"
            text = "\n".join(f"- {t['title']}: {_when(t['day'], t['time'], today)}" for t in group) + "\n\nTo tick them off or move them, open the Planner on your PC."
        once = hashlib.sha256(",".join(f"{t['id']}@{t['at']}" for t in group).encode()).hexdigest()[:40]
        return self.mail(subject, text, once)

    def mail(self, subject: str, text: str, once: str = "") -> bool:
        """Now. Resend first, then the own Gmail."""
        key, to, why = self.key(), self.address(), "No way to send emails yet: add a Resend key, or connect Gmail"
        if key and to:
            try:
                self.make(key).send(to, subject, text, once=once)
                self.problem["email"] = None
                return True
            except ResendError as exc:
                why = str(exc)
        if self.gmail:
            try:
                self.gmail(to, subject, text)
                self.problem["email"] = f"{why}. Your Gmail sent it instead." if key else None
                return True
            except Exception as exc:
                why = why if key else f"Gmail couldn't send it: {exc}"
        self.problem["email"] = why
        return False

    def hand_over(self) -> None:
        """Makes the emails that wait at Resend match the to-dos."""
        key, to, waiting = self.key(), self.address(), {m["key"]: m for m in self.book.mails()}
        now = self.book.now().isoformat(timespec="minutes")
        for k, m in list(waiting.items()):  # sent by now
            if m["at"] < now and self.book.now().timestamp() - datetime.fromisoformat(m["at"]).timestamp() > 3600:
                self.book.drop_mail(k)
                del waiting[k]
        if not key or self.tick() < self.not_before:
            return
        wanted = {}
        if self.ways()["email"] and to and self.ahead():
            for b in self.book.ahead(DAYS, WAITING):
                subject, text = letter(b["title"], b["day"], b["time"], b["at"][:10])
                wanted[hashlib.sha256(f"{b['todo_id']}|{b['at']}|{to}|{subject}".encode()).hexdigest()[:40]] = (b, subject, text)
        resend, stuck = self.make(key), False
        try:
            for k, m in waiting.items():
                if k not in wanted and m["at"] > now:
                    stuck = not self._cancel(resend, k, m) or stuck
            for k, (b, subject, text) in wanted.items():
                if not waiting.get(k, {}).get("remote"):
                    once = waiting[k]["once"] if k in waiting else uuid.uuid4().hex  # a new one each time: Resend remembers cancelled ones too
                    self.book.keep_mail(k, b["todo_id"], b["at"], "", once)
                    self.book.keep_mail(k, b["todo_id"], b["at"], resend.send(to, subject, text, datetime.fromisoformat(b["at"]), once=once), once)
            if wanted or waiting:
                self.problem["email"] = "Resend hasn't cancelled an old reminder yet. Argus keeps trying." if stuck else None
            if stuck:
                self.not_before = self.tick() + 60
        except ResendError as exc:  # the reminder isn't lost: at its time it goes out from here
            self.problem["email"] = str(exc)
            self.not_before = self.tick() + (PAUSE * 12 if exc.final else PAUSE)

    def _cancel(self, resend, k: str, m: dict) -> bool:
        """False: it still waits at Resend. Then it stays in the notebook, so that it is tried again and never forgotten."""
        if m["remote"] and resend.cancel(m["remote"]) in STILL_WAITING:
            return False
        self.book.drop_mail(k)
        return True

    def forget(self) -> None:
        """Before the key goes away: nothing may stay behind at Resend."""
        with self.lock:
            key = self.key()
            for m in self.book.mails():
                if key and m["at"] > self.book.now().isoformat(timespec="minutes"):
                    if not self._cancel(self.make(key), m["key"], m):
                        raise ResendError("Resend hasn't cancelled a waiting reminder yet. Try again in a minute")
                else:
                    self.book.drop_mail(m["key"])

    def tell(self, title: str, line: str, path: str, text: str = "") -> None:
        """Something about a scheduled job. With a text it also comes by email. Both ways off: the page still shows it."""
        ways = self.ways()
        with self.lock:
            if ways["pc"]:
                try:
                    self.notify(title, [line], f"{self.page}{path}", False)
                    self.problem["pc"] = None
                except ToastError as exc:
                    self.problem["pc"] = str(exc)
            if text and ways["email"]:
                self.mail(title, text, uuid.uuid4().hex)

    # ---------------------------------------------------------------- the page

    def test(self) -> dict:
        """One of each, now. What went wrong is in `problems`."""
        ways, sent = self.ways(), []
        with self.lock:
            if ways["pc"]:
                try:
                    self.notify("This is how a reminder looks", ["A test from the Planner"], f"{self.page}/planner", True)
                    self.problem["pc"] = None
                    sent.append("pc")
                except ToastError as exc:
                    self.problem["pc"] = str(exc)
            if ways["email"] and self.mail("Test: a reminder from Argus", "This is how a reminder arrives. Nothing to do."):
                sent.append("email")
        return {"sent": sent, **self.status()}
