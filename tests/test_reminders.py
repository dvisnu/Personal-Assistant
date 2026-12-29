"""Reminders (web/backend/reminders.py): when they ring, by which way, and what waits at Resend. No network, no real
notification. Run: .venv\\Scripts\\python -m unittest tests.test_reminders"""
from __future__ import annotations

import random
import sys
import tempfile
import threading
import unittest
import xml.dom.minidom
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "web"))

import httpx  # noqa: E402

from backend import reminders as R, resend, toast  # noqa: E402
from backend.planner import Planner  # noqa: E402

ME = "me@example.com"


class FakeResend:
    """Resend as its documentation describes it, on the test's clock."""

    def __init__(self, now):
        self.now, self.mails, self.fail, self.calls, self.keys = now, {}, None, 0, {}
        self.stuck = False  # Resend says "Email is not scheduled" and keeps it

    def __call__(self, key):
        self.key = key
        return self

    def _check(self):
        self.calls += 1
        if self.fail:
            raise self.fail

    def send(self, to, subject, text, at=None, once=""):
        self._check()
        if once and once in self.keys:
            return self.keys[once]
        if at and at > self.now() + timedelta(days=30):
            raise resend.ResendError("too far", 422)
        number = f"m{len(self.mails) + 1}"
        self.mails[number] = {"to": to, "subject": subject, "text": text, "at": at or self.now(), "cancelled": False}
        if once:
            self.keys[once] = number
        return number

    def cancel(self, number, tries=3):
        self._check()
        m = self.mails[number]
        if m["at"] <= self.now():
            return "delivered"
        if self.stuck:
            return "scheduled"
        m["cancelled"] = True
        return "canceled"

    def arrived(self):
        return [m for m in self.mails.values() if not m["cancelled"] and m["at"] <= self.now()]

    def waiting(self):
        return sorted((f"{m['at']:%m-%d %H:%M}", m["subject"]) for m in self.mails.values() if not m["cancelled"] and m["at"] > self.now())


class Starter:
    state = False

    def on(self):
        return self.state

    def switch(self, yes):
        self.state = yes


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.clock, self.shown, self.gmails, self.no_toast, self.no_gmail = datetime(2026, 12, 25, 14, 0), [], [], None, None
        self.resend = FakeResend(lambda: self.clock)
        self.p = self.make()
        self.p.do("mail-connect", {"key": "re_test", "to": ME})
        self.resend.mails.clear(), self.resend.keys.clear()

    def tearDown(self):
        self._tmp.cleanup()

    def make(self):
        def notify(title, lines, url, snooze):
            if self.no_toast:
                raise toast.ToastError(self.no_toast)
            self.shown.append((title, *lines))

        def gmail(to, subject, text):
            if self.no_gmail:
                raise RuntimeError(self.no_gmail)
            self.gmails.append(subject)
        root = Path(self._tmp.name)
        p = Planner(root / "storage", home=root, notify=notify, make=self.resend, starter=Starter(), gmail=gmail, now=lambda: self.clock)
        p.reminders.tick = lambda: self.clock.timestamp()
        return p

    def add(self, text, **more):
        return self.p.do("add", {"text": text, **more})["todos"][0]

    def run_to(self, when, step=timedelta(minutes=5)):
        """The PC is on until then."""
        while self.clock < when:
            self.clock = min(self.clock + step, when)
            self.p.reminders.look()

    def off_until(self, when):
        self.clock = when


