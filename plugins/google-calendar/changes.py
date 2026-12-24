"""Changing the calendar: add, change, delete, answer an invitation.

Every change works in three steps, as in Drive (Lesson 14):
  plan_*     before the user is asked. Looks at the calendar (reading is free) but changes nothing:
             the current event comes from Google, never from the model, and clashes are looked up.
  describe   the permission card, written from the plan: exact day and time, one date or the whole
             series, clashes, and everybody Google will email.
  run        after the yes, with that same plan. Looks each event up again: moved, renamed or with other
             guests in the meantime -> nothing happens.
Only the user's main calendar is ever changed.
"""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

if __package__:
    from . import times
    from .reader import WORKERS, bounds, clean, is_busy, main_events, me, others, overlapping, title  # noqa: F401
    from .shared import GoogleError, NotConnected
else:  # tests
    import times
    from reader import WORKERS, bounds, clean, is_busy, main_events, me, others, overlapping, title  # noqa: F401
    from shared import GoogleError, NotConnected

MAX_ADD, MAX_IDS, MAX_GUESTS, MAX_TITLE, MAX_NOTES, MAX_CHECK_DAYS = 20, 50, 50, 300, 5000, 8
EMAIL = re.compile(r"[A-Za-z0-9._%+'-]{1,64}@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")
ANSWERS = {"yes": "accepted", "no": "declined", "maybe": "tentative"}
UNDO_DELETE = "restore it within 30 days from the bin: https://calendar.google.com/calendar/r/trash"


# ---------------------------------------------------------------- checking what the model sent

def emails(value, name: str) -> list[str]:
    if value in (None, "", []):
        return []
    out = []
    for v in value if isinstance(value, list) else [value]:
        address = str(v or "").strip()
        if not EMAIL.fullmatch(address):
            raise ValueError(f"{name}: '{address[:60]}' is not an email address. Don't guess one: look for the person in earlier events with calendar_events(words=...), or report that the address is missing")
        out.append(address)
    out = list({a.lower(): a for a in out}.values())
    if len(out) > MAX_GUESTS:
        raise ValueError(f"at most {MAX_GUESTS} guests")
    return out


def _text(value, limit: int, name: str) -> str:
    text = str(value or "").strip()
    if len(text) > limit:
        raise ValueError(f"{name} is too long (max {limit} characters)")
    return text


def _when(args: dict, length: timedelta | None = None) -> tuple[datetime, datetime, bool]:
    """start + (end or minutes or the event's current length). For whole days `end` is the LAST day."""
    start, whole = times.parse(args.get("start"), "start")
    if args.get("end") and args.get("minutes"):
        raise ValueError("give end or minutes, not both")
    if args.get("end"):
        end, end_whole = times.parse(args["end"], "end")
        if end_whole != whole:
            raise ValueError("start and end must both be a date, or both a date with a time")
        end += timedelta(days=1 if whole else 0)
    elif args.get("minutes"):
        if whole:
            raise ValueError("minutes needs a start with a time, like 2027-01-08T15:00")
        end = start + timedelta(minutes=int(args["minutes"]))
    else:
        end = start + (length or (timedelta(days=1) if whole else timedelta(hours=1)))
    if end <= start:
        raise ValueError("the end must be after the start")
    if end - start > timedelta(days=366):
        raise ValueError("an event can last at most a year")
    return start, end, whole


def _ids(args: dict) -> list[str]:
    ids = args.get("event_ids") or args.get("event_id")
    ids = list(dict.fromkeys(str(i).strip() for i in (ids if isinstance(ids, list) else [ids]) if str(i or "").strip()))
    if not ids:
        raise ValueError("event_ids is required: take them from calendar_events")
    if len(ids) > MAX_IDS:
        raise ValueError(f"at most {MAX_IDS} events in one call")
    return ids


# ---------------------------------------------------------------- the event as it is now

def _fetch(gws, event_id: str) -> dict:
    event = gws.call("calendar", "get_event", eventId=event_id, timeout=12)
    event = event.get("event") if isinstance(event.get("event"), dict) else event
    if not event.get("id") or not event.get("start") or event.get("status") == "cancelled":
        raise ValueError("this event no longer exists: search again")
    return event


