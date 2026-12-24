"""What is worth knowing about your money, found by plain rules. Reads only, no AI, no network.

facts() returns findings, the most useful first. Each one is complete by itself: a title, a sentence, the numbers it
comes from (`rows`), and what a button could do about it (`act`). The Finance page lets an AI choose among them and
word them better (web/backend/finance_ai.py), but an AI never works out a number: without one, these are shown as they are.
"""
from __future__ import annotations

from datetime import date, timedelta

if __package__:
    from . import money, reports
    from .book import NEEDS, WHOLE, Book
else:  # tests
    import money
    import reports
    from book import NEEDS, WHOLE, Book

DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
SMALL = 5  # so many times the same thing in a month is a habit
COMES_BACK = set("rent emi hostel maintenance netflix spotify prime hotstar broadband wifi internet recharge insurance tuition electricity electric gym subscription premium maid cook".split())


def comes_back(what: str) -> bool:
    """Something people usually pay again and again."""
    return bool(COMES_BACK & set(money.words(what).split()))


def month_name(m: str, year: bool = False) -> str:
    return MONTHS[int(m[5:]) - 1] + (f" {m[:4]}" if year else "")


def day_name(d: str) -> str:
    day = date.fromisoformat(d)
    return f"{DAYS[day.weekday()][:3]} {day.day} {month_name(d[:7])[:3]}"


def _fact(key: str, title: str, text: str, rows=(), act=None, tone: str = "info") -> dict:
    return {"id": key, "title": title, "text": text, "rows": [list(r) for r in rows], "act": act, "tone": tone}


def _join(names: list[str]) -> str:
    return " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)


def round_step(book: Book, minor: int) -> int:
    """Down to a number a person would say: 3,482 -> 3,400."""
    unit = 10 ** money.decimals(book.currency())
    step = unit * (1000 if minor >= 20_000 * unit else 100 if minor >= 1000 * unit else 10 if minor >= 100 * unit else 1)
    return minor // step * step


# ---------------------------------------------------------------- the rules, one by one

