"""Reading the calendar: events, clashes and free time. Never changes anything, so it never asks.

Reads every calendar in the user's list (holidays and shared ones too). Only the user's own ones count
as "busy": a public holiday or a colleague's meeting doesn't take the user's time.
"""
from __future__ import annotations

import html
import json
import re
import threading
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

if __package__:
    from . import times
    from .shared import GoogleError, NotConnected
else:  # tests
    import times
    from shared import GoogleError, NotConnected

MAX_DAYS, MAX_EVENTS, MAX_CALENDARS, MAX_PAGES, WORKERS = 400, 100, 20, 4, 4
ANSWERS = {"accepted": "yes", "declined": "no", "tentative": "maybe", "needsAction": "not answered"}


def clean(text, limit: int = 200) -> str:
    """Google's text on one line, without HTML, limited, and no ' (cards put titles between those)."""
    text = html.unescape(re.sub(r"<[^>]*>", " ", str(text or "")))
    text = " ".join("".join(c if c.isprintable() else " " for c in text).split()).replace("'", "’")
    return text if len(text) <= limit else text[:limit].rstrip() + "..."


def title(event: dict) -> str:
    return clean(event.get("summary")) or "(no title)"


class Seen:
    """Events on the user's main calendar that Google told us about, by id. A change needs its event here."""

    def __init__(self, limit: int = 5000):
        self.limit, self.items, self.lock = limit, OrderedDict(), threading.Lock()

    def add(self, event: dict, calendar: str = "") -> None:
        """calendar: the name of another calendar the event is on; '' = the main one."""
        if event.get("id"):
            with self.lock:
                if calendar and self.items.get(event["id"], ("x", None))[0] == "":
                    return  # also on the main calendar: that copy may be changed
                self.items[event["id"]] = (calendar, event)
                self.items.move_to_end(event["id"])
                while len(self.items) > self.limit:
                    self.items.popitem(last=False)

    def knows(self, event_id) -> bool:
        with self.lock:
            return str(event_id or "").strip() in self.items

    def get(self, event_id) -> dict:
        with self.lock:
            calendar, event = self.items.get(str(event_id or "").strip(), ("", None))
        if event is None:
            raise ValueError("unknown event_id: find the event with calendar_events first, then use its event_id")
        if calendar:
            raise ValueError(f"'{title(event)}' is on the calendar '{calendar}': only events on the user's main calendar can be changed")
        return event


def me(event: dict) -> dict:
    return next((a for a in event.get("attendees") or [] if a.get("self")), {})


def others(event: dict) -> list[dict]:
    """The guests: not the user, and no meeting rooms."""
    return [a for a in event.get("attendees") or [] if not a.get("self") and not a.get("resource") and a.get("email")]


def is_busy(event: dict) -> bool:
    if event.get("status") == "cancelled" or me(event).get("responseStatus") == "declined":
        return False
    whole_day = bool((event.get("start") or {}).get("date"))
    availability = str(event.get("availability") or "").upper()
    if availability:
        return not availability.endswith("FREE") and not (whole_day and not availability.endswith("BUSY"))
    # Google leaves the field out for its default; a birthday or "Goa trip" note then doesn't fill the day.
    return event.get("transparency") != "transparent" and not whole_day


def _page_through(gws, start: datetime, end: datetime, calendar_id=None, words: str = "", timeout: int = 30) -> dict:
    out, token = {"events": []}, None
    for _ in range(MAX_PAGES):
        page = gws.call("calendar", "list_events", startTime=times.iso(start), endTime=times.iso(end), orderBy="startTime",
                        pageSize=250, calendarId=calendar_id, fullText=words or None, pageToken=token, timeout=timeout)
        out = {**page, "events": out["events"] + (page.get("events") or [])}
        token = page.get("nextPageToken")
        if not token:
            break
    out["cut"] = bool(token)
    return out


def main_events(gws, start: datetime, end: datetime, timeout: int = 12) -> list[dict]:
    """The user's main calendar only: for the clash check behind a permission card, which must be quick."""
    return _page_through(gws, start, end, timeout=timeout)["events"]


def _has(event: dict, words: str) -> bool:
    """Google ignores the search words for some calendars (holidays: seen live) and sends every event. So we look too."""
    people = [event.get("organizer") or {}, *(event.get("attendees") or [])]
    text = " ".join(str(v) for v in [*(event.get(k) or "" for k in ("summary", "description", "location")),
                                     *(p.get(k) or "" for p in people for k in ("displayName", "email"))]).casefold()
    return all(w in text for w in words.casefold().split())


