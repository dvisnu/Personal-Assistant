"""Emails from Argus itself, through Resend (resend.com, free: 3,000 a month, 100 a day).

Without an own web domain, Resend only delivers to the address of your own account. So this can remind you, and
can't reach anybody else, whatever goes wrong here.
"""
from __future__ import annotations

import time
from datetime import datetime
from typing import Callable, Optional

import httpx

URL = "https://api.resend.com"
SENDER = "Argus <onboarding@resend.dev>"
KEY = "RESEND_API_KEY"
STILL_WAITING = ("", "scheduled", "queued")  # an email in one of these states can still go out


class ResendError(RuntimeError):
    """status: 0 = no connection. final: trying again won't help."""

    def __init__(self, message: str, status: int = 0):
        super().__init__(message)
        self.status, self.final = status, 400 <= status < 500 and status not in (408, 409, 429)


class Resend:
    def __init__(self, key: str, client: Optional[httpx.Client] = None, sleep: Callable[[float], None] = time.sleep):
        self.sleep = sleep
        self.client, self.headers = client or httpx.Client(timeout=20), {"Authorization": f"Bearer {key}", "User-Agent": "argus"}

    def _call(self, path: str, body: Optional[dict] = None, headers: Optional[dict] = None, method: str = "POST") -> dict:
        try:
            r = self.client.request(method, URL + path, json=body, headers={**self.headers, **(headers or {})})
        except httpx.HTTPError as exc:
            raise ResendError(f"Resend can't be reached ({type(exc).__name__})") from None
        try:
            answer = r.json()
        except ValueError:
            answer = {}
        if r.status_code >= 400:
            said = str(answer.get("message") or answer.get("error") or f"error {r.status_code}")[:300]
            wrong_key = r.status_code in (400, 401, 403) and "api key is invalid" in said.lower()
            raise ResendError("Resend doesn't accept this key" if wrong_key else f"Resend's limit is reached: {said}" if r.status_code == 429 else f"Resend said: {said}", r.status_code)
        return answer if isinstance(answer, dict) else {}

    def send(self, to: str, subject: str, text: str, at: Optional[datetime] = None, once: str = "") -> str:
        """Returns Resend's number for the email. at: send it then. once: the same word never sends twice (for 24 hours)."""
        body = {"from": SENDER, "to": [to], "subject": subject, "text": text}
        if at:
            body["scheduled_at"] = at.astimezone().isoformat(timespec="seconds")
        number = self._call("/emails", body, {"Idempotency-Key": once} if once else None).get("id")
        if not number:
            raise ResendError("Resend gave no number for the email")
        return str(number)

    def cancel(self, number: str, tries: int = 3) -> str:
        """Returns what became of the email: "canceled", or "sent"/"delivered"/... if it was too late, or one of STILL_WAITING if
        Resend didn't cancel it. Right after an email is handed over, Resend can still answer "Email is not scheduled" (seen on
        25 December 2026), so that answer alone never counts as "gone": its state is looked up, and cancelling is tried again."""
        state = ""
        for n in range(tries):
            if n:
                self.sleep(min(n, 4))
            try:
                self._call(f"/emails/{number}/cancel")
                return "canceled"
            except ResendError as exc:
                if exc.status not in (404, 422) and "not scheduled" not in str(exc).lower():
                    raise
            try:
                state = str(self._call(f"/emails/{number}", method="GET").get("last_event") or "")
            except ResendError as exc:
                if exc.status != 404:
                    raise
                state = "missing"
            if state not in (*STILL_WAITING, "missing"):
                return state
        return state