class Ringing(Base):
    def test_once_by_both_ways(self):
        self.add("pay fees today at 18:00, an hour before")
        self.run_to(datetime(2026, 12, 25, 16, 55))
        self.assertEqual((self.shown, self.resend.arrived()), ([], []))
        self.run_to(datetime(2026, 12, 26, 0, 0))
        self.assertEqual(self.shown, [("Pay fees", "Today, 18:00")])
        self.assertEqual([m["subject"] for m in self.resend.arrived()], ["Reminder: Pay fees, today, 18:00"])
        self.assertEqual(self.gmails, [])

    def test_a_time_already_over_never_rings(self):
        self.add("x", date="2026-12-25", time="10:00")
        self.add("call bank today")  # its reminder would have been at 09:00
        self.run_to(datetime(2026, 12, 25, 23, 0))
        self.assertEqual((self.shown, self.resend.arrived()), ([], []))

    def test_pc_off_email_on_time_notification_later(self):
        self.add("pay fees tomorrow at 9")
        self.p.reminders.look()
        self.off_until(datetime(2026, 12, 26, 9, 0))
        self.assertEqual(len(self.resend.arrived()), 1)
        self.off_until(datetime(2026, 12, 26, 20, 0))
        self.p.reminders.look(), self.p.reminders.look()
        self.assertEqual(self.shown, [("Pay fees", "Today, 09:00")])
        self.assertEqual(len(self.resend.arrived()), 1)

    def test_long_away_many_become_one(self):
        for n in range(6):
            self.add(f"thing {n} tomorrow at 1{n}:00")
        self.off_until(datetime(2026, 12, 28, 8, 0))  # nothing was handed over: the PC went off at once
        self.p.reminders.look()
        self.assertEqual(self.shown[0][0], "6 reminders")
        self.assertEqual([m["subject"] for m in self.resend.arrived()], ["6 reminders"])

    def test_repeating_rings_every_time_even_if_never_ticked(self):
        self.add("vitamins every day at 8am")
        self.run_to(datetime(2026, 12, 30, 12, 0))
        self.assertEqual(len(self.shown), 5)
        self.assertEqual(len(self.resend.arrived()), 5)
        self.off_until(datetime(2027, 3, 1, 12, 0))  # two months off: one, not sixty
        self.p.reminders.look()
        self.assertEqual(len(self.shown), 6)

    def test_ticking_moving_deleting_and_undo(self):
        a, b, c = self.add("a tomorrow at 10:00"), self.add("b tomorrow at 11:00"), self.add("c tomorrow at 12:00")
        self.p.reminders.look()
        self.assertEqual(len(self.resend.waiting()), 3)
        self.p.do("done", {"ids": [a["id"]]})
        self.p.do("change", {"id": b["id"], "time": "15:30", "title": "bb"})
        gone = self.p.do("delete", {"ids": [c["id"]]})
        self.p.reminders.look()
        self.assertEqual(self.resend.waiting(), [("12-26 15:30", "Reminder: bb, today, 15:30")])
        self.p.do("undo", {"change": gone["change"]})
        self.p.reminders.look()
        self.assertEqual(len(self.resend.waiting()), 2)
        self.run_to(datetime(2026, 12, 27, 0, 0))
        self.assertEqual([s[0] for s in self.shown], ["C", "bb"])

    def test_there_and_back_still_sends(self):
        """Changed and changed back: Resend knows the first one as cancelled, so the same word must not be used again."""
        a = self.add("a tomorrow at 10:00")
        for time in ("11:00", "10:00", "11:00", "10:00"):
            self.p.reminders.look()
            self.p.do("change", {"id": a["id"], "time": time})
        self.p.reminders.look()
        self.assertEqual([w for w, _ in self.resend.waiting()], ["12-26 10:00"])

    def test_windows_says_no(self):
        self.no_toast = "off in Windows"
        self.add("a today at 15:00")
        self.run_to(datetime(2026, 12, 25, 16, 0))
        self.assertEqual(len(self.resend.arrived()), 1)
        self.assertIn("off in Windows", self.p.reach()["problems"]["pc"])

    def test_two_copies_ring_once(self):
        self.add("a today at 15:00")
        self.p.do("ways", {"email": False})
        other = self.make()
        self.clock = datetime(2026, 12, 25, 15, 1)
        threads = [threading.Thread(target=x.reminders.look) for x in (self.p, other)]
        [t.start() for t in threads], [t.join() for t in threads]
        self.assertEqual(len(self.shown), 1)