def _target(gws, seen, event_id: str, scope: str) -> dict:
    """The event to change, fresh from Google, and what it is: one event, one date of a series, or all of it."""
    known = seen.get(event_id)
    if scope not in ("", "this", "all"):
        raise ValueError("scope must be this or all")
    series = known.get("recurringEventId") or (known["id"] if known.get("recurrence") else "")
    if series and not scope:
        raise ValueError(f"'{title(known)}' repeats: say scope 'this' (only {times.day(bounds(known)[0])}) or 'all' (the whole series). Take 'this' unless the request clearly means every date")
    if not series or scope == "this":
        if known.get("recurrence"):
            raise ValueError("this is the whole series: find the single date with calendar_events first")
        return {"now": _fetch(gws, known["id"]), "all": False, "seen": known, "repeats": bool(series)}
    return {"now": _fetch(gws, series), "all": True, "seen": known, "repeats": True}


def _mark(event: dict) -> tuple:
    """What must still be the same when the change really happens."""
    return (event.get("summary"), json.dumps([event.get("start"), event.get("end"), event.get("recurrence")], sort_keys=True),
            tuple(sorted(a["email"].lower() for a in others(event))))


def _still_same(gws, p: dict) -> None:
    if _mark(_fetch(gws, p["now"]["id"])) != _mark(p["now"]):
        raise ValueError("it was changed since the search, so nothing was done: search again")


def _addresses(event: dict) -> list[str]:
    return [a["email"] for a in others(event)]


def _mine(event: dict) -> bool:
    organizer = event.get("organizer") or {}
    return bool(organizer.get("self")) or not organizer.get("email") or not me(event)


def _level(p: dict) -> str:
    """Always said out loud: Google's default is to email every guest. EXTERNAL_ONLY is what Google
    Calendar's own "Don't send" button does. NONE: the card named nobody, so nobody gets an email
    (no guests, or a change only the user sees, like their own reminder)."""
    return ("EXTERNAL_ONLY" if p["quiet"] else "ALL") if p["people"] else "NONE"


def _mail_line(people: list[str], quiet: bool) -> str:
    """Always a line of its own, always starting like this: web/backend/hermes.py shows it as a warning."""
    if not people:
        return ""
    who = f"{len(people)} {'person' if len(people) == 1 else 'people'}: {', '.join(people)}"
    return f"\nGoogle will email guests outside Google Calendar only, out of {who}." if quiet else f"\nGoogle will email {who}."


def _mailed(p: dict) -> dict:
    """For the result: who got an email. Quiet: only Google knows which guests are outside Google Calendar."""
    if not p["people"]:
        return {}
    return {"not_emailed": "guests who use Google Calendar (others still get an email)"} if p["quiet"] else {"emailed": p["people"]}


def _union(*lists) -> list[str]:
    return list({a.lower(): a for part in lists for a in part}.values())


# ---------------------------------------------------------------- add

def plan_add(args: dict, gws, seen) -> dict:
    items = args.get("events")
    items = [items] if isinstance(items, dict) else items
    if not isinstance(items, list) or not items or not all(isinstance(i, dict) for i in items):
        raise ValueError("events must be a list with one or more events")
    if len(items) > MAX_ADD:
        raise ValueError(f"at most {MAX_ADD} events in one call")
    plans = []
    for item in items:
        name = " ".join(_text(item.get("title"), MAX_TITLE, "title").split())
        if not name:
            raise ValueError("every event needs a title")
        start, end, whole = _when(item)
        rule, words = times.repeat(item["repeat"], start, whole) if item.get("repeat") else ("", "")
        guests = emails(item.get("guests"), "guests")
        plans.append({"title": name, "start": start, "end": end, "whole": whole, "rule": rule, "repeat": words, "guests": guests, "people": guests,
                      "location": _text(item.get("location"), 500, "location"), "notes": _text(item.get("notes"), MAX_NOTES, "notes"),
                      "reminders": times.reminders(item.get("reminders")), "video": item.get("video_call") is True, "quiet": item.get("quiet") is True})
    _look_for_clashes(gws, plans, twins=True)
    return {"plans": plans, "people": _union(*(p["people"] for p in plans))}


