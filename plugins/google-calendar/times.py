"""Dates and times: what the model writes -> what Google wants -> words on the permission card.

All times are the user's local wall-clock time, without a time zone: Google resolves the zone from the
user's own calendar settings. The weekday is always worked out here, never taken from the model: that is
how a wrong "Friday" becomes visible on the card.
"""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Optional

DAYS = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]
EVERY = {"day": "DAILY", "week": "WEEKLY", "month": "MONTHLY", "year": "YEARLY"}
SHAPE = re.compile(r"(\d{4}-\d\d-\d\d)(?:[T ](\d\d:\d\d)(?::\d\d(?:\.\d+)?)?)?")
MAX_REMINDER = 40_320  # Google's limit: 4 weeks


def now() -> datetime:
    return datetime.now().replace(second=0, microsecond=0)


def parse(value, name: str) -> tuple[datetime, bool]:
    """'2027-01-08T15:00' -> (datetime, False); '2027-01-08' -> (midnight, True = a whole day)."""
    text = str(value or "").strip()
    m = SHAPE.fullmatch(text)
    if not m:
        raise ValueError(f"{name} must be a local date or time like 2027-01-08 or 2027-01-08T15:00, without a time zone (got '{text[:40]}')")
    try:
        return datetime.fromisoformat(m.group(1) + "T" + (m.group(2) or "00:00")), m.group(2) is None
    except ValueError:
        raise ValueError(f"{name}: '{text}' doesn't exist in the calendar") from None


def clock(value, name: str) -> time:
    try:
        return time.fromisoformat(str(value).strip().zfill(5))
    except ValueError:
        raise ValueError(f"{name} must be a time like 09:00") from None


def from_google(value: Optional[dict]) -> tuple[datetime, bool]:
    """Google's {"date"} or {"dateTime"} -> local wall-clock time."""
    value = value or {}
    if value.get("date"):
        return datetime.fromisoformat(value["date"][:10]), True
    if not value.get("dateTime"):
        raise ValueError("Google sent an event without a time")
    moment = datetime.fromisoformat(value["dateTime"].replace("Z", "+00:00"))
    return (moment.astimezone().replace(tzinfo=None) if moment.tzinfo else moment), False


def day(moment: datetime | date) -> str:
    return f"{moment:%a} {moment.day} {moment:%b %Y}"  # Fri 8 Jan 2027


def span(start: datetime, end: datetime, whole_days: bool) -> str:
    """The event's time in words. `end` is exclusive, as Google counts."""
    if whole_days:
        last = end - timedelta(days=1)
        return f"{day(start)}, all day" if last <= start else f"{day(start)} to {day(last)}, all day"
    if end.date() == start.date():
        return f"{day(start)}, {start:%H:%M}-{end:%H:%M}"
    return f"{day(start)}, {start:%H:%M} to {day(end)}, {end:%H:%M}"


def iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%S")


def lead(minutes: int) -> str:
    """10080 -> '1 week before'."""
    for size, word in ((10_080, "week"), (1_440, "day"), (60, "hour")):
        if minutes and minutes % size == 0:
            n = minutes // size
            return f"{n} {word}{'s' if n > 1 else ''} before"
    return f"{minutes} minutes before" if minutes else "at the start"


def reminders(value) -> Optional[list[int]]:
    if value is None:
        return None
    if not isinstance(value, list) or len(value) > 5:
        raise ValueError("reminders must be a list of at most 5 numbers (minutes before the start)")
    try:
        out = sorted({int(v) for v in value}, reverse=True)
    except (TypeError, ValueError):
        raise ValueError("reminders must be numbers: minutes before the start") from None
    if any(not 0 <= v <= MAX_REMINDER for v in out):
        raise ValueError("a reminder can be at most 4 weeks (40320 minutes) before the start")
    return out


def repeat(value, start: datetime, whole_days: bool) -> tuple[str, str]:
    """{'every': 'week', 'days': ['MO']} -> (rule for Google, words for the card)."""
    if not isinstance(value, dict) or value.get("every") not in EVERY:
        raise ValueError("repeat needs every: day, week, month or year")
    extra = set(value) - {"every", "interval", "days", "until", "times"}
    if extra:
        raise ValueError(f"repeat doesn't know: {', '.join(sorted(extra))}")
    every, interval = value["every"], int(value.get("interval") or 1)
    if not 1 <= interval <= 99:
        raise ValueError("repeat interval must be between 1 and 99")
    rule = [f"FREQ={EVERY[every]}"] + ([f"INTERVAL={interval}"] if interval > 1 else [])
    words = f"every {every}" if interval == 1 else f"every {interval} {every}s"
    days = value.get("days")
    if days:
        days = [str(d).upper()[:2] for d in (days if isinstance(days, list) else [days])]
        if every != "week" or any(d not in DAYS for d in days):
            raise ValueError("repeat days only work with every: week, as MO TU WE TH FR SA SU")
        if DAYS[start.weekday()] not in days:
            raise ValueError(f"the first date, {day(start)}, isn't one of the repeat days {', '.join(days)}: start on one of them")
        days = [d for d in DAYS if d in days]
        rule.append("BYDAY=" + ",".join(days))
        words += " on " + ", ".join(f"{date(2024, 1, 1 + DAYS.index(d)):%a}" for d in days)
    if value.get("until") and value.get("times"):
        raise ValueError("repeat: give until or times, not both")
    if value.get("times"):
        times = int(value["times"])
        if not 2 <= times <= 730:
            raise ValueError("repeat times must be between 2 and 730")
        return "RRULE:" + ";".join(rule + [f"COUNT={times}"]), f"{words}, {times} times"
    if value.get("until"):
        until, _ = parse(value["until"], "repeat until")
        if until.date() < start.date():
            raise ValueError("repeat until is before the first date")
        last = until.replace(hour=23, minute=59, second=59)  # the last day counts; Google wants UTC here
        stamp = f"{until:%Y%m%d}" if whole_days else f"{last.astimezone(timezone.utc):%Y%m%dT%H%M%SZ}"
        return "RRULE:" + ";".join(rule + [f"UNTIL={stamp}"]), f"{words} until {day(until)}"
    return "RRULE:" + ";".join(rule), f"{words}, with no end date"