def _left_over(book: Book, o: dict) -> list[dict]:
    left = o["leftover"]
    if not left["total"]:
        return []
    kept = [m for m in left["months"] if m["kept"]]
    first, last = (month_name(kept[0]["month"]), month_name(kept[-1]["month"])) if kept and not left["had"] else ("earlier months", "earlier months")
    title = f"{book.show(left['total'])} is left over from {first}" + (f" to {last}" if last != first else "")
    rows = ([("What you had before", left["had"])] if left["had"] else []) + [(month_name(m["month"]), m["kept"]) for m in kept]
    goal = next((g for g in o["goals"] if g["missing"]), None)
    if not goal:
        return [_fact(f"leftover:{o['month']}", title, "You didn't spend it, and it isn't in a goal. A goal gives it a job.", rows, {"label": "Make a goal", "open": "goal"})]
    put, text = min(left["total"], goal["missing"]), "You didn't spend it, and it isn't in a goal."
    if put == goal["missing"]:
        text += f" It's enough to finish {goal['name']}."
    elif goal["monthly"] and goal["reached"]:
        rest = goal["missing"] - put
        there = money.shift(o["month"], -(-(rest - min(rest, goal["to_put"])) // goal["monthly"]))
        if there < goal["reached"]:
            text += f" In {goal['name']}, you'd be there in {month_name(there, True)} instead of {month_name(goal['reached'], True)}."
    return [_fact(f"leftover:{o['month']}", title, text, rows, {"label": f"Put {book.show(put)} into {goal['name']}", "action": "leftover", "body": {"id": goal["id"]}})]


def _hollow(book: Book, o: dict) -> list[dict]:
    """The goals hold money that was really spent."""
    short, rich = o["leftover"]["short"], max(o["goals"], key=lambda g: g["saved"], default=None)
    if not short or not rich or not rich["saved"]:
        return []
    take = min(short, rich["saved"])
    return [_fact(f"hollow:{o['month']}:{short}", f"{book.show(short)} of your savings is already spent", "Earlier months used more than came in, so your goals show more than you can really have.", [(month_name(m["month"], True), m["kept"]) for m in o["leftover"]["months"] if m["kept"]],
                  {"label": f"Take {book.show(take)} out of {rich['name']}", "action": "leftover-cover", "body": {"id": rich["id"]}}, "warn")]


def _short(book: Book, o: dict) -> list[dict]:
    p, safe = o["pots"], o["safe"]
    if not p["from"] or not safe:
        return []
    rows = [("Comes in" if p["from"] == "income" else "To spend", p["comes_in"]), ("Spent", p["spent"]), ("Bills to come", p["bills"]), ("Put aside", p["savings"]), ("Left", p["left"])]
    if p["left"] < 0:
        return [_fact(f"short:{o['month']}", f"You're {book.show(-p['left'])} over for this month", "The bills still to come and what you put aside are already taken off.", rows, {"label": "Look at the plan", "go": "plan"}, "bad")]
    if p["left_at_end"] is not None and p["left_at_end"] < 0:
        return [_fact(f"pace:{o['month']}", f"At this pace you'd be {book.show(-p['left_at_end'])} short at the end of the month",
                      f"{book.show(money.whole(safe['per_day'], book.currency()))} a day for the {safe['days_left']} days left keeps you inside it.", rows, {"label": "Look at the plan", "go": "plan"}, "warn")]
    return []


def _limits(book: Book, o: dict) -> list[dict]:
    """A limit that is over or nearly used, and another one that has room."""
    if not o["current"]:
        return []
    due = {}
    for d in o["due"]:
        if d["kind"] == "expense" and d["due"][:7] <= o["month"] and not d.get("maybe"):  # maybe: the page still asks if it's already paid
            due[d["category"]] = due.get(d["category"], 0) + d["amount"]
    lines = [{**c, "limit": c["limit"] + c.get("extra", 0), "set": c["limit"], "room": c["left"] - due.get(c["category"], 0)} for c in o["categories"] if c["limit"]]
    plain, out = lambda minor: money.plain(minor, book.currency()), []
    for c in sorted(lines, key=lambda c: c["room"] * 100 // c["limit"]):
        if c["room"] * 5 > c["limit"] or c["room"] == 0:
            continue
        rich = [d for d in lines if d["category"] not in NEEDS and d["category"] != c["category"] and d["room"] * 2 > d["limit"]]
        giver, act = max(rich, key=lambda d: d["room"], default=None), None
        if giver:
            much = max(round_step(book, min(giver["room"] // 2, c["limit"] // 5)), min(giver["room"], -c["room"]))  # at least what it is over
            if much:
                act = {"label": f"Move {book.show(much)} here from {giver['category']}", "action": "budgets", "body": {"budgets": [
                    {"category": c["category"], "amount": plain(c["set"] + much)}, {"category": giver["category"], "amount": plain(giver["set"] - much)}]}}
        rows = [("Limit", c["limit"]), ("Spent", c["spent"])] + ([("Bills to come", due[c["category"]])] if due.get(c["category"]) else [])
        if c["room"] < 0:
            out.append(_fact(f"over:{o['month']}:{c['category']}", f"{c['category']} is {book.show(-c['room'])} over its limit", f"The limit is {book.show(c['limit'])}." + (f" {giver['category']} still has {book.show(giver['room'])}." if giver else ""), rows, act, "bad"))
        else:
            days = o["days"] - o["day"] + 1
            out.append(_fact(f"tight:{o['month']}:{c['category']}", f"{c['category']} has {book.show(c['room'])} left for {days} day{'s' if days != 1 else ''}", f"You've used {book.show(c['limit'] - c['room'])} of {book.show(c['limit'])}." + (f" {giver['category']} still has {book.show(giver['room'])}." if giver else ""), rows, act, "warn"))
    return out[:2]


def _weekends(book: Book, o: dict) -> list[dict]:
    """One kind of spending that costs clearly more at weekends."""
    start = max(f"{o['month']}-01", (book.today - timedelta(days=62)).isoformat())
    rows = [r for r in book.rows("SELECT * FROM entries WHERE kind='expense' AND bill_id IS NULL AND date BETWEEN ? AND ? ORDER BY date", start, book.today.isoformat())]
    best = None
    for c in {r["category"] for r in rows} - {"Other"}:
        here = [r for r in rows if r["category"] == c]
        sat = [r for r in here if date.fromisoformat(r["date"]).weekday() >= 5]
        week = [r for r in here if r not in sat]
        if len(sat) < 3 or len(week) < 3:
            continue
        a, b = sum(r["amount"] for r in sat) // len(sat), sum(r["amount"] for r in week) // len(week)
        extra = (a - b) * len(sat)
        if a * 2 > b * 3 and extra * 20 > sum(r["amount"] for r in rows) and (not best or extra > best[0]):
            best = (extra, c, a, b, sat)
    if not best:
        return []
    _, c, a, b, sat = best
    a, b = money.whole(a, book.currency()), money.whole(b, book.currency())
    return [_fact(f"weekend:{o['month']}:{c}", f"Weekends make {c.lower()} expensive", f"One at the weekend costs you {book.show(a)} on average, one on a weekday {book.show(b)}.",
                  [(f"{day_name(r['date'])}, {r['what']}", r["amount"]) for r in sat[-8:]], {"label": "Show them", "go": "activity", "filter": c})]


def _prices(book: Book, o: dict) -> list[dict]:
    """A bill that went up."""
    out = []
    for b in book.bills():
        if b["kind"] != "expense" or b["every"] == "once" or b["category"] == "Utilities":  # electricity is different every time
            continue
        paid = book.rows("SELECT date, amount FROM entries WHERE bill_id=? ORDER BY date DESC, id DESC LIMIT 6", b["id"])
        prices = [p["amount"] for p in paid]
        new, old = b["amount"], next((p for p in prices if p != b["amount"]), None)
        recent = not paid or prices[0] != new or any(p["amount"] == old and (book.today - date.fromisoformat(p["date"])).days <= 70 for p in paid)
        if old is None or old >= new or not recent:
            continue
        out.append(_fact(f"price:{b['id']}:{new}", f"{b['name']} got dearer", f"From {book.show(old)} to {book.show(new)}. That's {book.show((new - old) * reports.YEARLY[b['every']])} more a year.",
                         [("Before", old), ("Now", new), ("Now, per year", new * reports.YEARLY[b["every"]])], {"label": "Look at the bill", "open": "bill", "id": b["id"]}))
    return out[:2]


def _new_prices(book: Book, o: dict) -> list[dict]:
    """A bill whose last two payments were the same, but not what the list says."""
    out = []
    for b in book.bills():
        paid = [r["amount"] for r in book.rows("SELECT amount FROM entries WHERE bill_id=? ORDER BY date DESC, id DESC LIMIT 2", b["id"])]
        if len(paid) == 2 and paid[0] == paid[1] != b["amount"]:
            out.append(_fact(f"newprice:{b['id']}:{paid[0]}", f"{b['name']} is {book.show(paid[0])} now", f"Your list of bills still says {book.show(b['amount'])}, so the month is counted wrong until you change it.", [("On your list", b["amount"]), ("Paid the last 2 times", paid[0])],
                             {"label": f"Change it to {book.show(paid[0])}", "action": "bill-change", "body": {"id": b["id"], "amount": money.plain(paid[0], book.currency())}}, "warn"))
    return out[:2]


def _reached(book: Book, o: dict) -> list[dict]:
    return [_fact(f"there:{g['id']}", f"{g['name']}: you have it all", f"{book.show(g['saved'])} is saved. When you buy it, it's paid from the goal, so the month isn't touched.", [("Saved", g["saved"]), ("Target", g["target"])],
                  {"label": "I bought it", "open": "buy", "id": g["id"]}, "good") for g in o["goals"] if not g["missing"]][:1]


def _limits_that_dont_fit(book: Book, o: dict) -> list[dict]:
    """Limits you never keep, or never come near."""
    months = reports.full_months(book, o["month"])
    if len(months) < 2:
        return []
    now, spent = book.budgets(o["month"]), {m: reports._by_category(reports._month_rows(book, m)) for m in months}
    then, out = {m: book.budgets(m) for m in months}, []
    for c, limit in now.items():
        if c in WHOLE:
            continue
        seen = [spent[m].get(c, 0) for m in months]
        over = [m for m in months if spent[m].get(c, 0) > (then[m].get(c) or limit)]
        rows = [(month_name(m), spent[m].get(c, 0)) for m in months] + [("Limit now", limit)]
        if len(over) >= 2 and sum(seen) // len(seen) > limit:
            new = money.whole(sum(seen) // len(seen), book.currency())
            out.append(_fact(f"low:{c}:{limit}", f"{c} goes over nearly every month", f"In {len(over)} of the last {len(months)} full months. A limit you can keep is worth more: a normal month is {book.show(new)}.", rows,
                             {"label": f"Make it {book.show(new)}", "action": "budgets", "body": {"budgets": [{"category": c, "amount": money.plain(new, book.currency())}]}}))
        elif max(seen) and max(seen) * 4 <= limit * 3:
            new = money.whole(max(seen), book.currency())
            out.append(_fact(f"high:{c}:{limit}", f"{c} never needs its whole limit", f"The most in the last {len(months)} full months was {book.show(new)}. That frees up {book.show(limit - new)} a month.", rows,
                             {"label": f"Make it {book.show(new)}", "action": "budgets", "body": {"budgets": [{"category": c, "amount": money.plain(new, book.currency())}]}}))
    return out[:2]


def _habits(book: Book, o: dict) -> list[dict]:
    groups: dict[str, list[dict]] = {}
    for r in reports._month_rows(book, o["month"]):
        if r["kind"] == "expense" and not r["bill_id"] and money.words(r["what"]):
            groups.setdefault(money.words(r["what"]), []).append(r)
    big = max((g for g in groups.values() if len(g) >= SMALL), key=lambda g: sum(r["amount"] for r in g), default=None)
    if not big:
        return []
    total = sum(r["amount"] for r in big)
    if total * 20 < o["spent"]:
        return []
    each = money.whole(total // len(big), book.currency())
    return [_fact(f"habit:{o['month']}:{money.words(big[0]['what'])}:{len(big)}", f"{big[0]['what']}, {len(big)} times this month", f"{book.show(total)} together, about {book.show(each)} each time.",
                  [(day_name(r["date"]), r["amount"]) for r in big[:8]], {"label": "Show them", "go": "activity", "text": big[0]["what"]})]


def _higher(book: Book, o: dict) -> list[dict]:
    months = len(reports.full_months(book, o["month"]))
    normal = sum(c["usual"] or 0 for c in o["categories"])
    out = []
    for c in o["categories"]:
        if months >= 2 and c["usual"] and c["spent"] * 2 > c["usual"] * 3 and (c["spent"] - c["usual"]) * 20 > normal:
            usual = money.whole(c["usual"], book.currency())
            out.append(_fact(f"higher:{o['month']}:{c['category']}", f"{c['category']} is well above normal", f"{book.show(c['spent'])} this month, normally {book.show(usual)}.", [("This month", c["spent"]), ("Normal month", usual)],
                             {"label": "Show them", "go": "activity", "filter": c["category"]}))
    return out[:1]


def _goals(book: Book, o: dict) -> list[dict]:
    out = []
    for g in o["goals"]:
        if g["late"]:
            out.append(_fact(f"late:{g['id']}:{g['by']}", f"{g['name']} is past its day", f"{book.show(g['missing'])} is missing. Give it a new day, or an amount per month.", [("Saved", g["saved"]), ("Target", g["target"])], {"label": "Change it", "open": "goal", "id": g["id"]}, "warn"))
        elif g["missing"] and not g["per_month"]:
            out.append(_fact(f"noplan:{g['id']}", f"{g['name']} has no plan yet", f"{book.show(g['missing'])} to go. With an amount per month you'd know when you get there.", [("Saved", g["saved"]), ("Target", g["target"])], {"label": "Plan it", "go": "savings"}))
    return out[:2]


def _unlisted(book: Book, o: dict) -> list[dict]:
    known = book.bills()
    for r in reports._month_rows(book, o["month"]):  # rent, a subscription: no need to wait three months to see that it comes back
        if r["kind"] == "expense" and not r["bill_id"] and comes_back(r["what"]) and not any(book.names_it({**b, "amount": r["amount"]}, r) for b in known):
            return [_fact(f"asbill:{money.words(r['what'])}", f"Does {r['what']} come back?", f"You paid {book.show(r['amount'])} on {day_name(r['date'])}. As a bill, the next one is taken off before you spend it. This one counts as paid.", [("Paid", r["amount"])],
                          {"label": "Add it as a bill", "open": "bill", "start": {"name": r["what"], "amount": r["amount"], "category": r["category"], "due": r["date"]}})]
    return [_fact(f"repeat:{money.words(r['name'])}", f"{r['name']} comes back every month", f"{book.show(r['amount'])} a month, {book.show(r['per_year'])} a year. As a bill, it's taken off before you spend it.", [("Each time", r["amount"]), ("Per year", r["per_year"])],
                  {"label": "Add it as a bill", "open": "bill", "start": {"name": r["name"], "amount": r["amount"], "category": r["category"], "due": r["last"]}}) for r in reports._repeating(book)[:1]]


def _good(book: Book, o: dict) -> list[dict]:
    b, p = o["before"], o["pots"]
    out = []
    if b and o["current"] and o["day"] >= 10 and b["spent_by_now"] > o["spent"] > 0:
        out.append(_fact(f"less:{o['month']}", f"{book.show(b['spent_by_now'] - o['spent'])} less than by this day last month", f"You've spent {book.show(o['spent'])}. By this day in {month_name(b['month'])} it was {book.show(b['spent_by_now'])}.",
                         [(f"{month_name(b['month'])}, by this day", b["spent_by_now"]), ("This month", o["spent"])], None, "good"))
    if p["left_at_end"] and p["left_at_end"] > 0 and p["from"]:
        out.append(_fact(f"ahead:{o['month']}", f"About {book.show(p['left_at_end'])} should be left over", "If you go on like this. At the end of the month it shows up in Savings.", [("Left now", p["left"]), ("Left at the end", p["left_at_end"])], None, "good"))
    return out


RULES = (_short, _hollow, _reached, _left_over, _limits, _new_prices, _prices, _weekends, _goals, _limits_that_dont_fit, _unlisted, _higher, _habits, _good)


def facts(book: Book, o=None) -> list[dict]:
    """The findings for this month, the most useful first."""
    o = o or reports.overview(book)
    return [f for rule in RULES for f in rule(book, o)] if o["current"] else []


# ---------------------------------------------------------------- sentences for the page

def summary(book: Book, o: dict) -> str:
    """One or two sentences under the big number."""
    p = o["pots"]
    if not o["current"] or not p["from"]:
        return ""
    say = ""
    if p["left"] < 0:
        return "You've spent more than this month had room for."
    if p["left_at_end"] is not None:
        say = f"You're on track, with about {book.show(p['left_at_end'])} likely to be left over." if p["left_at_end"] >= 0 else f"At this pace you'd be about {book.show(-p['left_at_end'])} short at the end of the month."
    watch = next((f for f in _limits(book, o)), None)
    return f"{say} {'Watch out: ' if watch['tone'] == 'bad' else 'The one to watch: '}{watch['title']}.".strip() if watch else say


def story(book: Book, o: dict) -> str:
    """The month in a few sentences."""
    if not o["spent"]:
        return ""
    name = month_name(o["month"])
    out = [f"You've spent {book.show(o['spent'])} in {name} so far." if o["current"] else f"You spent {book.show(o['spent'])} in {name}."]
    most = next((c for c in o["categories"] if c["spent"]), None)
    if most:
        out.append(f"{most['category']} is the biggest part, with {book.show(most['spent'])}.")
    gaps = sorted(((c["spent"] - money.whole(c["usual"], book.currency()), c["category"]) for c in o["categories"] if c["usual"] is not None), reverse=True)
    if gaps and gaps[0][0] > 0:
        out.append(f"{gaps[0][1]} is the furthest above normal, by {book.show(gaps[0][0])}.")
    if o["set_aside"] > 0:
        out.append(f"You put {book.show(o['set_aside'])} into your goals.")
    if not o["current"] and o["left"] > 0:
        out.append(f"{book.show(o['left'])} was left over.")
    return " ".join(out)


# ---------------------------------------------------------------- what needs you

def unclear(book: Book) -> list[dict]:
    """Spending that ended up in Other because nothing said what it was. Picking a category (also Other) settles it."""
    start = (book.today - timedelta(days=62)).isoformat()
    seen, out = set(), []
    for r in book.rows("SELECT * FROM entries WHERE kind='expense' AND category='Other' AND bill_id IS NULL AND date >= ? ORDER BY date DESC, id DESC", start):
        word = money.words(r["what"])
        if word and word not in seen and word != "other" and book.guess(r["what"]) is None:
            seen.add(word)
            out.append({"id": r["id"], "what": r["what"], "amount": r["amount"], "date": r["date"]})
    return out[:20]


# ---------------------------------------------------------------- a better plan

def improve(book: Book, income=None, save=None) -> dict:
    """reports.plan(), next to the limits you have now, with a reason on every line that would change."""
    p, o = reports.plan(book, income, save), reports.overview(book)
    now = {c: a for c, a in book.budgets(o["month"]).items() if c not in WHOLE}
    months = reports.full_months(book, o["month"])
    spent = {m: reports._by_category(reports._month_rows(book, m)) for m in months}
    lines, left = [], max(0, p["left"] or 0)
    # An average is too little every second month: money that has no job lifts the limits, up to the most it took lately.
    for c in sorted(p["categories"], key=lambda c: c["type"] != "need") if months else []:
        most = max(spent[m].get(c["category"], 0) for m in months)
        if not c["bills"] and c["limit"] >= (c["usual"] or 0):
            more = min(left, max(0, money.whole(most, book.currency()) - c["limit"]))
            c["limit"], left = c["limit"] + more, left - more
    total = sum(c["limit"] for c in p["categories"])
    for c in p["categories"]:
        name, seen = c["category"], [spent[m].get(c["category"], 0) for m in months]
        if c["bills"] and c["limit"] == c["bills"]:
            why = "What its bills cost a month."
        elif not months:
            why = "A common share of what comes in. Change it if it doesn't fit your life."
        elif c["limit"] < (c["usual"] or 0):
            why = f"A normal month is {book.show(money.whole(c['usual'], book.currency()))}. Lower, so everything fits what comes in."
        elif len(seen) == 1:
            why = "What you spent in the last full month."
        elif c["limit"] >= money.whole(max(seen), book.currency()):
            why = "The most you needed in the last full months, so you can keep to it."
        else:
            why = f"Between a normal month and the most you needed lately, {book.show(max(seen))}." if c["limit"] > (c["usual"] or 0) else f"What you spend in a normal month. The most lately was {book.show(max(seen))}."
        lines.append({"category": name, "now": now.get(name, 0), "limit": c["limit"], "usual": c["usual"], "most": max(seen, default=None), "bills": c["bills"], "type": c["type"], "why": why})
    for name, limit in now.items():
        if not any(x["category"] == name for x in lines):
            lines.append({"category": name, "now": limit, "limit": 0, "usual": 0, "most": 0, "bills": 0, "type": "need" if name in NEEDS else "want", "why": "Nothing was spent here in the last full months."})
    return {"income": p["income"], "income_from": p["income_from"], "save": p["save"], "lines": lines, "limit": total, "left": p["income"] - p["save"] - total if p["income"] else p["left"], "based_on": p["based_on"], "notes": p["notes"], "by": "notebook"}