def _look_for_clashes(gws, plans: list[dict], twins: bool = False) -> None:
    """Fills p["clashes"]. Also refuses an event that is already there: after a timeout the model may try twice."""
    days = sorted({p["start"].date() for p in plans if p.get("start") and (twins or not p["whole"])})
    if not days:
        return

    def read(d):
        first = datetime.combine(d, datetime.min.time())
        try:
            return main_events(gws, first, first + timedelta(days=1))
        except NotConnected:
            raise
        except GoogleError:
            return None
    with ThreadPoolExecutor(WORKERS) as pool:
        found = dict(zip(days, pool.map(read, days[:MAX_CHECK_DAYS])))
    for p in plans:
        if not p.get("start"):
            continue
        events = found.get(p["start"].date())
        if twins and events and any(e.get("start") and title(e) == clean(p["title"]) and bounds(e)[:2] == (p["start"], p["end"]) for e in events):
            raise ValueError(f"'{clean(p['title'])}' is already in the calendar on {times.span(p['start'], p['end'], p['whole'])}: nothing was added")
        if not p["whole"]:
            p["clashes"] = None if events is None else overlapping(p["start"], p["end"], events, p.get("skip") or set())
    timed = [p for p in plans if p.get("start") and not p["whole"]] if twins else []
    for i, p in enumerate(timed):  # the new events among themselves
        for q in timed[:i]:
            if p["start"] < q["end"] and q["start"] < p["end"] and p.get("clashes") is not None:
                p["clashes"].append(f"'{clean(q['title'])}' {q['start']:%H:%M}-{q['end']:%H:%M} (also new)")


def _clash_words(p: dict) -> str:
    if p.get("whole") or not p.get("start") or "clashes" not in p:
        return ""
    if p["clashes"] is None:
        return " I couldn't check for clashes."
    first = " (first date only)" if p.get("repeat") or p.get("all") else ""
    return f" Clashes{first} with {'; '.join(p['clashes'][:5])}." if p["clashes"] else ""


def _describe_new(p: dict) -> str:
    out = times.span(p["start"], p["end"], p["whole"])
    if p["start"] < times.now() and not (p["whole"] and p["end"] > times.now()):
        out += " (in the past)"
    if p["repeat"]:
        out += f", repeats {p['repeat']}"
    out += "."
    if p["location"]:
        out += f" Place: {clean(p['location'])}."
    if p["reminders"] is not None:
        out += f" Reminder: {', '.join(times.lead(m) for m in p['reminders']) or 'none'}."
    if p["video"]:
        out += " With a Google Meet link."
    if p["notes"]:
        out += f" Notes: {clean(p['notes'], 600 if p['guests'] else 200)}"
    out += _clash_words(p)
    return out


def describe_add(plan: dict) -> str:
    plans = plan["plans"]
    if len(plans) == 1:
        return f"add to your Google Calendar: '{clean(plans[0]['title'])}'\n{_describe_new(plans[0])}" + _mail_line(plan["people"], plans[0]["quiet"])
    lines = [f"{i}. {clean(p['title'], 80)}: {_describe_new(p)}" + (f" Guests: {', '.join(p['guests'])}." if p["guests"] else "") for i, p in enumerate(plans, 1)]
    return f"add to your Google Calendar: '{len(plans)} events'\n" + "\n".join(lines) + _mail_line(plan["people"], all(p["quiet"] for p in plans if p["people"]))


def _reminder_flags(minutes) -> dict:
    if minutes is None:
        return {}
    if not minutes:
        return {"useDefaultReminders": "false"}
    return {"overrideReminders": [json.dumps({"method": "popup", "minutes": m}) for m in minutes]}


def _guest_items(addresses: list[str]) -> list[str] | None:
    return [json.dumps({"email": a}) for a in addresses] or None


def _saved(event: dict, p: dict) -> dict:
    """What Google really stored, and a warning if that isn't what the user said yes to."""
    event = event.get("event") if isinstance(event.get("event"), dict) else event
    out = {"title": title(event) if event.get("summary") else clean(p.get("title") or ""), "event_id": event.get("id"), "link": event.get("htmlLink")}
    if not event.get("id") or not event.get("start"):
        return {**out, "warning": "Google didn't show the saved event: check it with calendar_events"}
    start, end, whole = bounds(event)
    out["when"] = times.span(start, end, whole)
    if p.get("start") and (start, end) != (p["start"], p["end"]):
        out["warning"] = f"Google stored {out['when']}, not {times.span(p['start'], p['end'], p['whole'])}: report this to the user"
    missing = {a.lower() for a in p.get("guests") or []} - {a.lower() for a in _addresses(event)}
    if missing:
        out["warning"] = (out.get("warning", "") + f" These guests are not on the saved event: {', '.join(sorted(missing))}").strip()
    out.update(_mailed(p))
    if p.get("clashes"):
        out["clashes"] = p["clashes"]
    return out


