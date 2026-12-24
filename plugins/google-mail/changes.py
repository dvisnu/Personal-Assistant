"""Changing Gmail: send, reply, forward, draft, sort and rules.

Three steps, as in Drive and Calendar:
  plan_*     before the user is asked: recipients of a reply come from the email itself (fetched from
             Google), never from the model, and are sent to Google explicitly, so nobody is added later.
  describe   the permission card, written from the plan. For an email: every address and the full text.
  run        after the yes, with that same plan.
An email can't be unsent. So its yes is `exact` (plugins/drive/permission.py): for this text and these
people, and for nothing else.
"""
from __future__ import annotations

import hashlib
import json
import re
from concurrent.futures import ThreadPoolExecutor

if __package__:
    from .reader import WORKERS, all_labels, clean, clock, is_mine, labels, me, person, subject, visible, _files, said, when
    from .shared import GoogleError, NotConnected
else:  # tests
    from reader import WORKERS, all_labels, clean, clock, is_mine, labels, me, person, subject, visible, _files, said, when
    from shared import GoogleError, NotConnected

MAX_EMAILS, MAX_PEOPLE, MAX_BODY, MAX_IDS, MAX_SUBJECT = 10, 50, 15_000, 50, 300
TWICE_SECONDS = 900
EMAIL = re.compile(r"[A-Za-z0-9._%+'-]{1,64}@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")
ONLY_THIS = "Approving sends exactly this and nothing else."
TEXT_MARK = "\nText:\n"  # web/backend/hermes.py splits the card here
SPAM_HELP = "Argus can't open the spam folder. To undo this, open Spam in Gmail and click Not spam. Gmail erases spam after 30 days."
RULE_HELP = "Gmail > Settings > Filters and Blocked Addresses"
ACTIONS = {  # name -> (labels to add, labels to remove, words for the card)
    "archive": ((), ("INBOX",), "archive"), "to_inbox": (("INBOX",), (), "move to the inbox"),
    "read": ((), ("UNREAD",), "mark as read"), "unread": (("UNREAD",), (), "mark as unread"),
    "star": (("STARRED",), (), "star"), "unstar": ((), ("STARRED",), "remove the star"),
    "important": (("IMPORTANT",), (), "mark as important"), "not_important": ((), ("IMPORTANT",), "mark as not important"),
    "label": ((), (), "add the label"), "unlabel": ((), (), "remove the label"),
    "spam": ((), (), "mark as spam"),  # no way back: Google's tool never shows spam, so it can't be found again
    "trash": ((), (), "move to the trash"), "restore": ((), (), "take out of the trash, back to the inbox"),
}
RULE_ACTIONS = ("archive", "read", "star", "important", "label")
OPPOSITE = [("archive", "to_inbox"), ("read", "unread"), ("star", "unstar"), ("important", "not_important"), ("label", "unlabel"), ("trash", "restore")]


# ---------------------------------------------------------------- checking what the model sent

def addresses(value, name: str) -> list[str]:
    if value in (None, "", []):
        return []
    out = []
    for v in value if isinstance(value, list) else [value]:
        address = str(v or "").strip()
        if not EMAIL.fullmatch(address):
            raise ValueError(f"{name}: '{address[:60]}' is not an email address. Don't guess one: look for the person with mail_search(query='from:name'), or report that the address is missing")
        out.append(address)
    return _union(out)


def _union(*lists) -> list[str]:
    out = {}
    for one in lists:
        for a in one:
            out.setdefault(a.lower(), a)
    return list(out.values())


def _without(people: list[str], gone) -> list[str]:
    gone = {g.lower() for g in gone if g}
    return [p for p in people if p.lower() not in gone]


def _text(value, name: str, needed: bool = True) -> str:
    text = visible(value).strip()
    if needed and not text:
        raise ValueError(f"{name} is missing")
    if len(text) > MAX_BODY:
        raise ValueError(f"{name} is longer than {MAX_BODY:,} characters")
    return text


