"""24 months in the life of five made-up people. Each one keeps a second, very simple ledger that knows the truth, and the
Finance page has to agree with it all the way: spent, bills still to pay, and what is saved.

No Hermes, no network, no model. Run: python -m unittest tests.test_finance_months
"""
import collections
import os
import random
import sys
import tempfile
import traceback
import unittest
from concurrent.futures import ProcessPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "web"))
from backend.finance import Finance  # noqa: E402

SHOPS = [("Auto", "Transport", 40, 200), ("Zomato", "Eating out", 200, 700), ("DMart", "Groceries", 300, 1500), ("Tea", "Eating out", 10, 40), ("Movie", "Entertainment", 200, 600)]
START, END = date(2026, 12, 24), date(2028, 12, 1)


class Life:
    """rent: the words for the rent, or "button". power: the words for electricity. plan: the salary is in the plan. away: no entries then."""

    def __init__(self, test, root, salary, rent, power, aside=0, plan=True, writes_salary=True, yearly=False, away=None, seed=7):
        self.t, self.r, self.day = test, random.Random(seed), START
        self.salary, self.rent, self.power, self.plan, self.writes_salary, self.yearly, self.away = salary * 100, rent, power, plan, writes_salary, yearly, away
        self.f = Finance(root, now=lambda: datetime(self.day.year, self.day.month, self.day.day, 20), guess_currency=lambda: "INR")
        self.spent, self.came, self.paid = collections.Counter(), collections.Counter(), collections.defaultdict(set)
        self.unknown = None  # what the page counts for December, if nobody told it what came in
        if plan:
            self.do("budgets", budgets=[{"category": "income", "amount": salary}, {"category": "put aside", "amount": aside}])
        self.do("goal-add", name="Shoes", target=10000, monthly=1500)
        self.do("goal-add", name="Laptop", target=80000, monthly=6500)
        for day, amount, what in ((10, 5000, "Rent"), (13, 2000, "Electric bill")):  # paid and written down first, a bill only after that
            self.do("add", amount=amount, what=what, date=f"2026-12-{day}")
            self.spent["2026-12"] += amount * 100
            self.paid[what].add("2026-12")
            self.do("bill-add", name=what, amount=amount, due=f"2026-12-{day}", every="month" if what == "Rent" else "2 months")
        if yearly:
            self.do("bill-add", name="Insurance", amount=12000, every="year", due="2027-03-05", category="Health")
        if not plan:
            self.do("bill-add", name="Salary", amount=salary, due="2027-01-01", kind="income")

    def do(self, action, **a):
        return self.f.do(action, a)

    @property
    def month(self):
        return f"{self.day:%Y-%m}"

    def spend(self, amount, what, category=None):
        e = self.do("add", amount=amount, what=what, **({"category": category} if category else {}))["entries"][0]
        self.spent[self.month] += e["amount"]
        return e

    def bill(self, name):
        return next(b for b in self.f.state()["bills"]["bills"] if b["name"] == name)

    def look(self):
        o = self.f.state()["overview"]
        p, m, due = o["pots"], self.month, [d["name"] for d in o["due"] if d["due"][:7] <= self.month]
        if p["from"]:  # else nobody knows yet what comes in
            self.t.assertEqual(p["comesIn"], p["spent"] + p["bills"] + p["savings"] + p["left"] + p["spare"], self.day)
        self.t.assertEqual(o["spent"], self.spent[m], self.day)
        self.t.assertEqual([n for n in due if m in self.paid[n]], [], f"{self.day}: paid, but still to pay")
        self.t.assertEqual(len(due), len(set(due)), f"{self.day}: counted twice")
        power = next((c for c in o["categories"] if c["category"] == "Utilities"), None)
        self.t.assertFalse(power and power["limit"] and power["left"] < 0, f"{self.day}: a bill every 2 months isn't over its limit")

    def first_of_the_month(self):
        for x in self.f.state()["overview"]["missed"]:  # "I paid them"
            self.do("bill-catch-up", id=x["bill"], paid=True)
            for d in x["dates"]:
                self.spent[d[:7]] += x["amount"]
                self.paid[x["name"]].add(d[:7])
        o = self.f.state()["overview"]
        if o["leftover"]["short"]:
            self.do("leftover-cover", id=max(o["goals"], key=lambda g: g["saved"])["id"])
            o = self.f.state()["overview"]
        have = o["leftover"]["total"] + sum(g["saved"] for g in o["goals"])
        kept = sum((self.came[m] or (self.salary if self.plan else 0)) - s for m, s in self.spent.items() if m < self.month and s and (self.came[m] or self.plan))
        if self.unknown is None:
            self.unknown = 0 if self.plan else have - kept
        self.t.assertEqual(have, kept + self.unknown, f"{self.day}: left over + goals is what was really kept")
        for g in [g for g in o["goals"] if not g["missing"]]:
            before, price = o["pots"]["left"], g["target"] + self.r.choice([-50000, 0, 70000])
            self.do("goal-buy", id=g["id"], amount=price / 100, category="Shopping")
            self.spent[self.month] += price
            o = self.f.state()["overview"]
            self.t.assertEqual(o["pots"]["left"] - before, g["saved"] - price, f"{self.day}: {g['name']} is paid from the goal")
            self.do("goal-add", name=f"{g['name']} again", target=g["target"] / 100, monthly=1500)
        if o["leftover"]["total"] > 3_000_000 and o["goals"][-1]["missing"]:
            self.do("leftover", id=o["goals"][-1]["id"], amount=5000)

    def live(self):
        while self.day < END:
            self.day += timedelta(days=1)
            m, d = self.month, self.day.day
            if self.away and self.away[0] <= self.day.isoformat() <= self.away[1]:
                continue
            if d == 1:
                self.first_of_the_month()
                if self.writes_salary:
                    self.do("add", amount=self.salary / 100, what="Salary", kind="income") if self.plan else self.do("bill-pay", id=self.bill("Salary")["id"])
                    self.came[m] += self.salary
            if d == 10:
                rent = 5000 if m < "2027-12" else 5500
                self.paid["Rent"].add(m)
                if self.rent == "button":
                    self.do("bill-pay", id=self.bill("Rent")["id"], amount=rent)
                    self.spent[m] += rent * 100
                else:
                    e = self.spend(rent, self.rent)
                    if self.r.random() < .2:  # wrote it wrong: deletes it and writes it again
                        self.do("delete", what="entries", ids=[e["id"]])
                        self.spent[m] -= e["amount"]
                        self.spend(rent, self.rent)
            if d == 13 and self.day.month % 2 == 0:
                self.paid["Electric bill"].add(m)
                self.spend(self.r.choice([1700, 2000, 2450, 3100]), self.power, "Utilities")
                for x in self.f.state()["overview"]["due"]:
                    if x["name"] == "Electric bill" and x.get("maybe"):  # "Did you pay it with BESCOM?" "That's it"
                        self.do("bill-match", id=x["bill"], entry=x["maybe"][0]["id"])
            if d == 5 and self.day.month == 3 and self.yearly:
                self.paid["Insurance"].add(m)
                self.spend(12000, "Insurance")
            for _ in range(self.r.choice([0, 1, 1, 2])):
                what, category, low, high = self.r.choice(SHOPS)
                self.spend(self.r.randint(low, high), what, category)
            if d == 20 and m == "2027-02":
                self.do("budgets", budgets=[{"category": x["category"], "amount": x["limit"] / 100} for x in self.do("ai-plan")["lines"]])
            if d == 28 and any(g["toPut"] for g in self.f.state()["overview"]["goals"]):
                self.do("goals-put")
            if d % 6 == 0:
                self.look()