def _add(gws, seen, p: dict) -> dict:
    end = p["end"]  # Google counts the end of a whole-day event as the day after the last one: so do we
    event = gws.call("calendar", "create_event", confirmed=True, summary=p["title"], startTime=times.iso(p["start"]), endTime=times.iso(end),
                     allDay=p["whole"], location=p["location"] or None, description=p["notes"] or None, recurrenceData=[p["rule"]] if p["rule"] else None,
                     attendees=_guest_items(p["guests"]), addGoogleMeetUrl=p["video"], notificationLevel=_level(p), **_reminder_flags(p["reminders"]))
    out = _saved(event, p)
    seen.add(event.get("event") if isinstance(event.get("event"), dict) else event)
    return {**out, **({"repeats": p["repeat"]} if p["repeat"] else {})}


# ---------------------------------------------------------------- change

def plan_change(args: dict, gws, seen) -> dict:
    p = _target(gws, seen, args.get("event_id"), str(args.get("scope") or ""))
    now = p["now"]
    old_start, old_end, old_whole = bounds(now)
    flags, words, new = {}, [], {}
    if args.get("title"):
        new_title = " ".join(_text(args["title"], MAX_TITLE, "title").split())
        if new_title != (now.get("summary") or ""):
            flags["summary"] = new_title
            words.append(f"New title: '{clean(new_title)}'")
    if args.get("start") or args.get("end") or args.get("minutes"):
        start, end, whole = _new_time(args, p, old_start, old_end, old_whole)
        if (start, end, whole) != (old_start, old_end, old_whole):
            new = {"start": start, "end": end, "whole": whole}
            flags.update(startTime=times.iso(start), endTime=times.iso(end))
            if whole != old_whole:
                flags["allDay"] = "true" if whole else "false"
            elif whole:
                flags["allDay"] = "true"
            words.append(f"New time: {f'{start:%H:%M}-{end:%H:%M} on every date, also dates that were moved separately' if p['all'] and not whole else times.span(start, end, whole)}")
    for key, flag, limit, word in (("location", "location", 500, "New place"), ("notes", "description", MAX_NOTES, "New notes")):
        if args.get(key) is not None:
            value = _text(args[key], limit, key)
            if value != (now.get(flag) or ""):
                flags[flag] = value
                words.append(f"{word}: {clean(value, 600) or '(empty)'}")
    shared = bool(flags)
    have = {a.lower() for a in _addresses(now)}
    added = [a for a in emails(args.get("add_guests"), "add_guests") if a.lower() not in have]
    removed = [a for a in emails(args.get("remove_guests"), "remove_guests")]
    unknown = [a for a in removed if a.lower() not in have]
    if unknown:
        raise ValueError(f"not a guest of this event: {', '.join(unknown)}")
    if added:
        flags["addedAttendees"] = _guest_items(added)
        words.append(f"Invite {', '.join(added)}")
    if removed:
        flags["removedAttendeeEmails"] = removed
        words.append(f"Remove {', '.join(removed)} from the guests")
    if args.get("video_call") is True:
        flags["addGoogleMeetUrl"] = True
        words.append("Add a Google Meet link")
    shared = shared or bool(added or removed or args.get("video_call") is True)
    reminders = times.reminders(args.get("reminders"))
    if reminders is not None:
        flags.update(_reminder_flags(reminders))
        words.append(f"Reminder: {', '.join(times.lead(m) for m in reminders) or 'none'}")
    if not flags:
        raise ValueError("nothing to do: the event already is like that")
    if shared and not _mine(now) and not (now.get("guestPermissions") or {}).get("guestsCanModify"):
        who = clean((now.get("organizer") or {}).get("displayName") or (now.get("organizer") or {}).get("email"))
        raise ValueError(f"'{title(now)}' was organised by {who}, so only they can change it. The user can answer the invitation (calendar_reply) or change their own reminders")
    p.update(new, flags=flags, words=words, guests=added, quiet=args.get("quiet") is True,
             people=_union(_addresses(now), added) if shared else [], skip={now["id"], p["seen"].get("recurringEventId") or now["id"]})
    if new:
        _look_for_clashes(gws, [p])
    return {"plans": [p], "people": p["people"]}