def collect(gws, start: datetime, end: datetime, words: str = "", seen: Seen | None = None) -> dict:
    """Every calendar at once -> {"rows": [(event, calendar name or '', counts as busy)], "not_read": [...]}."""
    with ThreadPoolExecutor(WORKERS) as pool:
        listing = pool.submit(gws.call, "calendar", "list_calendars", pageSize=250)
        main = _page_through(gws, start, end, words=words)  # fails -> the whole request fails
        not_read = []
        try:
            calendars = listing.result().get("calendars") or []
        except NotConnected:
            raise
        except GoogleError:
            calendars, not_read = [], ["your other calendars"]
        # The main calendar's id is a plain email address, and its name is the one Google just sent.
        rest = [c for c in calendars if c.get("id") and ("@group." in c["id"] or c.get("summary") != main.get("summary"))]
        not_read += [clean(c.get("summary"), 60) for c in rest[MAX_CALENDARS:]]

        def one(c):
            try:
                return c, _page_through(gws, start, end, c["id"], words)
            except GoogleError:
                return c, None
        results = list(pool.map(one, rest[:MAX_CALENDARS]))
    rows, known, cut = [], set(), main["cut"]
    for name, answer in [("", main), *((clean(c.get("summary"), 60) or "another calendar", a) for c, a in results)]:
        if answer is None:
            not_read.append(name)
            continue
        cut = cut or answer["cut"]
        for event in answer["events"]:
            key = (event.get("id"), json.dumps(event.get("start"), sort_keys=True))
            if key in known or event.get("status") == "cancelled" or not event.get("start"):
                continue
            if name and words and not _has(event, words):
                continue
            known.add(key)
            rows.append((event, name, not name or answer.get("accessRole") == "owner"))
            if seen is not None:
                seen.add(event, name)
    rows.sort(key=lambda r: (times.from_google(r[0]["start"])[0], title(r[0])))
    return {"rows": rows, "not_read": not_read, "cut": cut}


def bounds(event: dict) -> tuple[datetime, datetime, bool]:
    start, whole = times.from_google(event.get("start"))
    end = times.from_google(event["end"])[0] if event.get("end") else start + timedelta(days=1 if whole else 0)
    return start, end, whole


def shape(event: dict, calendar: str = "", notes: int = 200) -> dict:
    """What the model gets to see of one event."""
    start, end, whole = bounds(event)
    out = {"event_id": event.get("id"), "title": title(event), "when": times.span(start, end, whole)}
    if calendar:
        out["calendar"] = calendar + " (read-only for you)"
    if event.get("location"):
        out["location"] = clean(event["location"])
    if event.get("description"):
        out["notes"] = clean(event["description"], notes)
    video = ((event.get("conferenceData") or {}).get("videoEntryPoint") or {}).get("uri") or event.get("conferenceUrl")
    if video:
        out["video_link"] = clean(video)
    guests = others(event)
    if guests:
        out["guests"] = [f"{clean(a.get('displayName'), 60)} <{a['email']}>: {ANSWERS.get(a.get('responseStatus'), '?')}".lstrip() for a in guests[:20]]
        if len(guests) > 20:
            out["guests"].append(f"and {len(guests) - 20} more")
    organizer = event.get("organizer") or {}
    if me(event) and not organizer.get("self"):
        out["invited_by"] = clean(organizer.get("displayName") or organizer.get("email") or "?")
        out["your_answer"] = ANSWERS.get(me(event).get("responseStatus"), "?")
    if event.get("recurringEventId") or event.get("recurrence"):
        out["repeats"] = True
    if event.get("htmlLink"):
        out["link"] = event["htmlLink"]
    return out


def overlapping(start: datetime, end: datetime, events: list[dict], skip: set = frozenset()) -> list[str]:
    """Busy events that overlap this time, in words."""
    out = []
    for e in events:
        if not e.get("start") or not is_busy(e) or e.get("id") in skip or e.get("recurringEventId") in skip:
            continue
        s, t, whole = bounds(e)
        if s < end and start < t:
            out.append(f"'{title(e)}' " + ("all day" if whole else f"{s:%H:%M}-{t:%H:%M}"))
    return out


def _range(args: dict, default_days: int) -> tuple[datetime, datetime]:
    today = times.now().replace(hour=0, minute=0)
    start = times.parse(args["start"], "start")[0] if args.get("start") else today
    if args.get("end"):
        end, whole = times.parse(args["end"], "end")
        end = end + timedelta(days=1) if whole else end
    else:
        end = start.replace(hour=0, minute=0) + timedelta(days=default_days)
    if end <= start:
        raise ValueError("end must be after start")
    if end - start > timedelta(days=MAX_DAYS):
        raise ValueError(f"that is a long time: ask for at most {MAX_DAYS} days at once")
    return start, end


