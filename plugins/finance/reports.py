"""Everything that is calculated from the notebook. Reads only. Amounts are in the smallest unit (paise, cents).

The rule behind "safe to spend": what came in or will come in this month, minus what is spent, minus the bills
still to come, minus what your goals need. With a budget for the whole month, the smaller of the two counts.
"""
from __future__ import annotations

import statistics
from datetime import date, timedelta

if __package__:
    from . import money
    from .book import ALL, NEEDS, Book
else:  # tests
    import money
    from book import ALL, NEEDS, Book

NEAR_LIMIT = 80  # percent
FORECAST_FROM = 5  # the day of the month from which a pace says something
YEARLY = {"week": 52, "2 weeks": 26, "month": 12, "2 months": 6, "3 months": 4, "6 months": 2, "year": 1, "once": 0}
# Only for somebody without any history yet: how a "50/30/20" budget is usually divided.
START_NEEDS = {"Housing": 50, "Groceries": 20, "Transport": 10, "Utilities": 8, "Health": 7, "Phone & internet": 5}
START_WANTS = {"Eating out": 35, "Shopping": 30, "Entertainment": 20, "Personal care": 15}


def _month_rows(book: Book, m: str) -> list[dict]:
    return book.rows("SELECT * FROM entries WHERE date BETWEEN ? AND ? ORDER BY date DESC, id DESC", f"{m}-01", f"{m}-31")


def _months(n: int, kind: str = "") -> str:
    return f"the last {kind}month" if n == 1 else f"the last {n} {kind}months"


def _sum(rows, kind: str) -> int:
    return sum(r["amount"] for r in rows if r["kind"] == kind)


def _by_category(rows, kind: str = "expense") -> dict[str, int]:
    out: dict[str, int] = {}
    for r in rows:
        if r["kind"] == kind:
            out[r["category"]] = out.get(r["category"], 0) + r["amount"]
    return out


def full_months(book: Book, before: str, limit: int = 3) -> list[str]:
    """The latest months before `before` that were written down from start to end."""
    months = [r["m"] for r in book.rows("SELECT DISTINCT substr(date,1,7) AS m FROM entries WHERE kind='expense' AND date < ? ORDER BY m", f"{before}-01")]
    start = book.rows("SELECT MIN(date) AS d FROM entries")[0]["d"]
    if months and start and start[:7] == months[0] and int(start[8:]) > 7:
        months = months[1:]
    return months[-limit:]