PEOPLE = {
    "a salary that is only in the plan": dict(salary=50000, aside=10000, rent="Rent", power="Electric bill", writes_salary=False),
    "other words every time": dict(salary=50000, aside=10000, rent="paid my rent", power="Electricity"),
    "everything with buttons": dict(salary=42000, rent="button", power="BESCOM", plan=False, yearly=True),
    "three months away": dict(salary=60000, aside=5000, rent="House rent", power="electric bill dec", yearly=True, away=("2027-05-08", "2027-08-02")),
    "hardly enough": dict(salary=26000, aside=1000, rent="Rent", power="Electric bill"),
}


def live(name: str) -> str:
    """"" = the page agreed with the truth all the way."""
    with tempfile.TemporaryDirectory() as tmp:
        try:
            Life(unittest.TestCase(), Path(tmp), **PEOPLE[name]).live()
        except Exception:
            return traceback.format_exc()
    return ""


class Months(unittest.TestCase):
    def test_24_months(self):
        with ProcessPoolExecutor(min(len(PEOPLE), max(1, (os.cpu_count() or 2) - 2))) as pool:  # side by side: a minute becomes a few seconds
            for name, wrong in zip(PEOPLE, pool.map(live, PEOPLE)):
                with self.subTest(name):
                    self.assertEqual(wrong, "", wrong)


if __name__ == "__main__":
    unittest.main()