class Email(Base):
    def test_resend_down_gmail_takes_over(self):
        self.resend.fail = resend.ResendError("Resend can't be reached")
        self.add("a today at 15:00")
        self.run_to(datetime(2026, 12, 25, 16, 0))
        self.assertEqual(self.gmails, ["Reminder: A, today, 15:00"])
        self.assertLess(self.resend.calls, 25)  # it isn't asked every 20 seconds
        self.resend.fail = None
        self.add("b tomorrow at 10:00")
        self.run_to(datetime(2026, 12, 25, 16, 30))
        self.assertEqual(len(self.resend.waiting()), 1)

    def test_nothing_works_tries_three_times(self):
        self.resend.fail, self.no_toast, self.no_gmail = resend.ResendError("down"), "off", "not connected"
        self.add("a today at 15:00")
        self.run_to(datetime(2026, 12, 25, 15, 5))
        self.resend.fail = None
        self.run_to(datetime(2026, 12, 25, 15, 30))
        self.assertEqual(len(self.resend.arrived()), 1)

    def test_no_key_uses_gmail(self):
        self.p.do("mail-disconnect", {})
        self.add("a today at 15:00")
        self.run_to(datetime(2026, 12, 25, 16, 0))
        self.assertEqual((len(self.gmails), self.resend.arrived()), (1, []))

    def test_switched_off(self):
        self.add("a today at 15:00")
        self.p.reminders.look()
        self.p.do("ways", {"email": False})
        self.p.reminders.look()
        self.assertEqual(self.resend.waiting(), [])
        self.run_to(datetime(2026, 12, 25, 16, 0))
        self.assertEqual((len(self.shown), self.gmails, self.resend.arrived()), (1, [], []))

    def test_disconnect_leaves_nothing_behind(self):
        self.add("a tomorrow at 10:00")
        self.p.reminders.look()
        self.p.do("mail-disconnect", {})
        self.assertEqual((self.resend.waiting(), self.p.reach()["resend"]), ([], False))

    def test_only_a_week_ahead_and_never_the_note(self):
        self.add("vitamins every day at 8am", note="SECRET")
        self.add("trip on 20 jan")
        self.p.reminders.look()
        self.assertEqual(len(self.resend.waiting()), 7)
        self.assertNotIn("SECRET", str(self.resend.mails))

    def test_connecting(self):
        env = Path(self._tmp.name) / ".env"
        env.write_text("OTHER=1\nRESEND_API_KEY=re_old\n", encoding="utf-8")
        self.resend.fail = resend.ResendError("Resend doesn't accept this key", 401)
        for body in ({"key": "re_bad", "to": ME}, {"key": "re x", "to": ME}, {"key": "re_ok", "to": "nobody"}):
            self.assertRaises(ValueError, self.p.do, "mail-connect", body)
        self.assertEqual(env.read_text(encoding="utf-8"), "OTHER=1\nRESEND_API_KEY=re_old\n")
        self.resend.fail = resend.ResendError("Resend said: This API key is restricted to only send emails", 401)
        with self.assertRaisesRegex(ValueError, "Full access"):
            self.p.do("mail-connect", {"key": "re_ok", "to": ME})
        self.resend.fail = resend.ResendError("Resend said: You can only send testing emails to your own email address (`right@example.com`). To send", 403)
        with self.assertLogs("argus.planner") as logs, self.assertRaisesRegex(ValueError, r"another address: right@example\.com\. "):
            self.p.do("mail-connect", {"key": "re_ok", "to": ME})
        self.assertNotRegex(str(logs.output), "re_ok|right@")
        self.resend.fail = None
        self.assertTrue(self.p.do("mail-connect", {"key": "re_ok", "to": ME})["resend"])
        self.assertIn("RESEND_API_KEY=re_ok", env.read_text(encoding="utf-8"))
        self.assertNotIn("re_ok", str(self.p.state()))

    def test_a_refused_cancel_is_never_forgotten(self):
        t = self.add("call mom tomorrow at 9")
        self.p.reminders.look()
        self.resend.stuck = True
        self.p.do("change", {"id": t["id"], "time": "11:00"})
        self.p.reminders.look()
        self.assertEqual(len(self.resend.waiting()), 2)  # the new one is there already, the old one isn't gone yet
        self.assertIn("keeps trying", self.p.reach()["problems"]["email"])
        with self.assertRaises(ValueError):  # removing the key now would leave them behind
            self.p.do("mail-disconnect", {})
        self.resend.stuck = False
        self.p.reminders.wake()
        self.p.reminders.look()
        self.assertEqual([w[0] for w in self.resend.waiting()], ["12-26 11:00"])
        self.assertNotIn("email", self.p.reach()["problems"])

    def test_no_cancelling_means_no_waiting(self):
        self.resend.stuck = True
        with self.assertLogs("argus.planner"):
            self.assertFalse(self.p.do("mail-connect", {"key": "re_test", "to": ME})["ahead"])
        self.resend.mails.clear()
        self.add("call mom tomorrow at 9")
        self.p.reminders.look()
        self.assertEqual(self.resend.waiting(), [])
        self.clock = datetime(2026, 12, 26, 9, 0)
        self.p.reminders.look()
        self.assertEqual(len(self.resend.arrived()), 1)

    def test_cancelling_too_early(self):
        """What the user's own Resend said on 25 December 2026: "Email is not scheduled", right after taking it."""
        def cancel(refusals, state, code=422, tries=7):
            slept, left = [], [refusals]

            def answer(request):
                if request.method == "GET":
                    return httpx.Response(200, json={"last_event": state})
                left[0] -= 1
                return httpx.Response(code, json={"message": "Email is not scheduled"}) if left[0] >= 0 else httpx.Response(200, json={"id": "abc"})
            return resend.Resend("re_x", httpx.Client(transport=httpx.MockTransport(answer)), slept.append).cancel("abc", tries), slept
        for code in (400, 422):
            self.assertEqual(cancel(2, "queued", code), ("canceled", [1, 2]))
        self.assertEqual(cancel(99, "scheduled", tries=3), ("scheduled", [1, 2]))
        self.assertEqual(cancel(99, "delivered"), ("delivered", []))

    def test_what_goes_over_the_wire(self):
        seen = []

        def answer(request):
            seen.append(request)
            if b"nobody" in request.content:
                return httpx.Response(403, json={"message": "You can only send testing emails to your own email address"})
            return httpx.Response(200, json={"id": "abc"})
        r = resend.Resend("re_x", httpx.Client(transport=httpx.MockTransport(answer)))
        self.assertEqual(r.send(ME, "S", "T", datetime(2026, 12, 26, 9, 0), once="k"), "abc")
        self.assertRegex(seen[0].content.decode(), r'"scheduled_at":\s?"2026-12-26T09:00:00[+-]\d\d:\d\d"')
        self.assertEqual((seen[0].headers["authorization"], seen[0].headers["idempotency-key"]), ("Bearer re_x", "k"))
        r.cancel("abc")
        self.assertEqual(str(seen[1].url), "https://api.resend.com/emails/abc/cancel")
        with self.assertRaisesRegex(resend.ResendError, "your own email address") as caught:
            r.send("nobody@example.com", "S", "T")
        self.assertTrue(caught.exception.final)