def _usual(book: Book, m: str) -> tuple[dict[str, int], int]:
    """What you spend per category in a normal month, and from how many months that is."""
    months = full_months(book, m)
    totals: dict[str, int] = {}
    for one in months:
        for c, a in _by_category(_month_rows(book, one)).items():
            totals[c] = totals.get(c, 0) + a
    return {c: a // len(months) for c, a in totals.items()}, len(months)


def coming(book: Book, until: date) -> list[dict]:
    """Every payment due up to `until`, also the late ones."""
    out = [{"bill": b["id"], "name": b["name"], "kind": b["kind"], "amount": b["amount"], "category": b["category"], "every": b["every"], "due": d.isoformat(),
            "days": (d - book.today).days, "first": i == 0} for b in book.bills() for i, d in enumerate(book.dates(b, until))]
    return sorted(out, key=lambda d: (d["due"], d["name"]))


def _forecast(rows, spent: int, bills_left: int, day: int, days: int) -> int:
    """Where the month ends at this pace. Bills and one big purchase aren't a pace: they count once."""
    loose = [r["amount"] for r in rows if r["kind"] == "expense" and not r["bill_id"]]
    total = sum(loose)
    pace = sum(a for a in loose if len(loose) < 5 or a * 10 <= total * 3)
    return spent + bills_left + pace * (days - day) // day


def overview(book: Book, month=None) -> dict:
    today, m = book.today, money.month(month, book.today)
    current, days = m == f"{today:%Y-%m}", money.last(m).day
    rows, before = _month_rows(book, m), _month_rows(book, money.shift(m, -1))
    spent, income = _sum(rows, "expense"), _sum(rows, "income")
    limits, usual, months = book.budgets(m), *_usual(book, m)
    total_limit = limits.pop(ALL, None)
    by = _by_category(rows)
    categories = [{"category": c, "spent": by.get(c, 0), "limit": limits.get(c), "left": limits[c] - by.get(c, 0) if c in limits else None,
                   "percent": by.get(c, 0) * 100 // limits[c] if c in limits else None, "usual": usual.get(c, 0) if months else None}
                  for c in {*by, *limits}]
    categories.sort(key=lambda c: (-c["spent"], c["category"]))
    moves = {r["goal_id"]: r["a"] for r in book.rows("SELECT goal_id, SUM(amount) AS a FROM moves WHERE substr(date,1,7)=? GROUP BY goal_id", m)}
    aside = sum(moves.values())
    same_day = f"{money.shift(m, -1)}-{today.day if current else 31:02d}"
    out = {
        "month": m, "current": current, "day": today.day if current else days, "days": days, "spent": spent, "income": income, "set_aside": aside,
        "left": income - spent - aside, "categories": categories,
        "budget": {"limit": total_limit, "spent": spent, "left": total_limit - spent, "percent": spent * 100 // total_limit} if total_limit else None,
        "before": {"month": money.shift(m, -1), "spent": _sum(before, "expense"), "spent_by_now": _sum([r for r in before if r["date"] <= same_day], "expense")} if before else None,
        "biggest": [{k: r[k] for k in ("id", "what", "amount", "date", "category")} for r in sorted((r for r in rows if r["kind"] == "expense"), key=lambda r: -r["amount"])[:5]],
        "goals": book.goals(), "people": book.owed(), "forecast": None, "safe": None, "due": [],
    }
    if current:
        due = coming(book, money.last(m))
        bills_left, income_left = (sum(d["amount"] for d in due if d["kind"] == k) for k in ("expense", "income"))
        for_goals = 0
        for g in out["goals"]:
            if g["per_month"]:
                put = moves.get(g["id"], 0)
                months_left = max(1, round(g["missing"] / g["per_month"]))
                for_goals += max(0, -(-(g["missing"] + put) // months_left) - put)
        out["due"] = coming(book, max(money.last(m), today + timedelta(days=14)))
        if today.day >= FORECAST_FROM and spent:
            unit = 10 ** money.decimals(book.currency())
            out["forecast"] = _forecast(rows, spent, bills_left, today.day, days) // unit * unit  # an estimate: no small change
        ways = []
        if income + income_left:
            ways.append(("income", income + income_left - spent - bills_left - aside - for_goals))
        if total_limit:
            ways.append(("budget", total_limit - spent - bills_left))
        if ways:
            why, total = min(ways, key=lambda w: w[1])
            days_left = days - today.day + 1
            out["safe"] = {"total": total, "per_day": max(0, total) // days_left, "days_left": days_left, "because_of": why, "income_to_come": income_left,
                           "bills_to_come": bills_left, "for_goals": for_goals}
    out["alerts"] = _alerts(book, out, months)
    return out


def _alerts(book: Book, o: dict, months: int) -> list[dict]:
    show, out = book.show, []

    def say(tone: str, text: str):
        out.append({"tone": tone, "text": text})
    if o["current"]:
        for d in o["due"]:
            if d["days"] < 0:
                ago = f"{-d['days']} day{'s' if d['days'] < -1 else ''} ago"
                if d["kind"] == "expense":
                    say("bad", f"{d['name']} ({show(d['amount'])}) was due {ago}.")
                else:
                    say("warn", f"{d['name']} ({show(d['amount'])}) should have come in {ago}.")
            elif d["days"] <= 3 and d["kind"] == "expense":
                when = ("today", "tomorrow")[d["days"]] if d["days"] < 2 else f"in {d['days']} days"
                say("warn", f"{d['name']} ({show(d['amount'])}) is due {when}.")
    b = o["budget"]
    if b and b["left"] < 0:
        say("bad", f"You're {show(-b['left'])} over your budget for the month.")
    elif b and o["forecast"] and o["forecast"] > b["limit"]:
        say("warn", f"At this pace you end the month at about {show(money.nice(o['forecast'], book.currency()))}, over your budget of {show(b['limit'])}.")
    normal = sum(c["usual"] or 0 for c in o["categories"])
    for c in o["categories"]:
        if c["limit"] and c["left"] < 0:
            say("bad", f"{c['category']} is {show(-c['left'])} over its limit of {show(c['limit'])}.")
        elif c["limit"] and c["percent"] >= NEAR_LIMIT and o["current"]:
            say("warn", f"{c['category']}: {c['percent']}% used, {show(c['left'])} left for {o['days'] - o['day'] + 1} days.")
        elif months >= 2 and c["usual"] and c["spent"] * 2 > c["usual"] * 3 and (c["spent"] - c["usual"]) * 20 > normal:
            say("info", f"{c['category']} is higher than usual: {show(c['spent'])}, normally about {show(money.nice(c['usual'], book.currency()))}.")
    if o["safe"] and o["safe"]["total"] < 0 and not (b and b["left"] < 0):
        say("bad", f"You're {show(-o['safe']['total'])} short this month, with the bills still to come and your goals taken off.")
    if o["current"]:
        for g in o["goals"]:
            if g["late"]:
                say("warn", f"The goal {g['name']} should have been reached by {g['by']}: {show(g['missing'])} is missing.")
    return sorted(out, key=lambda a: ("bad", "warn", "info").index(a["tone"]))


def trends(book: Book, months=6) -> dict:
    """The last months next to each other, the current one included."""
    count = min(24, max(2, int(months or 6)))
    start = book.rows("SELECT MIN(date) AS d FROM entries")[0]["d"]
    now = f"{book.today:%Y-%m}"
    names = [money.shift(now, -i) for i in range(count - 1, -1, -1)]
    names = [m for m in names if start and m >= start[:7]] or [now]
    rows = {m: _month_rows(book, m) for m in names}
    per = {m: _by_category(r) for m, r in rows.items()}
    totals = [{"month": m, "spent": _sum(r, "expense"), "income": _sum(r, "income")} for m, r in rows.items()]
    done = [t for t in totals if t["month"] != now]
    return {"months": totals, "average_spent": sum(t["spent"] for t in done) // len(done) if done else None,
            "categories": sorted(({"category": c, "per_month": [{"month": m, "spent": per[m].get(c, 0)} for m in names], "spent": sum(p.get(c, 0) for p in per.values())}
                                  for c in {c for p in per.values() for c in p}), key=lambda c: -c["spent"])}


def bills(book: Book, days: int = 30) -> dict:
    """What is due, what everything costs a year, and payments that repeat but aren't on the list."""
    items = [{"id": b["id"], "name": b["name"], "kind": b["kind"], "amount": b["amount"], "category": b["category"], "every": b["every"], "due": b["due"],
              "per_year": b["amount"] * YEARLY[b["every"]]} for b in book.bills()]
    yearly = sum(b["per_year"] for b in items if b["kind"] == "expense")
    return {"due": coming(book, book.today + timedelta(days=min(366, max(1, int(days or 30))))), "bills": items, "per_year": yearly, "per_month": yearly // 12, "maybe": _repeating(book)}


def _repeating(book: Book) -> list[dict]:
    """The same payment in the last 3 months or more, once a month, for the same price (or one other)."""
    known = [set(money.words(b["name"]).split()) for b in book.bills()]
    groups: dict[str, list[dict]] = {}
    for r in book.rows("SELECT * FROM entries WHERE kind='expense' AND bill_id IS NULL AND date >= ? ORDER BY date", money.shift(f"{book.today:%Y-%m}", -12) + "-01"):
        if money.words(r["what"]):
            groups.setdefault(money.words(r["what"]), []).append(r)
    out = []
    for word, rows in groups.items():
        months = [r["date"][:7] for r in rows]
        middle = statistics.median_low([r["amount"] for r in rows])
        recent = (book.today - date.fromisoformat(rows[-1]["date"])).days <= 45
        steady = all(abs(r["amount"] - middle) * 10 <= middle for r in rows) and len({r["amount"] for r in rows}) <= 2  # one price rise is normal
        in_a_row = len(months) == len(set(months)) >= 3 and money.shift(months[-3], 2) == months[-1]
        if in_a_row and steady and recent and not any(k and k <= set(word.split()) for k in known):
            out.append({"name": rows[-1]["what"], "amount": rows[-1]["amount"], "category": rows[-1]["category"], "times": len(rows), "last": rows[-1]["date"],
                        "per_year": rows[-1]["amount"] * 12})
    return sorted(out, key=lambda r: -r["amount"])[:10]


# ---------------------------------------------------------------- planning ahead

def _bills_per_month(book: Book, kind: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for b in book.bills():
        if b["kind"] == kind and b["every"] != "once":
            out[b["category"]] = out.get(b["category"], 0) + -(-b["amount"] * YEARLY[b["every"]] // 12)
    return out


def _income(book: Book, now: str) -> tuple[int, str]:
    planned = sum(_bills_per_month(book, "income").values())
    seen = [a for a in (_sum(_month_rows(book, m), "income") for m in full_months(book, now)) if a]
    if planned or seen:
        return max(planned, sum(seen) // len(seen) if seen else 0), "your regular income" if planned else f"the average of {_months(len(seen))}"
    here = _sum(_month_rows(book, now), "income")
    return here, "what came in this month" if here else ""


def plan(book: Book, income=None, save=None) -> dict:
    """A budget to look at. Saves nothing."""
    cur, now = book.currency(), f"{book.today:%Y-%m}"
    if income not in (None, ""):
        earned, source = money.parse(income, cur), "the income you gave"
    else:
        earned, source = _income(book, now)
    usual, months = _usual(book, now)
    fixed = _bills_per_month(book, "expense")
    need_goals = sum(g["per_month"] or 0 for g in book.goals())
    notes = []
    if not earned and not months:
        raise ValueError("there is nothing to plan with yet: give the monthly income")
    if save not in (None, ""):
        saving = money.parse(save, cur, zero=True)
    else:
        saving = max(need_goals, earned // 5 if not months else 0) or earned // 10
    room = earned - saving
    lines: dict[str, int] = {}
    if months:
        basis = f"what you really spent in {_months(months, "full ")}, and your bills"
        lines = {c: max(usual.get(c, 0), fixed.get(c, 0)) for c in {*usual, *fixed}}
    else:
        basis = "the 50/30/20 rule of thumb and your bills, because there is no full month to go by yet"
        lines = dict(fixed)
        for share, parts in ((50, START_NEEDS), (30, START_WANTS)):
            is_need = parts is START_NEEDS
            taken = sum(a for c, a in fixed.items() if (c in NEEDS) == is_need)
            open_parts = {c: w for c, w in parts.items() if c not in fixed}
            pool = max(0, earned * share // 100 - taken)
            for c, w in open_parts.items():
                lines[c] = pool * w // sum(open_parts.values())
        notes.append("Housing, transport and the rest are only a common split. Change what doesn't fit your life.")
    if earned and sum(lines.values()) > room:
        wants = {c: a for c, a in lines.items() if c not in NEEDS}
        floor = {c: fixed.get(c, 0) for c in wants}
        over = sum(lines.values()) - room
        can_cut = sum(wants.values()) - sum(floor.values())
        cut = min(over, can_cut)
        for c in wants:
            lines[c] -= cut * (wants[c] - floor[c]) // can_cut if can_cut else 0
        if cut:
            notes.append(f"To fit your income, {book.show(cut)} a month has to come out of what isn't a need.")
        if over > cut:
            saving = max(0, saving - (over - cut))
            notes.append("Needs and bills alone take more than that leaves, so less goes to savings." if saving else "Needs and bills alone cost more than comes in: this budget can't work without earning more or a cheaper need.")
    out = []
    for c, a in lines.items():
        amount = max(money.nice(a, cur), fixed.get(c, 0))
        if amount:
            out.append({"category": c, "limit": amount, "usual": usual.get(c, 0) if months else None, "bills": fixed.get(c, 0), "type": "need" if c in NEEDS else "want"})
    out.sort(key=lambda x: (x["type"], -x["limit"]))
    total = sum(x["limit"] for x in out)
    if need_goals > saving:
        notes.append(f"Your goals need {book.show(need_goals)} a month to be on time.")
    return {"income": earned, "income_from": source, "save": saving, "categories": out, "limit": total, "left": earned - saving - total if earned else None, "based_on": basis, "notes": notes, "saved": False}


def afford(book: Book, amount, category=None) -> dict:
    """Can this be paid now, and if not, when? From your own numbers."""
    price = money.parse(amount, book.currency())
    o = overview(book)
    out: dict = {"amount": price, "safe": o["safe"], "answer": "unknown", "why": ""}
    if category:
        name = book.category("expense", category)
        c = next((c for c in o["categories"] if c["category"] == name and c["limit"]), None)
        if c:
            out["category"] = {"category": name, "limit": c["limit"], "left": c["left"], "left_after": c["left"] - price}
    safe = o["safe"]
    if safe is None:
        out["why"] = "There is no income this month and no budget for the whole month, so I can't tell. One of the two is needed."
        return out
    if price <= safe["total"]:
        out.update(answer="yes", left_after=safe["total"] - price, per_day_after=(safe["total"] - price) // safe["days_left"],
                   why="It fits in what is safe to spend this month: the bills to come and your goals are already taken off.")
        if out.get("category", {}).get("left_after", 0) < 0:
            out.update(answer="yes, but", why="The money is there, but it goes over the limit of that category.")
        return out
    months = full_months(book, o["month"])
    spare = [_sum(r, "income") - _sum(r, "expense") for r in (_month_rows(book, m) for m in months)]
    per_month = sum(spare) // len(spare) - sum(g["per_month"] or 0 for g in o["goals"]) if spare else 0
    out.update(answer="not this month", short=price - max(0, safe["total"]))
    if per_month > 0:
        wait = -(-(price - max(0, safe["total"])) // per_month)
        out.update(spare_per_month=per_month, months_to_wait=wait, from_month=money.shift(o["month"], wait),
                   why=f"In {_months(len(spare), 'full ')} you kept about {book.show(per_month)} a month after your goals.")
    else:
        out["why"] = "It is more than what is safe to spend, and " + ("nothing was left over in the last full months." if spare else "there is no full month yet to say when it would fit.")
    return out