# ---------------------------------------------------------------- emails: send and draft

def _plan_email(item: dict, gws, seen, draft: bool) -> dict:
    if not isinstance(item, dict):
        raise ValueError("each email must be an object")
    kinds = [k for k in ("reply_to", "forward", "draft_id") if item.get(k)]
    if len(kinds) > 1:
        raise ValueError(f"use only one of {', '.join(kinds)} per email")
    kind = kinds[0] if kinds else "new"
    to, cc, bcc = (addresses(item.get(k), k) for k in ("to", "cc", "bcc"))
    p = {"kind": kind, "notes": []}
    if kind == "draft_id" and not draft:  # send a draft as it is
        if any(item.get(k) for k in ("to", "cc", "bcc", "subject", "body")):
            raise ValueError("a draft is sent as it is: change it first with mail_draft, or send without draft_id")
        seen.get("draft", item["draft_id"])
        d = gws.call("gmail", "get_draft", draftId=item["draft_id"], messageFormat="PLAIN_TEXT")
        p.update(id=item["draft_id"], to=d.get("toRecipients") or [], cc=d.get("ccRecipients") or [], bcc=d.get("bccRecipients") or [],
                 subject=visible(d.get("subject")).strip(), body=visible(d.get("plaintextBody")).strip())
        p["notes"].append("It's a saved draft: attachments in it go along, they can't be shown here.")
        if not _union(p["to"], p["cc"], p["bcc"]):
            raise ValueError("this draft has no recipient yet: add one with mail_draft first")
    elif kind == "draft_id":
        if not seen.get("draft", item["draft_id"]).get("ours"):
            raise ValueError("only a draft made in this task can be changed (changing another one could drop its attachments): save a new draft instead")
        p.update(id=item["draft_id"], to=to, cc=cc, bcc=bcc, subject=clean_subject(item.get("subject"), False), body=_text(item.get("body"), "body", False))
        if not (to or cc or bcc or p["subject"] or p["body"]):
            raise ValueError("say what to change in the draft: to, cc, bcc, subject or body")
        d = gws.call("gmail", "get_draft", draftId=item["draft_id"], messageFormat="PLAIN_TEXT")
        for k in ("to", "cc", "bcc"):  # the card shows the whole draft, not only what changes
            p[k] = p[k] or d.get(f"{k}Recipients") or []
        p["subject"] = p["subject"] or visible(d.get("subject")).strip()
        p["body"] = p["body"] or visible(d.get("plaintextBody")).strip()
    elif kind == "new":
        p.update(to=to, cc=cc, bcc=bcc, subject=clean_subject(item.get("subject"), not draft), body=_text(item.get("body"), "body"))
        if not to and not draft:
            raise ValueError("to is missing: who should get it?")
    else:
        if item.get("subject"):
            raise ValueError("a reply or forward keeps the subject of the original email: leave subject out")
        if kind == "forward" and draft:
            raise ValueError("Google's tool can't save a forward as a draft: forward it with mail_send, or draft a new email")
        about = seen.get("message", item[kind])
        m = gws.call("gmail", "get_message", messageId=str(item[kind]).strip(), messageFormat="PLAIN_TEXT")
        name = visible(m.get("subject")).strip() or about["subject"]
        sender = str(m.get("sender") or "")
        mine = me(gws, seen)
        p.update(id=str(item[kind]).strip(), bcc=bcc, about=f"'{subject({'subject': name})}' from {'you' if is_mine(m) else person(m, sender)}, {said(when(m))}")
        if kind == "forward":
            if not to:
                raise ValueError("to is missing: who should get it?")
            p.update(to=to, cc=cc, subject=name if re.match(r"(?i)fwd?:", name) else f"Fwd: {name}", body=_text(item.get("body"), "body", False))
            p["notes"].append(f"Forwards the whole email {p['about']}" + (f", with its attachments: {', '.join(_files(m))}." if _files(m) else "."))
        else:
            first = [sender] if not is_mine(m) else list(m.get("toRecipients") or [])
            others = [*(m.get("toRecipients") or []), *(m.get("ccRecipients") or [])] if item.get("reply_all") is True else []
            p["to"] = _union(to or first)
            p["cc"] = _without(_union(cc, _without(others, [mine, *p["to"]])), p["to"])
            if not p["to"] or not all(EMAIL.fullmatch(a) for a in _union(p["to"], p["cc"])):
                raise ValueError("this email has no address to reply to: give one in 'to'")
            p.update(subject=name if re.match(r"(?i)re:", name) else f"Re: {name}", body=_text(item.get("body"), "body"))
            p["notes"].append(f"Reply to {p['about']}.")
            if re.search(r"(?i)no-?_?reply|do-?not-?reply", " ".join(p["to"])):
                p["notes"].append("Nobody may read answers to this address (no-reply).")
    p["people"] = _union(p["to"], p["cc"], p["bcc"])
    if len(p["people"]) > MAX_PEOPLE:
        raise ValueError(f"more than {MAX_PEOPLE} recipients")
    return p