def events(gws, args: dict, seen: Seen) -> dict:
    words = " ".join(str(args.get("words") or "").split())[:200]
    start, end = _range(args, 365 if words else 7)
    found = collect(gws, start, end, words, seen)
    rows, by_meaning = found["rows"], False
    if words and not rows:  # exact words found nothing: Google's search by meaning (main calendar only)
        hits = gws.call("calendar", "search_events", query=words, pageSize=50).get("events") or []
        for e in hits:
            if e.get("start") and e.get("status") != "cancelled" and bounds(e)[0] < end and bounds(e)[1] > start:
                seen.add(e)
                rows.append((e, "", True))
        rows.sort(key=lambda r: bounds(r[0])[0])
        by_meaning = bool(rows)
    shown = rows[:MAX_EVENTS]
    out = {"from": times.day(start), "to": times.day(end - timedelta(minutes=1)), "count": len(rows),
           "events": [shape(e, name, 1500 if len(rows) <= 5 else 200) for e, name, _ in shown]}
    if by_meaning:
        out["inexact"] = "No event contains these exact words. These are similar ones: say so."
    clashes = _clashes([e for e, _, mine in shown if mine and is_busy(e)])
    if clashes:
        out["clashes"] = clashes
    if len(rows) > MAX_EVENTS or found["cut"]:
        out["not_complete"] = f"Only the first {len(shown)} events are listed: ask for a shorter period for the rest."
    if found["not_read"]:
        out["could_not_read"] = found["not_read"]
    return out


def _clashes(busy: list[dict]) -> list[str]:
    timed = [(*bounds(e)[:2], title(e)) for e in busy if not bounds(e)[2]]
    out = []
    for i, (s, t, name) in enumerate(timed):
        for s2, t2, name2 in timed[i + 1:]:
            if s2 >= t:
                break  # sorted by start: nothing later can overlap
            if s < t2:
                out.append(f"{times.day(s2)}: '{name}' {s:%H:%M}-{t:%H:%M} and '{name2}' {s2:%H:%M}-{t2:%H:%M}")
    return out[:20]


def _subtract(windows: list, busy: list) -> list:
    for s, t in busy:
        windows = [w for a, b in windows for w in ((a, min(b, s)), (max(a, t), b)) if w[1] > w[0]]
    return windows


def free(gws, args: dict, people: list[str], seen: Seen) -> dict:
    """Free time per day, worked out here from the events (so it can be checked), not by the model."""
    start, end = _range(args, 7)
    if end - start > timedelta(days=62):
        raise ValueError("ask for at most 62 days of free time at once")
    minutes = int(args.get("minutes") or 30)
    if not 5 <= minutes <= 1440:
        raise ValueError("minutes must be between 5 and 1440")
    opens, closes = times.clock(args.get("day_start") or "09:00", "day_start"), times.clock(args.get("day_end") or "21:00", "day_end")
    if closes <= opens:
        raise ValueError("day_end must be after day_start")
    found = collect(gws, start, end, seen=seen)
    busy = [bounds(e)[:2] for e, _, mine in found["rows"] if mine and is_busy(e)]
    start = max(start, times.now())
    windows, d = [], start.date()
    while d < end.date() or (d == end.date() and end.time() > opens):
        if args.get("weekends") is not False or d.weekday() < 5:
            window = (max(datetime.combine(d, opens), start), min(datetime.combine(d, closes), end))
            if window[1] > window[0]:
                windows.append(window)
        d += timedelta(days=1)
    free_time = _subtract(windows, busy)
    out = {"minutes": minutes, "between": f"{opens:%H:%M}-{closes:%H:%M}"}
    if people and free_time:
        answer = gws.call("calendar", "suggest_time", attendeeEmails=people, startTime=times.iso(start), endTime=times.iso(end), durationMinutes=minutes,
                          preferences=json.dumps({"startHour": f"{opens:%H:%M}", "endHour": f"{closes:%H:%M}", "pageSize": 100}))
        slots = [(times.from_google(s.get("start"))[0], times.from_google(s.get("end"))[0]) for s in answer.get("timeSlots") or []]
        free_time = [(max(a, s), min(b, t)) for a, b in free_time for s, t in slots if s < b and a < t]
        checked = [p for p in people if p not in (answer.get("omittedAttendees") or [])]
        if checked:
            out["also_free"] = checked
        if answer.get("omittedAttendees"):
            out["could_not_check"] = answer["omittedAttendees"]  # their calendar isn't shared with the user
    days: dict[str, list[str]] = {}
    for a, b in sorted(set(free_time)):
        if b - a >= timedelta(minutes=minutes):
            days.setdefault(times.day(a), []).append(f"{a:%H:%M}-{b:%H:%M}")
    out["free"] = days or "nothing free in this period"
    whole = [f"{times.span(*bounds(e))}: {title(e)}" for e, _, mine in found["rows"] if mine and bounds(e)[2]]
    if whole:
        out["whole_day_events"] = whole[:20]
    if found["not_read"]:
        out["could_not_read"] = found["not_read"]
    return out