def _new_time(args: dict, p: dict, old_start: datetime, old_end: datetime, old_whole: bool) -> tuple[datetime, datetime, bool]:
    if not p["all"]:
        if not args.get("start"):
            args = {**args, "start": old_start.strftime("%Y-%m-%d" if old_whole else "%Y-%m-%dT%H:%M")}
        same_kind = times.parse(args["start"], "start")[1] == old_whole
        return _when(args, old_end - old_start if same_kind else None)
    # A whole series: the model names a time on the date it saw; the same shift goes onto the first date.
    seen_start, seen_end, seen_whole = bounds(p["seen"])
    start, end, whole = _new_time(args, {**p, "all": False}, seen_start, seen_end, seen_whole)
    if whole != old_whole or start.date() != seen_start.date():
        raise ValueError("a whole series can only move to another time of day. For other days: delete the series and add a new one, if the request asks for that")
    first = old_start + (start - seen_start)
    return first, first + (end - start), whole


def describe_change(plan: dict) -> str:
    p = plan["plans"][0]
    start, end, whole = bounds(p["now"])
    which = "THE WHOLE SERIES, every date" if p["all"] else f"{times.span(start, end, whole)}{' (only this date)' if p['repeats'] else ''}"
    return f"change in your Google Calendar: '{title(p['now'])}'\nNow: {which}.\n{'. '.join(w.rstrip('.') for w in p['words'])}.{_clash_words(p)}" + _mail_line(plan["people"], p["quiet"])


def _change(gws, seen, p: dict) -> dict:
    _still_same(gws, p)
    event = gws.call("calendar", "update_event", confirmed=True, eventId=p["now"]["id"], notificationLevel=_level(p), **p["flags"])
    out = _saved(event, p)
    seen.add(event.get("event") if isinstance(event.get("event"), dict) else event)
    start, end, whole = bounds(p["now"])
    return {**out, "changed": p["words"], "before": f"'{title(p['now'])}' {times.span(start, end, whole)}", **({"whole_series": True} if p["all"] else {})}


# ---------------------------------------------------------------- delete

def plan_delete(args: dict, gws, seen) -> dict:
    ids, scope = _ids(args), str(args.get("scope") or "")
    for i in ids:
        seen.get(i)  # all known, before anything is fetched
    with ThreadPoolExecutor(WORKERS) as pool:
        found = list(pool.map(lambda i: _target(gws, seen, i, scope), ids))
    plans = list({p["now"]["id"]: p for p in found}.values())  # two dates of one series, scope all = one deletion
    for p in plans:
        own = _mine(p["now"])
        organizer = (p["now"].get("organizer") or {}).get("email")
        p.update(quiet=args.get("quiet") is True, own=own, people=_addresses(p["now"]) if own else [organizer] if organizer else [])
    return {"plans": plans, "people": _union(*(p["people"] for p in plans))}


def _which(p: dict) -> str:
    start, end, whole = bounds(p["now"])
    if p["all"]:
        return "THE WHOLE SERIES, every date"
    return times.span(start, end, whole) + (" (only this date)" if p["repeats"] else "")


def describe_delete(plan: dict) -> str:
    plans = plan["plans"]
    lines = [f"{'' if len(plans) == 1 else f'{i}. {title(p['now'])[:80]}: '}{_which(p)}." + ("" if p["own"] else " Someone else organised it: this only removes it from your calendar.") for i, p in enumerate(plans, 1)]
    name = title(plans[0]["now"]) if len(plans) == 1 else f"{len(plans)} events"
    return f"delete from your Google Calendar: '{name}'\n" + "\n".join(lines) + "\nYou can restore it for 30 days." + _mail_line(plan["people"], plans[0]["quiet"])