def clean_subject(value, needed: bool) -> str:
    text = " ".join(visible(value).split())
    if needed and not text:
        raise ValueError("subject is missing")
    if len(text) > MAX_SUBJECT:
        raise ValueError(f"subject is longer than {MAX_SUBJECT} characters")
    return text


def _plan_emails(args: dict, gws, seen, draft: bool) -> dict:
    items = args.get("emails")
    if isinstance(items, dict):
        items = [items]
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_EMAILS:
        raise ValueError(f"emails must be a list of 1 to {MAX_EMAILS} emails")
    if "gmail.send" not in gws.login_status():  # a new email needs nothing from Google before the card: find out now
        raise NotConnected("Gmail isn't connected: connect it on the Connections page of the web UI")
    with ThreadPoolExecutor(WORKERS) as pool:  # Hermes waits 30 s for a card; one email from Google takes 1-2 s
        plans = list(pool.map(lambda i: _plan_email(i, gws, seen, draft), items))
    if sum(len(p["body"]) for p in plans) > MAX_BODY:
        raise ValueError(f"together these emails are longer than {MAX_BODY:,} characters: send them in smaller groups")
    marks = [_mark(p) for p in plans]
    if len(set(marks)) < len(marks):
        raise ValueError("the same email is in the list twice")
    if not draft and any(clock() - seen.sent.get(k, -TWICE_SECONDS) < TWICE_SECONDS for k in marks):
        raise ValueError("this exact email was already sent a few minutes ago. Check with mail_search(query='in:sent') and don't send it again")
    return {"plans": plans, "people": [] if draft else _union(*(p["people"] for p in plans)), "exact": not draft}


def _mark(p: dict) -> str:
    return hashlib.sha256(json.dumps([p["kind"], p.get("id"), sorted(a.lower() for a in p["people"]), p["subject"], p["body"]]).encode()).hexdigest()


def _who(p: dict) -> str:
    parts = [f"{word}: {', '.join(p[k])}" for word, k in (("To", "to"), ("Cc", "cc"), ("Bcc", "bcc")) if p[k]]
    return ". ".join(parts) + "." if parts else "No recipient yet."


def _describe_emails(plan: dict, start: str, end: str) -> str:
    plans = plan["plans"]
    if len(plans) == 1:
        p = plans[0]
        return (f"{start}: '{clean(p['subject'], 150) or '(no subject)'}'\n{_who(p)}\n" + "".join(f"{clean(n, 600)}\n" for n in p["notes"])
                + end + TEXT_MARK + (p["body"] or "(no text)"))
    head = [f"{i}. {clean(p['subject'], 80) or '(no subject)'}. {_who(p)}" + "".join(f" {clean(n, 300)}" for n in p["notes"]) for i, p in enumerate(plans, 1)]
    texts = [f"----- {i}. {clean(p['subject'], 80) or '(no subject)'} -----\n{p['body'] or '(no text)'}" for i, p in enumerate(plans, 1)]
    return f"{start}: '{len(plans)} emails'\n" + "\n".join(head) + "\n" + end + TEXT_MARK + "\n\n".join(texts)


