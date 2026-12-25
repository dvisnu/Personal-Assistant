"""The Planner's "also coming up": calendar events and bills, read only. Run: .venv\\Scripts\\python -m unittest tests.test_soon"""
from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "web"))

from backend import soon as S  # noqa: E402
from backend.config import finance_book  # noqa: E402

NOW = datetime(2026, 12, 25, 10, 0)


def at(day, clock):
    return {"dateTime": datetime.fromisoformat(f"2026-12-{day}T{clock}").astimezone().isoformat()}


class Door:
    asked: list = []

    def __init__(self, events=(), error=None):
        self.events, self.error = list(events), error

    def call(self, service, action, /, **flags):
        Door.asked.append(action)
        if self.error:
            raise self.error
        return {"calendars": []} if action == "list_calendars" else {"events": self.events, "summary": "me"}


class Soon(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.book = finance_book.Book(Path(self._tmp.name), now=lambda: NOW, guess_currency=lambda: "INR")

    def soon(self, *events, error=None):
        return S.soon(self.book, lambda: Door(events, error), lambda: NOW)

    def test_events(self):
        got = self.soon({"id": "1", "summary": "Over", "start": at(25, "08:00"), "end": at(25, "09:00")}, {"id": "2", "summary": "Now", "start": at(25, "09:30"), "end": at(25, "10:30"), "location": "Room 4"},
                        {"id": "3", "summary": "Trip", "start": {"date": "2026-12-24"}, "end": {"date": "2026-12-28"}}, {"id": "4", "summary": "Birthday", "start": {"date": "2026-12-26"}, "end": {"date": "2026-12-27"}},
                        {"id": "5", "summary": "Party", "start": at(26, "22:00"), "end": at(27, "02:00")},
                        {"id": "6", "summary": "No thanks", "start": at(26, "12:00"), "end": at(26, "13:00"), "attendees": [{"self": True, "email": "me@example.com", "responseStatus": "declined"}]})
        self.assertEqual(got["calendar"], "")
        self.assertEqual([(x["title"], x["date"], x["time"], x["end"], x["until"]) for x in got["items"]],
                         [("Trip", "2026-12-25", "", "", "2026-12-27"), ("Now", "2026-12-25", "09:30", "10:30", ""), ("Birthday", "2026-12-26", "", "", ""), ("Party", "2026-12-26", "22:00", "02:00", "")])
        self.assertEqual((got["items"][1]["where"], got["calendar"]), ("Room 4", ""))
        self.assertEqual(set(Door.asked), {"list_calendars", "list_events"})  # reads, nothing else

    def test_bills(self):
        for name, due, every in (("Phone", "2026-12-27", "month"), ("Gym", "2027-02-01", "month"), ("Milk", "2026-12-25", "week")):
            self.book.add_bill({"name": name, "amount": "299", "due": due, "every": every})
        got = self.soon(error=S.calendar_shared.NotConnected("no"))
        self.assertEqual([(x["title"], x["date"], x["kind"]) for x in got["items"]], [("Milk", "2026-12-25", "bill"), ("Phone", "2026-12-27", "bill")])
        self.assertIn("299", got["items"][0]["amount"])
        self.assertEqual(got["calendar"], "off")

    def test_google_is_down(self):
        got = self.soon(error=S.calendar_shared.GoogleError("Google Calendar did not answer"))
        self.assertEqual((got["items"], got["calendar"]), ([], "Google Calendar did not answer"))


if __name__ == "__main__":
    unittest.main()