def _delete(gws, seen, p: dict) -> dict:
    _still_same(gws, p)
    gws.call("calendar", "delete_event", confirmed=True, eventId=p["now"]["id"], notificationLevel=_level(p))
    return {"deleted": title(p["now"]), "when": _which(p), **_mailed(p), "undo": UNDO_DELETE}


# ---------------------------------------------------------------- answer an invitation

def plan_reply(args: dict, gws, seen) -> dict:
    ids, scope, answer = _ids(args), str(args.get("scope") or ""), str(args.get("answer") or "").lower()
    if answer not in ANSWERS:
        raise ValueError("answer must be yes, no or maybe")
    message = _text(args.get("message"), 500, "message")
    for i in ids:
        if not seen.knows(i):  # an invitation that only came by email: its id is in that email, not in the calendar list
            try:
                seen.add(_fetch(gws, i))
            except NotConnected:
                raise
            except GoogleError:
                raise ValueError("Google doesn't have this invitation in the calendar, so it can't be answered here: the user opens the invitation email and clicks Yes, Maybe or No") from None
        seen.get(i)
    with ThreadPoolExecutor(WORKERS) as pool:
        found = list(pool.map(lambda i: _target(gws, seen, i, scope), ids))
    plans = list({p["now"]["id"]: p for p in found}.values())
    for p in plans:
        now = p["now"]
        if not me(now) or _mine(now):
            raise ValueError(f"'{title(now)}' is not an invitation from someone else: there is nothing to answer")
        if me(now).get("responseStatus") == ANSWERS[answer] and not message:
            raise ValueError(f"the user already answered {answer} to '{title(now)}'")
        p.update(answer=answer, message=message, quiet=args.get("quiet") is True, people=[now["organizer"]["email"]])
    return {"plans": plans, "people": _union(*(p["people"] for p in plans))}


def describe_reply(plan: dict) -> str:
    plans, p = plan["plans"], plan["plans"][0]
    lines = [f"{'' if len(plans) == 1 else f'{i}. {title(q['now'])[:80]}: '}{_which(q)}, from {q['people'][0]}." for i, q in enumerate(plans, 1)]
    name = title(p["now"]) if len(plans) == 1 else f"{len(plans)} invitations"
    return (f"answer {p['answer'].upper()} in your Google Calendar: '{name}'\n" + "\n".join(lines)
            + (f"\nMessage: {clean(p['message'], 600)}" if p["message"] else "") + _mail_line(plan["people"], p["quiet"]))


def _reply(gws, seen, p: dict) -> dict:
    _still_same(gws, p)
    gws.call("calendar", "respond_to_event", confirmed=True, eventId=p["now"]["id"], responseStatus=ANSWERS[p["answer"]],
             responseComment=p["message"] or None, notificationLevel=_level(p))
    stored = me(_fetch_after(gws, p["now"]["id"])).get("responseStatus")
    out = {"title": title(p["now"]), "when": _which(p), "answered": p["answer"], **_mailed(p)}
    if stored and stored != ANSWERS[p["answer"]]:
        out["warning"] = "Google still shows the old answer: check it with calendar_events"
    return out


def _fetch_after(gws, event_id: str) -> dict:
    try:
        return _fetch(gws, event_id)
    except (GoogleError, ValueError):
        return {}


CHANGES = {"calendar_add": (plan_add, describe_add, _add), "calendar_change": (plan_change, describe_change, _change),
           "calendar_delete": (plan_delete, describe_delete, _delete), "calendar_reply": (plan_reply, describe_reply, _reply)}


def run(tool: str, gws, seen, plan: dict) -> dict:
    """Every event on its own: one that fails doesn't stop the rest, and is reported by name."""
    one, plans = CHANGES[tool][2], plan["plans"]
    if len(plans) == 1:
        return one(gws, seen, plans[0])

    def safe(p):
        try:
            return one(gws, seen, p), None
        except (GoogleError, ValueError) as exc:
            return None, {"event": clean(p["title"]) if p.get("title") else title(p["now"]), "reason": str(exc)}
    with ThreadPoolExecutor(WORKERS) as pool:
        results = list(pool.map(safe, plans))
    done, failed = [r for r, _ in results if r], [f for _, f in results if f]
    return {"done_count": len(done), "failed_count": len(failed), "done": done, **({"failed": failed} if failed else {})}