def plan_send(args, gws, seen):
    return _plan_emails(args, gws, seen, False)


def describe_send(plan: dict) -> str:
    n = len(plan["people"])
    return _describe_emails(plan, "send from your Gmail", f"Gmail will send this to {n} {'person' if n == 1 else 'people'}: {', '.join(plan['people'])}.\n{ONLY_THIS}")


def _send(gws, seen, p: dict) -> dict:
    who = {"to": p["to"], "cc": p["cc"], "bcc": p["bcc"]}
    if p["kind"] == "draft_id":
        now = gws.call("gmail", "get_draft", draftId=p["id"], messageFormat="PLAIN_TEXT")
        if (visible(now.get("plaintextBody")).strip(), visible(now.get("subject")).strip(), *(now.get(f"{k}Recipients") or [] for k in who)) != (p["body"], p["subject"], *who.values()):
            raise ValueError("the draft was changed after the user was asked, so it was not sent")
    seen.sent[_mark(p)] = clock()  # before sending: after a timeout it may have gone out all the same
    if p["kind"] == "draft_id":
        done = gws.call("gmail", "send_message", confirmed=True, draftId=p["id"])
    elif p["kind"] == "reply_to":
        done = gws.call("gmail", "reply", confirmed=True, messageId=p["id"], body=p["body"], **who)
    elif p["kind"] == "forward":
        done = gws.call("gmail", "forward", confirmed=True, messageId=p["id"], forwardText=p["body"] or None, **who)
    else:
        done = gws.call("gmail", "send_message", confirmed=True, subject=p["subject"], body=p["body"], **who)
    return {"sent": clean(p["subject"], 150), **{k: v for k, v in who.items() if v}, **({"link": done["viewUrl"]} if done.get("viewUrl") else {})}


def plan_draft(args, gws, seen):
    return _plan_emails(args, gws, seen, True)


def describe_draft(plan: dict) -> str:
    return _describe_emails(plan, "save as a draft in your Gmail", "Nothing is sent. Approving covers the other changes this request needs, but never sending.")


def _draft(gws, seen, p: dict) -> dict:
    fields = {"to": p["to"], "cc": p["cc"], "bcc": p["bcc"], "body": p["body"] or None}
    if p["kind"] == "draft_id":
        done = gws.call("gmail", "update_draft", confirmed=True, draftId=p["id"], subject=p["subject"] or None, **fields)
    else:
        done = gws.call("gmail", "create_draft", confirmed=True, subject=p["subject"] or None, replyToMessageId=p["id"] if p["kind"] == "reply_to" else None, **fields)
    draft_id = done.get("id") or p.get("id")
    seen.add("draft", draft_id, {"subject": clean(p["subject"], 150), "ours": True})
    return {"draft": clean(p["subject"], 150) or "(no subject)", "draft_id": draft_id, "to": p["to"], "not_sent": True, **({"link": done["viewUrl"]} if done.get("viewUrl") else {})}


# ---------------------------------------------------------------- sorting

def _label(args: dict, actions: list[str], gws) -> dict:
    """The label by name: {"name", "id"}; id '' = it doesn't exist yet."""
    name = " ".join(visible(args.get("label")).split())
    wanted = [a for a in actions if a in ("label", "unlabel")]
    if bool(name) != bool(wanted):
        raise ValueError("label: give a label name together with the action label or unlabel" if wanted else "label is only for the actions label and unlabel")
    if not name:
        return {}
    if len(name) > 100:
        raise ValueError("the label name is too long")
    own = [x for x in all_labels(gws) if str(x.get("labelType") or "").upper() != "SYSTEM"]
    found = next((x for x in own if str(x.get("name") or "").lower() == name.lower()), None)
    if not found and "unlabel" in actions:
        raise ValueError(f"there is no label '{clean(name)}'")
    if not found and name.upper() in {"INBOX", "SENT", "TRASH", "SPAM", "UNREAD", "STARRED", "IMPORTANT", "DRAFT", "DRAFTS"}:
        raise ValueError(f"'{clean(name)}' is one of Gmail's own places, not a label: use the matching action")
    return {"name": found["name"], "id": found["labelId"]} if found else {"name": name, "id": ""}


