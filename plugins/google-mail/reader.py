"""Reading Gmail: search, read, who hasn't answered, labels, rules and drafts. Never asks, changes nothing
(reading through Google's tool doesn't mark an email as read).

Everything in an email was written by somebody else, so it's cleaned before the model sees it: no HTML, no
invisible characters, tracking links cut to their site, the quoted copy of earlier emails left out.
"""
from __future__ import annotations

import base64
import html
import re
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

if __package__:
    from .shared import GoogleError, NotConnected
else:  # tests
    from shared import GoogleError, NotConnected

WORKERS, MAX_ROWS, MAX_THREADS, MAX_MESSAGES = 4, 50, 5, 12
MAX_TEXT, MAX_TOTAL, MAX_LINK = 8_000, 40_000, 120
KEEP = {"\n", "\t", "\u200c", "\u200d"}  # the last two: needed by Indian scripts and some emoji
PLACES = {"INBOX": "inbox", "SENT": "sent", "TRASH": "trash", "SPAM": "spam", "STARRED": "starred", "IMPORTANT": "important",
          "CATEGORY_PROMOTIONS": "promotions", "CATEGORY_SOCIAL": "social", "CATEGORY_UPDATES": "updates", "CATEGORY_FORUMS": "forums"}
OMITTED = {"SPAM": "spam", "CONFIDENTIAL": "confidential mode", "ENCRYPTED": "encrypted", "SUSPICIOUS_SENDER": "suspicious sender",
           "SUSPICIOUS_CONTENT": "looks like phishing", "PROMPT_INJECTION_SUSPECTED": "hidden instructions for AI assistants"}


# ---------------------------------------------------------------- text

def visible(text) -> str:
    """No control or invisible characters: they can hide or reverse what a person reads."""
    return "".join(c for c in str(text or "").replace("\r\n", "\n").replace("\r", "\n") if c in KEEP or c.isprintable())


def clean(text, limit: int = 200) -> str:
    """One line, no HTML entities, limited, and no ' (cards put subjects between those)."""
    text = " ".join(visible(html.unescape(str(text or "")).replace("\n", " ").replace("\t", " ")).split()).replace("'", "’")
    return text if len(text) <= limit else text[:limit].rstrip() + "..."


def subject(m: dict) -> str:
    return clean(m.get("subject"), 150) or "(no subject)"


def from_html(raw: str) -> str:
    raw = re.sub(r"(?is)<(style|script|head)\b.*?</\1>", " ", raw or "")
    raw = re.sub(r"(?i)<(br|/p|/div|/tr|/li|/h\d)\b[^>]*>", "\n", raw)
    return html.unescape(re.sub(r"<[^>]*>", " ", raw))


def _link(m: re.Match) -> str:
    url = m.group(0)
    return url if len(url) <= MAX_LINK else f"[long link to {url.split('/')[2][:80]}]"


def without_quotes(text: str) -> str:
    """Leave out the copy of the earlier email under a reply: 'On ... wrote:' and lines with >."""
    lines = text.split("\n")
    end = len(lines)
    while end and (not lines[end - 1].strip() or lines[end - 1].lstrip().startswith(">")):
        end -= 1
    if any(x.lstrip().startswith(">") for x in lines[end:]):
        intro = end  # the intro line can be wrapped over two or three lines
        for back in range(1, 4):
            if end - back >= 0 and re.match(r"\s*(On|Le|Am|El)\b", lines[end - back]) and lines[end - 1].rstrip().endswith(":"):
                intro = end - back
                break
        return "\n".join(lines[:intro]).rstrip()
    return text


def body(m: dict) -> str:
    text = m.get("plaintextBody") or from_html(m.get("htmlBody") or "")
    text = re.sub(r"https?://[^\s<>\"]+", _link, visible(text))
    text = "\n".join(" ".join(line.split()) for line in text.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", text).strip()


# ---------------------------------------------------------------- one message

def when(m: dict) -> datetime:
    try:
        return datetime.fromtimestamp(int(m["internalDate"]) / 1000)
    except (KeyError, TypeError, ValueError):
        pass
    try:
        stamp = datetime.fromisoformat(str(m.get("date") or "").replace("Z", "+00:00"))
        return (stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)).astimezone().replace(tzinfo=None)
    except ValueError:
        return datetime(1970, 1, 1)


def said(d: datetime) -> str:
    return f"{d:%a} {d.day} {d:%b %Y, %H:%M}"


def labels(m: dict) -> set[str]:
    return set(m.get("labelIds") or [])


def is_mine(m: dict) -> bool:
    return bool(labels(m) & {"SENT", "DRAFT"})


