"""Days, times and repeats. Only the calendar: nothing here knows what a to-do is.

A repeat is a short text: day, weekdays, week, 2 weeks, month, 3 months, 6 months, year, or "days 0,2,4"
(Monday = 0). `anchor` is the day of the month it was made for: the 31st becomes the 30th in April, and is the
31st again in May.
"""
from __future__ import annotations

import calendar
import re
from datetime import date, datetime, timedelta

MONTHS = {"month": 1, "3 months": 3, "6 months": 6, "year": 12}
DAYS = {"day": 1, "week": 7, "2 weeks": 14}
REPEATS = ("day", "weekdays", "week", "2 weeks", "month", "3 months", "6 months", "year")
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MORNING = "09:00"  # when a to-do without a time reminds you
LAST = date(2100, 1, 1)


def day(value) -> date:
    try:
        d = date.fromisoformat(str(value or "").strip())
    except ValueError:
        raise ValueError(f"'{value}' is not a day. Write it as YYYY-MM-DD") from None
    if not date(2000, 1, 1) <= d < LAST:
        raise ValueError(f"{d} is too far away")
    return d


def clock(value) -> str:
    m = re.fullmatch(r"(\d{1,2}):(\d\d)", str(value or "").strip())
    if not m or int(m[1]) > 23 or int(m[2]) > 59:
        raise ValueError(f"'{value}' is not a time. Write it as HH:MM, 24 hours")
    return f"{int(m[1]):02}:{m[2]}"


def repeat(value) -> str:
    """The repeat in its one spelling, "" for none."""
    text = str(value or "").strip().lower()
    if not text or text in REPEATS:
        return text
    m = re.fullmatch(r"days ([0-6](?:,[0-6])*)", text)
    if not m:
        raise ValueError(f"'{value}' is not a repeat. Use one of: {', '.join(REPEATS)}, or 'days 0,2' (Monday = 0)")
    days = sorted({int(n) for n in m[1].split(",")})
    return "day" if len(days) == 7 else "weekdays" if days == [0, 1, 2, 3, 4] else "days " + ",".join(map(str, days))


def _on(rep: str) -> set[int] | None:
    return {0, 1, 2, 3, 4} if rep == "weekdays" else {int(n) for n in rep[5:].split(",")} if rep.startswith("days ") else None


def fits(d: date, rep: str) -> date:
    """The first day from d on that this repeat allows. Only matters for repeats on named weekdays."""
    on = _on(rep)
    while on and d.weekday() not in on:
        d += timedelta(days=1)
    return d


def months_on(d: date, n: int, anchor: int) -> date:
    at = d.year * 12 + d.month - 1 + n
    year, month = at // 12, at % 12 + 1
    return date(year, month, min(anchor or d.day, calendar.monthrange(year, month)[1]))


def after(start: date, rep: str, anchor: int, than: date) -> date:
    """The first day of the repeat that is later than `than`, and later than `start`."""
    than = max(than, start)
    if rep in DAYS:
        return start + timedelta(days=((than - start).days // DAYS[rep] + 1) * DAYS[rep])
    if rep in MONTHS:
        n = MONTHS[rep]
        step = max(1, ((than.year - start.year) * 12 + than.month - start.month) // n)
        while (d := months_on(start, step * n, anchor)) <= than:
            step += 1
        return d
    return fits(than + timedelta(days=1), rep)


def says(rep: str, d: date | None = None) -> str:
    """How a person would say it."""
    if not rep:
        return ""
    on = _on(rep)
    if rep == "weekdays":
        return "Monday to Friday"
    if on:
        names = [WEEKDAYS[n] for n in sorted(on)]
        return "Every " + (names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1])
    if rep == "week" and d:
        return f"Every {WEEKDAYS[d.weekday()]}"
    return "Every " + rep


def moment(d: str, time: str, before: int) -> datetime:
    """When to remind: `before` minutes ahead of the day and time."""
    return datetime.fromisoformat(f"{d}T{time or MORNING}") - timedelta(minutes=before)
