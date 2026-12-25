"""What is coming up besides your to-dos: Google Calendar and the bills of your money notebook. Only reads.

A calendar that isn't connected or doesn't answer never stops the Planner: the bills still come, with one line that says why.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Callable

from .config import calendar_reader, calendar_shared, finance_money

DAYS = 7


def events(door, now: datetime) -> list[dict]:
    start = datetime.combine(now.date(), datetime.min.time()).astimezone()
    out = []
    for event, calendar, _ in calendar_reader.collect(door, start, start + timedelta(days=DAYS))["rows"]:
        a, b, whole = calendar_reader.bounds(event)
        if b <= now or calendar_reader.me(event).get("responseStatus") == "declined":
            continue
        first = max(a.date(), now.date())  # a trip that began on Monday is still on today
        last = (b - timedelta(seconds=1)).date() if whole or b - a >= timedelta(days=1) else first  # a party until 2 at night is one day
        out.append({"kind": "event", "title": calendar_reader.title(event), "date": first.isoformat(), "time": "" if whole or a.date() < first else f"{a:%H:%M}",
                    "end": "" if whole or last != first else f"{b:%H:%M}", "until": last.isoformat() if last > first else "", "where": calendar_reader.clean(event.get("location"), 80), "from": calendar})
    return out


def bills(book, now: datetime) -> list[dict]:
    end, out = now.date() + timedelta(days=DAYS - 1), []
    with book.reading():
        for bill in book.bills():
            for due in book.open_dates(bill, end)[1]:
                out.append({"kind": "income" if bill["kind"] == "income" else "bill", "title": bill["name"], "date": due.isoformat(), "time": "", "late": due < now.date(),
                            "amount": finance_money.show(bill["amount"], book.currency())})
    return out


def soon(book, door: Callable = calendar_shared.Gws, now: Callable[[], datetime] = datetime.now) -> dict:
    problem, found = "", []
    try:
        found = events(door(), now())
    except calendar_shared.NotConnected:
        problem = "off"
    except Exception as exc:  # Google, the internet, an odd answer
        problem = str(exc) or type(exc).__name__
    try:
        found += bills(book, now())
    except ValueError:
        pass  # Finance was never used: no currency yet
    return {"items": sorted(found, key=lambda x: (x["date"], x["time"], x["title"])), "calendar": problem}