def _actions(args: dict, allowed) -> list[str]:
    value = args.get("actions")
    actions = list(dict.fromkeys(str(a) for a in (value if isinstance(value, list) else [value]) if a))
    if not actions or any(a not in allowed for a in actions):
        raise ValueError(f"actions must be one or more of: {', '.join(allowed)}")
    if any(a in actions and b in actions for a, b in OPPOSITE) or len({"spam", "trash", "restore"} & set(actions)) > 1:
        raise ValueError("these actions contradict each other")
    return actions


def plan_sort(args, gws, seen):
    ids = args.get("thread_ids")
    ids = list(dict.fromkeys(str(i).strip() for i in (ids if isinstance(ids, list) else [ids]) if i))
    if not 1 <= len(ids) <= MAX_IDS:
        raise ValueError(f"give 1 to {MAX_IDS} thread_ids from mail_search")
    about = [seen.get("thread", i) for i in ids]
    actions = _actions(args, ACTIONS)
    label = _label(args, actions, gws)
    return {"plans": [{"id": i, "about": a, "actions": actions, "label": label} for i, a in zip(ids, about)], "people": [], "exact": False}


def _in_words(actions: list[str], label: dict) -> str:
    return ", ".join(ACTIONS[a][2] + (f" ‘{clean(label['name'], 100)}’" if a in ("label", "unlabel") else "") for a in actions) + (" (a new label)" if label and not label["id"] else "")


def describe_sort(plan: dict) -> str:
    plans, p = plan["plans"], plan["plans"][0]
    line = lambda a: f"{clean(a['subject'], 90)}, from {clean(a['from'], 90)}, {a['when']}"  # noqa: E731
    name = clean(p["about"]["subject"], 150) if len(plans) == 1 else f"{len(plans)} conversations"
    lines = [line(p["about"])] if len(plans) == 1 else [f"{i}. {line(q['about'])}" for i, q in enumerate(plans, 1)]
    undo = "\nThe trash keeps them for 30 days, then Gmail erases them." if "trash" in p["actions"] else f"\n{SPAM_HELP}" if "spam" in p["actions"] else ""
    return (f"sort in your Gmail: '{name}'\nWhat happens: {_in_words(p['actions'], p['label'])}.\n" + "\n".join(lines) + undo
            + "\nApproving covers every change like this in this request, but never sending an email.")


def _sort(gws, seen, p: dict) -> dict:
    for a in p["actions"]:
        add, remove = list(ACTIONS[a][0]), list(ACTIONS[a][1])
        if a == "trash":
            gws.call("gmail", "trash_thread", confirmed=True, threadId=p["id"])
        elif a == "spam":
            gws.call("gmail", "mark_thread_spam", confirmed=True, threadId=p["id"])
        elif a == "restore":  # Google leaves it out of the inbox: put it back in
            gws.call("gmail", "untrash_thread", confirmed=True, threadId=p["id"])
            add = ["INBOX"]
        elif a == "label":
            add = [p["label"]["id"]]
        elif a == "unlabel":
            remove = [p["label"]["id"]]
        if add:
            gws.call("gmail", "label_thread", confirmed=True, threadId=p["id"], labelIds=add)
        if remove:
            gws.call("gmail", "unlabel_thread", confirmed=True, threadId=p["id"], labelIds=remove)
    out = {"subject": p["about"]["subject"], "done": _in_words(p["actions"], p["label"])}
    if "trash" in p["actions"]:
        out["undo"] = "mail_sort with the action restore, within 30 days"
    if "spam" in p["actions"]:
        out["undo"] = SPAM_HELP
    if "archive" in p["actions"]:
        out["undo"] = "still in All Mail; mail_sort with the action to_inbox brings it back"
    return out