class Toasts(unittest.TestCase):
    def test_text_stays_text(self):
        got = toast.xml('<b> & "x" \x07', ["a < b", "2"], "http://127.0.0.1/planner?todo=1&x=2")
        doc = xml.dom.minidom.parseString(got)
        self.assertEqual([t.firstChild.data for t in doc.getElementsByTagName("text")], ['<b> & "x" ', "a < b", "2"])
        self.assertEqual(doc.documentElement.getAttribute("launch"), "http://127.0.0.1/planner?todo=1&x=2")


class AMonth(Base):
    def test_a_month_with_the_pc_on_and_off(self):
        """Whatever happens: no reminder rings twice, and every one that should have come did, by email or notification."""
        rng, single = random.Random(3), {}
        for n in range(30):
            at = self.clock + timedelta(hours=rng.randint(2, 500))
            t = self.add(f"t{n}", date=f"{at:%Y-%m-%d}", time=f"{at:%H:%M}")
            single[t["title"]] = at
        while self.clock < datetime(2027, 1, 24):
            self.run_to(self.clock + timedelta(hours=rng.randint(1, 12)), timedelta(minutes=30))
            if rng.random() < 0.5:
                self.off_until(self.clock + timedelta(hours=rng.randint(1, 60)))
        self.p.reminders.look()
        text = [m["subject"] + m["text"] for m in self.resend.arrived()]
        for title in single:
            self.assertEqual(sum(f"{title}, " in x or f"- {title}:" in x for x in text), 1, title)
        rung = [s for s in self.shown if s[0] in single]
        self.assertEqual(len(rung), len({s[0] for s in rung}))


if __name__ == "__main__":
    unittest.main()