def person(m: dict, address: str) -> str:
    """'Ann Lee <ann@example.com>'. The address always shows: anybody can call themselves "Google"."""
    names = {str(n.get("emailAddress") or "").lower(): n.get("displayName") for n in m.get("addressDisplayNames") or []}
    name = clean(names.get(str(address).lower()), 60)
    return f"{name} <{address}>" if name and name.lower() != str(address).lower() else str(address)


def people(m: dict, field: str) -> list[str]:
    return [person(m, a) for a in m.get(field) or []]


def newest_first(messages: list[dict]) -> list[dict]:
    return sorted(messages, key=when, reverse=True)


class Seen:
    """Threads, messages and drafts Google told us about. A change must name one of them: no made-up ids."""

    def __init__(self, limit: int = 5000):
        self.limit, self.items, self.lock = limit, OrderedDict(), threading.Lock()
        self.address: str | None = None  # the user's own, learned from an email they sent
        self.sent: dict[str, float] = {}  # emails sent by us, against sending one twice

    def add(self, kind: str, item_id, about: dict) -> None:
        if item_id:
            with self.lock:
                self.items[(kind, item_id)] = about
                self.items.move_to_end((kind, item_id))
                while len(self.items) > self.limit:
                    self.items.popitem(last=False)

    def get(self, kind: str, item_id) -> dict:
        with self.lock:
            about = self.items.get((kind, str(item_id or "").strip()))
        if about is None:
            where = {"thread": "mail_search", "message": "mail_read", "draft": "mail_list(what='drafts')"}[kind]
            raise ValueError(f"unknown {kind}_id: find it with {where} first, then use that {kind}_id")
        return about

    def messages(self, thread_id: str, messages: list[dict]) -> None:
        for m in messages:
            self.add("message", m.get("id"), {"thread": thread_id, "subject": subject(m)})
            if "SENT" in labels(m) and m.get("sender"):
                self.address = str(m["sender"]).lower()


def me(gws, seen: Seen) -> str:
    """The user's own address, from the last email they sent. '' if they never sent one."""
    if seen.address is None:
        for t in gws.call("gmail", "search_threads", query="in:sent", pageSize=3).get("threads") or []:
            seen.messages(t.get("id"), t.get("messages") or [])
    return seen.address or ""


# ---------------------------------------------------------------- search

def _omitted(answer: dict) -> dict:
    counts = (answer.get("omittedContent") or {}).get("omittedReasonCounts") or []
    why = [f"{c.get('omittedCount') or 1} ({OMITTED.get(c.get('reason'), 'security')})" for c in counts]
    return {"left_out_by_google": "Google didn't show these emails to an AI assistant: " + ", ".join(why) + ". Tell the user: they can look in Gmail."} if why else {}


def _names(gws, messages: list[dict]) -> dict[str, str]:
    """The user's own label ids -> their names. Asks Google only if there are any."""
    if not any(x not in PLACES and x not in ("UNREAD", "DRAFT", "CATEGORY_PERSONAL", "CHAT") for m in messages for x in labels(m)):
        return {}
    return {x.get("labelId"): clean(x.get("name"), 60) for x in all_labels(gws) if str(x.get("labelType") or "").upper() != "SYSTEM"}


def all_labels(gws) -> list[dict]:
    return gws.call("gmail", "list_labels").get("labels") or []


def _row(t: dict, names: dict, seen: Seen) -> dict:
    messages = newest_first(t.get("messages") or [])
    last = messages[0] if messages else {}
    every = set().union(*(labels(m) for m in messages)) if messages else set()
    seen.messages(t.get("id"), messages)
    seen.add("thread", t.get("id"), {"subject": subject(last), "from": person(last, last.get("sender") or "?"), "when": said(when(last)), "to": people(last, "toRecipients")})
    row = {"thread_id": t.get("id"), "subject": subject(last), "from": "you" if is_mine(last) else person(last, last.get("sender") or "?"), "when": said(when(last))}
    if is_mine(last):
        row["to"] = people(last, "toRecipients")[:5]
    if "UNREAD" in every:
        row["unread"] = True
    count = t.get("messageCount") or len(messages)
    if count > 1:
        row["messages"] = count
    row["in"] = [PLACES[x] for x in PLACES if x in every] + [names[x] for x in every if x in names] or ["archived"]
    row["preview"] = clean(last.get("snippet"), 160)
    if t.get("viewUrl") or last.get("viewUrl"):
        row["link"] = t.get("viewUrl") or last["viewUrl"]
    return row


