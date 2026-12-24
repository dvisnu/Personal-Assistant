"""Writes web/src/api/finance-demo.json: made-up numbers for the web UI's demo mode, worked out by the real code.
Run again after changing what web/backend/finance.py answers: python tests/make_finance_demo.py
"""
import json
import sys
import tempfile
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "web"))
from backend.finance import Finance  # noqa: E402


def fill(f: Finance) -> None:
    b = f.book
    for n, m in enumerate(("2026-07", "2026-08", "2026-09", "2026-10", "2026-11", "2026-12")):
        b.add([{"amount": 32000, "what": "Salary", "kind": "income", "date": f"{m}-01"}, {"amount": 9000, "what": "Hostel fee", "category": "Housing", "date": f"{m}-02"},
               {"amount": 649, "what": "Netflix", "date": f"{m}-05"}, {"amount": 119, "what": "Spotify", "date": f"{m}-08"}])
        b.add([{"amount": a + 23 * n, "what": w, "date": f"{m}-{d:02d}"} for d, a, w in (
            (3, 1240, "Groceries at DMart"), (4, 180, "Lunch"), (6, 320, "Uber to the station"), (9, 1410, "Supermarket"), (11, 560, "Pizza with friends"), (13, 1100, "Clothes"),
            (14, 240, "Coffee"), (16, 90, "Metro card"), (17, 1330, "Supermarket"), (18, 450, "Medicine"), (19, 640, "Zomato"))])
        if m < "2026-12":
            b.add([{"amount": 1500 + 310 * n, "what": "Clothes", "date": f"{m}-24"}, {"amount": 420 + 15 * n, "what": "Movie", "date": f"{m}-27"}])
    b.add([{"amount": 1800, "what": "Birthday dinner", "category": "Eating out", "date": "2026-12-19", "split_with": ["Ravi", "Ann"]}, {"amount": 400, "what": "Movie tickets", "split_with": ["Zoe"], "paid_by": "Zoe"},
           {"amount": 5000, "what": "To my savings account", "kind": "transfer", "date": "2026-12-03"}])
    b.set_budgets([{"category": c, "amount": a} for c, a in (("total", 24000), ("Groceries", 5000), ("Eating out", 2600), ("Shopping", 1000), ("Transport", 1200), ("Entertainment", 1000))])
    b.add_bill({"name": "Hostel fee", "amount": 9000, "due": "2027-01-02", "category": "Housing"})
    b.add_bill({"name": "Phone recharge", "amount": 299, "due": "2026-12-22"})
    b.add_bill({"name": "Electricity", "amount": 740, "due": "2026-12-18"})
    b.add_bill({"name": "Salary", "amount": 32000, "due": "2027-01-01", "kind": "income"})
    goal = b.add_goal("New laptop", 60000, "2027-06")["goal"]["id"]
    b.save_to_goal(goal, 3000)
    b.add_goal("Emergency money", 50000)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        demo = Finance(Path(tmp), now=lambda: datetime(2026, 12, 20, 10), guess_currency=lambda: "INR")
        fill(demo)
        state = demo.state()
        state["ai"]["lookDue"] = False  # no assistant in the demo
    state["first"] = state["now"]  # the demo has one month to show
    target = REPO / "web" / "src" / "api" / "finance-demo.json"
    target.write_text(json.dumps(state, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"{target.name}: {len(state['entries'])} entries, {len(state['overview']['alerts'])} warnings")