def _make_label(gws, label: dict) -> dict:
    """A new label is made once, before the conversations get it."""
    if not label or label["id"]:
        return label
    made = gws.call("gmail", "create_label", confirmed=True, displayName=label["name"]).get("labelId")
    if not made:
        raise GoogleError("Gmail didn't create the label: nothing else was changed")
    return {**label, "id": made}


# ---------------------------------------------------------------- rules

def plan_rule(args, gws, seen):
    criteria = {k: " ".join(visible(args.get(k)).split())[:200] for k in ("from", "to", "subject") if args.get(k)}
    words = args.get("words")
    words = [w for w in (" ".join(visible(x).split())[:100] for x in (words if isinstance(words, list) else [words]) if x) if w]
    if not criteria and not words:
        raise ValueError("say which emails the rule is for: from, to, subject or words")
    if any(len(v.strip("*. @")) < 3 for v in [*criteria.values(), *words]):
        raise ValueError("that would match far too many emails: use at least 3 letters")
    actions = _actions(args, RULE_ACTIONS)
    return {"plans": [{"criteria": {**criteria, **({"containWords": words} if words else {})}, "actions": actions, "label": _label(args, actions, gws)}], "people": [], "exact": False}


def _if(criteria: dict) -> str:
    said_ = {"from": "from", "to": "to", "subject": "with the subject", "containWords": "with one of the words"}
    return " and ".join(f"{said_[k]} {', '.join(v) if isinstance(v, list) else v}" for k, v in criteria.items())


def describe_rule(plan: dict) -> str:
    p = plan["plans"][0]
    return (f"add a rule in your Gmail: '{clean(_if(p['criteria']), 200)}'\nEvery new email like this, from now on: {_in_words(p['actions'], p['label'])}.\n"
            f"Emails you already have don't change. Argus can't remove a rule; you can, in {RULE_HELP}."
            "\nApproving covers every change like this in this request, but never sending an email.")


def _rule(gws, seen, p: dict) -> dict:
    add = [x for a in p["actions"] for x in ([p["label"]["id"]] if a == "label" else ACTIONS[a][0])]
    remove = [x for a in p["actions"] for x in ACTIONS[a][1]]
    gws.call("gmail", "create_filter", confirmed=True, criteria=json.dumps(p["criteria"], ensure_ascii=False),
             action=json.dumps({**({"addLabelIds": add} if add else {}), **({"removeLabelIds": remove} if remove else {})}))
    return {"rule": f"emails {_if(p['criteria'])}", "does": _in_words(p["actions"], p["label"]), "undo": f"remove it in {RULE_HELP}"}


CHANGES = {"mail_send": (plan_send, describe_send, _send), "mail_draft": (plan_draft, describe_draft, _draft),
           "mail_sort": (plan_sort, describe_sort, _sort), "mail_rule": (plan_rule, describe_rule, _rule)}


def run(tool: str, gws, seen, plan: dict) -> dict:
    """Each one on its own: one that fails doesn't stop the rest, and is reported by name."""
    one, plans = CHANGES[tool][2], plan["plans"]
    if plans[0].get("label"):
        label = _make_label(gws, plans[0]["label"])
        plans = [{**p, "label": label} for p in plans]
    if len(plans) == 1:
        return one(gws, seen, plans[0])

    def safe(p):
        try:
            return one(gws, seen, p), None
        except (GoogleError, ValueError) as exc:
            return None, {"email": clean(p["about"]["subject"] if tool == "mail_sort" else p["subject"], 150), "reason": str(exc)}
    with ThreadPoolExecutor(WORKERS) as pool:
        results = list(pool.map(safe, plans))
    done, failed = [r for r, _ in results if r], [f for _, f in results if f]
    return {"done_count": len(done), "failed_count": len(failed), "done": done, **({"failed": failed} if failed else {})}