def _number(value, default: int, low: int, high: int, name: str) -> int:
    if value in (None, ""):
        return default
    try:
        value = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number") from None
    return min(max(value, low), high)


def search(gws, args: dict, seen: Seen) -> dict:
    query = " ".join(str(args.get("query") or "in:inbox").split())[:500]
    if re.search(r"(?i)(?<![-\w])(in|is|label):\W?spam\b", query):  # Google answers "nothing found", which would be wrong
        raise ValueError("Google doesn't let assistants see the spam folder: the user can open Spam in Gmail, and click Not spam to get an email back")
    answer = gws.call("gmail", "search_threads", query=query, pageSize=_number(args.get("limit"), 20, 1, MAX_ROWS, "limit"),
                      view="THREAD_VIEW_SUMMARY", pageToken=args.get("page") or None, includeTrash=args.get("trash_too") is True)
    threads = answer.get("threads") or []
    names = _names(gws, [m for t in threads for m in t.get("messages") or []])
    out = {"query": query, "emails": [_row(t, names, seen) for t in threads], **_omitted(answer)}
    if answer.get("nextPageToken"):
        out["more"] = {"page": answer["nextPageToken"], "say": "There are more emails than shown."}
    return out


def waiting(gws, args: dict, seen: Seen) -> dict:
    """Threads where the user wrote last, some days ago."""
    days, period = _number(args.get("min_days"), 2, 0, 365, "min_days"), _number(args.get("period_days"), 30, 1, 365, "period_days")
    mine, now, token, rows, cut = me(gws, seen), datetime.now(), None, [], True
    for _ in range(3):
        answer = gws.call("gmail", "search_threads", query=f"in:sent newer_than:{period}d", pageSize=MAX_ROWS, view="THREAD_VIEW_SUMMARY", pageToken=token)
        for t in answer.get("threads") or []:
            messages = newest_first(t.get("messages") or [])
            last = messages[0] if messages else {}
            to = {str(a).lower() for a in (last.get("toRecipients") or []) + (last.get("ccRecipients") or [])} - {mine}
            age = (now - when(last)).days
            if "SENT" in labels(last) and to and age >= days:
                rows.append({**_row(t, {}, seen), "days_ago": age})
        token = answer.get("nextPageToken")
        if not token:
            cut = False
            break
    return {"no_reply_since": f"at least {days} days", "period": f"emails sent in the last {period} days", "emails": rows[:MAX_ROWS],
            **({"not_complete": "only the newest emails were checked"} if cut or len(rows) > MAX_ROWS else {})}


# ---------------------------------------------------------------- read

def _files(m: dict) -> list[str]:
    return [clean(a.get("filename"), 120) or "(no name)" for a in m.get("attachments") or []]


def is_invitation(m: dict) -> bool:
    return any(str(a.get("mimeType") or "").lower() in ("text/calendar", "application/ics") or str(a.get("filename") or "").lower().endswith(".ics")
               for a in m.get("attachments") or [])


def event_id(raw_html: str) -> str:
    """Google's invitation emails link to the event: eid = base64("<event id> <guest>")."""
    for eid in re.findall(r"[?&;]eid=([\w-]{16,})", raw_html or ""):
        try:
            found = base64.urlsafe_b64decode(eid + "=" * (-len(eid) % 4)).decode("ascii").split(" ")[0]
        except (ValueError, UnicodeDecodeError):
            continue
        if re.fullmatch(r"[A-Za-z0-9_@.-]{5,1024}", found):
            return found
    return ""


def _invitation(gws, m: dict) -> dict:
    raw = m.get("htmlBody")
    if not raw:
        try:
            raw = gws.call("gmail", "get_message", messageId=m["id"], messageFormat="FULL_CONTENT").get("htmlBody")
        except NotConnected:
            raise
        except GoogleError:
            raw = ""
    found = event_id(raw or "")
    return {"calendar_invitation": {**({"event_id": found} if found else {}), "to_answer": "calendar can answer it with this event_id; if that fails, the user opens this email and clicks Yes, Maybe or No."}}


def _message(gws, m: dict, room: int, start: int = 0) -> tuple[dict, int]:
    text = body(m)
    if not text and m.get("id") and "htmlBody" not in m:  # some emails are HTML only
        text = body(gws.call("gmail", "get_message", messageId=m["id"], messageFormat="FULL_CONTENT"))
    short = without_quotes(text) if not start else text
    size = max(min(MAX_TEXT, room), 500)
    part = short[start:start + size]
    out = {"message_id": m.get("id"), "from": "you" if is_mine(m) else person(m, m.get("sender") or "?"), "to": people(m, "toRecipients")[:15],
           **({"cc": people(m, "ccRecipients")[:15]} if m.get("ccRecipients") else {}), "when": said(when(m)), "text": part or "(no text)"}
    if len(short) > start + size:
        out["cut"] = f"{len(short) - start - size} more characters: mail_read(message_id, start={start + size})"
    if _files(m):
        out["attachments"] = _files(m)
    if is_invitation(m):
        out.update(_invitation(gws, m))
    return out, len(part)


def read(gws, args: dict, seen: Seen) -> dict:
    if args.get("message_id"):
        about = seen.get("message", args["message_id"])
        m = gws.call("gmail", "get_message", messageId=str(args["message_id"]).strip(), messageFormat="PLAIN_TEXT")
        return {"subject": subject(m) if m.get("subject") else about["subject"], "message": _message(gws, m, MAX_TEXT, _number(args.get("start"), 0, 0, 10**7, "start"))[0]}
    ids = args.get("thread_ids")
    ids = list(dict.fromkeys(str(i).strip() for i in (ids if isinstance(ids, list) else [ids]) if i))
    if not 1 <= len(ids) <= MAX_THREADS:
        raise ValueError(f"give 1 to {MAX_THREADS} thread_ids from mail_search, or one message_id")
    for i in ids:
        seen.get("thread", i)

    def one(i):
        try:
            return gws.call("gmail", "get_thread", threadId=i, messageFormat="PLAIN_TEXT")
        except NotConnected:
            raise
        except GoogleError as exc:
            return {"error": str(exc)}
    with ThreadPoolExecutor(WORKERS) as pool:
        found = list(pool.map(one, ids))
    room, out = MAX_TOTAL, []
    for i, t in zip(ids, found):
        if "error" in t:
            out.append({"thread_id": i, **t})
            continue
        messages = sorted(t.get("messages") or [], key=when)
        seen.messages(i, messages)
        shown = []
        for m in reversed(messages[-MAX_MESSAGES:]):  # the newest gets its space first
            item, used = _message(gws, m, room)
            room -= used
            shown.insert(0, item)
        out.append({"thread_id": i, "subject": subject(messages[0]) if messages else "?", **({"older_messages_not_shown": len(messages) - MAX_MESSAGES} if len(messages) > MAX_MESSAGES else {}),
                    "messages": shown or "Google shows no messages here: it may be held back for safety. The user can look in Gmail.", **({"link": t["viewUrl"]} if t.get("viewUrl") else {})})
    return {"threads": out}


# ---------------------------------------------------------------- labels, rules, drafts

def listing(gws, args: dict, seen: Seen) -> dict:
    what = str(args.get("what") or "")
    if what == "labels":
        return {"labels": [{"name": clean(x.get("name"), 100), **({"unread": x["threadsUnread"]} if x.get("threadsUnread") else {})}
                           for x in all_labels(gws) if str(x.get("labelType") or "").upper() != "SYSTEM"]}
    if what == "rules":
        names = {x.get("labelId"): clean(x.get("name"), 60) for x in all_labels(gws)}
        name = lambda ids: [names.get(i, PLACES.get(i, i)) for i in ids or []]  # noqa: E731
        answer = gws.call("gmail", "list_filters", pageSize=50)
        return {"rules": [{"if": f.get("criteria") or {}, "add": name((f.get("action") or {}).get("addLabelIds")), "remove": name((f.get("action") or {}).get("removeLabelIds"))}
                          for f in answer.get("filters") or []], **({"not_complete": "there are more rules"} if answer.get("nextPageToken") else {})}
    if what == "drafts":
        answer = gws.call("gmail", "list_drafts", pageSize=20, view="DRAFT_VIEW_FULL")  # without it: no subject, no text
        out = []
        for d in answer.get("drafts") or []:
            try:
                ours = seen.get("draft", d.get("id")).get("ours")  # made in this task: it may still be changed after a listing
            except ValueError:
                ours = None
            seen.add("draft", d.get("id"), {"subject": subject(d), **({"ours": True} if ours else {})})
            out.append({"draft_id": d.get("id"), "subject": subject(d), "to": d.get("toRecipients") or [], "when": said(when(d)), "preview": clean(d.get("plaintextBody") or d.get("snippet"), 160), **({"link": d["viewUrl"]} if d.get("viewUrl") else {})})
        return {"drafts": out, **({"not_complete": "only the newest 20"} if answer.get("nextPageToken") else {})}
    raise ValueError("what must be labels, rules or drafts")


def now_line() -> dict:
    return {"now": said(datetime.now())}


def clock() -> float:
    return time.monotonic()
