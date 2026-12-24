"""What happens to a notebook in real life: bills written down in any order, months away, goals that are bought, salaries nobody writes down.

No Hermes, no network, no model. Run: python -m unittest tests.test_finance_life
"""
import sqlite3
import unittest
from datetime import datetime

from tests.test_finance import Base, reports  # puts web/ on the path
from backend.config import finance_insights as insights, finance_statement as statement


class Life(Base):
    def go(self, day):
        self.clock = datetime.fromisoformat(f"{day}T20:00")

    def due(self, month="2026-12"):
        return [(d["name"], d["due"]) for d in reports.overview(self.book)["due"] if d["due"][:7] == month]

    def pots(self):
        o = reports.overview(self.book)
        p = o["pots"]
        self.assertEqual(p["comes_in"], p["spent"] + p["bills"] + p["savings"] + p["left"] + p["spare"])
        return {k: v // 100 for k, v in p.items() if isinstance(v, int)}

    def plan(self, income=50000, aside=0):
        self.book.set_budgets([{"category": "income", "amount": income}, {"category": "put aside", "amount": aside}])


class BillsInAnyOrder(Life):
    def test_a_bill_added_after_its_payment_counts_once(self):
        self.plan()
        self.add(5000, "Rent", date="2026-12-10")
        self.add(2000, "Electric bill", date="2026-12-13")
        done = self.book.add_bill({"name": "Rent", "amount": 5000, "due": "2026-12-10"})
        power = self.book.add_bill({"name": "Electricity", "amount": 2000, "due": "2026-12-13", "every": "2 months"})["bill"]
        self.assertEqual((self.due(), self.pots()["left"], [c["date"] for c in done["counted"]]), ([], 43000, ["2026-12-10"]))
        self.assertEqual((done["bill"]["due"], power["due"], power["category"]), ("2027-01-10", "2027-02-13", "Utilities"))
        self.book.undo()
        self.book.undo(done["change"])
        self.assertEqual({e["bill_id"] for e in self.book.find()["entries"]}, {None})

    def test_whatever_day_you_give_the_bill(self):
        for due, want in (("2026-12-10", "2027-01-10"), ("2027-01-10", "2027-01-10"), ("2026-12-12", "2027-01-12"), ("2026-11-10", "2027-01-10"), ("2027-01-05", "2027-01-05")):
            self.setUp()
            self.add(5000, "house rent for dec", date="2026-12-10")
            self.assertEqual(self.book.add_bill({"name": "Rent", "amount": 5000, "due": due})["bill"]["due"], want, due)
            self.assertEqual(self.due(), [], due)

    def test_other_words_for_the_same_bill(self):
        self.book.add_bill({"name": "Electric bill", "amount": 2000, "due": "2026-12-13", "category": "Utilities"})
        self.assertEqual(self.add(3100, "Electricity", date="2026-12-15")["bill"], "Electric bill")
        self.book.undo()
        self.assertNotIn("bill", self.add(1980, "BESCOM", date="2026-12-15"))  # only maybe: the page asks
        [due] = reports.overview(self.book)["due"][:1]
        self.assertEqual([m["what"] for m in due["maybe"]], ["BESCOM"])
        self.book.match_bill(due["bill"], due["maybe"][0]["id"])
        self.assertEqual((self.due(), self.book.bills()[0]["due"]), ([], "2027-01-13"))

    def test_deleting_the_payment_makes_the_bill_due_again(self):
        self.book.add_bill({"name": "Rent", "amount": 5000, "due": "2026-12-10"})
        paid = self.add(5000, "Rent", date="2026-12-11")
        gone = self.book.delete("entries", [paid["id"]])
        self.assertEqual(self.due(), [("Rent", "2026-12-10")])
        self.book.undo(gone["change"])
        self.assertEqual(self.due(), [])
        self.book.change([paid["id"]], {"kind": "transfer"})  # it wasn't a payment after all
        self.assertEqual(self.due(), [("Rent", "2026-12-10")])

    def test_an_old_payment_deleted_later_changes_nothing_for_this_month(self):
        self.book.add_bill({"name": "Rent", "amount": 5000, "due": "2026-11-10"})
        old, _ = self.add(5000, "Rent", date="2026-11-10"), self.add(5000, "Rent", date="2026-12-10")
        self.book.delete("entries", [old["id"]])
        self.assertEqual(self.book.bills()[0]["due"], "2027-01-10")

    def test_paid_twice_is_said(self):
        self.book.add_bill({"name": "Rent", "amount": 5000, "due": "2026-12-10"})
        self.add(5000, "Rent", date="2026-12-10")
        self.assertEqual(len(self.book.add([{"amount": 5000, "what": "paid my rent", "date": "2026-12-12"}])["maybe_twice"]), 1)

    def test_a_statement_after_ticking_off_the_bill(self):
        self.book.add_bill({"name": "Rent", "amount": 5000, "due": "2026-12-10"})
        self.book.pay_bill(1, when="2026-12-10")
        seen = statement.look(self.book, b"Date,Description,Debit,Credit\n16/12/2026,UPI/DR/1/M SHARMA/HDFC,5000.00,\n09/12/2026,TEA,20.00,\n")
        self.assertEqual((seen["new"], seen["already_there"]), (1, 1))

    def test_a_statement_with_three_months_of_rent(self):
        self.book.add_bill({"name": "Rent", "amount": 5000, "due": "2026-10-10"})
        data = b"Date,Description,Debit,Credit\n" + b"".join(b"%d/%d/2026,HOUSE RENT,5000.00,\n" % (9 + n, m) for n, m in enumerate((10, 11, 12)))
        done = statement.save(self.book, data, statement.look(self.book, data)["id"])
        self.assertEqual((done["bills_paid"], self.book.bills()[0]["due"]), (["Rent"] * 3, "2027-01-10"))

    def test_a_notebook_that_counted_bills_twice_is_repaired(self):
        self.add(5000, "Rent", date="2026-12-10")
        self.add(2000, "Electric bill", date="2026-12-13", category="Utilities")
        with sqlite3.connect(self.book.path) as con:  # how the last version left it
            for name, amount, every, due in (("Rent", 500000, "month", 10), ("Electric bill", 200000, "2 months", 13)):
                con.execute("INSERT INTO bills (name,kind,amount,category,every,due,anchor,active) VALUES (?,'expense',?,'Other',?,?,?,1)", (name, amount, every, f"2026-12-{due}", due))
            con.execute("ALTER TABLE entries DROP COLUMN due")
            con.execute("ALTER TABLE goals DROP COLUMN done")
            con.execute("PRAGMA user_version = 2")
        con.close()
        self.assertEqual([(b["name"], b["due"], b["category"]) for b in self.book.bills()], [("Rent", "2027-01-10", "Housing"), ("Electric bill", "2027-02-13", "Utilities")])
        self.assertEqual(self.due(), [])

    def test_months_away(self):
        self.plan()
        self.book.add_bill({"name": "Rent", "amount": 5000, "due": "2026-12-28"})
        self.add(100)
        self.go("2027-04-03")
        o = reports.overview(self.book)
        self.assertEqual(([m["dates"] for m in o["missed"]], self.due("2027-03"), self.pots()["bills"]), ([["2026-12-28", "2027-01-28", "2027-02-28"]], [("Rent", "2027-03-28")], 10000))  # 28 March is only days ago
        self.book.catch_up(1, True)
        self.assertEqual((reports.overview(self.book)["missed"], self.book.find("2027-01-01", "2027-02-28")["count"], self.book.bills()[0]["due"]), ([], 2, "2027-03-28"))
        self.book.undo()
        self.book.catch_up(1, False)
        self.assertEqual(self.book.find()["count"], 1)

    def test_a_bill_every_two_months_isnt_over_its_limit(self):
        self.book.add_bill({"name": "Electricity", "amount": 2000, "due": "2026-12-13", "every": "2 months"})
        self.book.set_budgets([{"category": "Utilities", "amount": 1000}])
        line = lambda: next(c for c in reports.overview(self.book)["categories"] if c["category"] == "Utilities")
        self.assertEqual((line()["left"], line()["extra"]), (200000, 100000))  # still to pay
        self.book.pay_bill(1)
        self.assertEqual((line()["left"], line()["extra_for"]), (0, ["Electricity"]))
        self.add(300, "Water")
        self.assertEqual(line()["left"], -30000)  # that is really too much

    def test_a_new_price_is_noticed(self):
        self.book.add_bill({"name": "Rent", "amount": 5000, "due": "2026-10-10"})
        self.add(5500, "Rent", date="2026-11-10")
        self.add(5500, "Rent", date="2026-12-10")
        [f] = [f for f in insights.facts(self.book) if f["id"].startswith("newprice")]
        self.book.change_bill(f["act"]["body"]["id"], f["act"]["body"])
        self.assertEqual(self.book.bills()[0]["amount"], 550000)


class MoneyOverTheMonths(Life):
    def test_a_salary_nobody_writes_down(self):
        self.plan(50000)
        self.add(20000, "Laptop repair")
        self.go("2027-01-02")
        left = self.book.leftover()
        self.assertEqual((left["total"], left["months"][0]["assumed"]), (3000000, True))
        self.book.month_income(45000, "2026-12")
        left = self.book.leftover()
        self.assertEqual((left["total"], left["months"][0]["assumed"]), (2500000, False))
        self.assertEqual(reports.overview(self.book, "2026-12")["pots"]["left"], 2500000)
        self.book.undo()
        self.book.month_income(0, "2026-12")  # nothing came in at all
        self.assertEqual(self.book.leftover()["total"], 0)

    def test_the_real_amount_and_taking_it_into_this_month(self):
        self.plan(50000)
        self.add(20000, "Fridge")
        goal = self.book.add_goal("Trip", 9000)["goal"]["id"]
        self.go("2027-01-02")
        before = self.pots()["left"]
        self.book.set_leftover(12000)
        self.book.use_leftover(4000)
        self.assertEqual((self.book.leftover()["total"], self.pots()["left"] - before, self.pots()["from_before"]), (800000, 4000, 4000))
        self.book.give_leftover(goal, 5000)
        self.assertEqual((self.book.leftover()["total"], self.pots()["left"] - before), (300000, 4000))
        self.assertRaisesRegex(ValueError, "only ₹3,000", self.book.use_leftover, 5000)
        self.assertTrue(insights.facts(self.book))
        self.add(10000, "Party")
        self.go("2027-02-01")  # January: 50,000 + 4,000 taken in - 10,000 spent
        self.assertEqual(self.book.leftover()["total"], 300000 + 4400000)

    def test_buying_a_goal_doesnt_hurt_the_month(self):
        self.plan(50000, 10000)
        goal = self.book.add_goal("Laptop", 40000, monthly=10000)["goal"]["id"]
        self.book.save_to_goal(goal, 40000)
        self.book.undo()
        for m in ("2026-09", "2026-10", "2026-11"):
            self.book.rows("SELECT 1")
            with sqlite3.connect(self.book.path) as con:
                con.execute("INSERT INTO moves (goal_id, amount, date) VALUES (?, 1000000, ?)", (goal, f"{m}-28"))
            con.close()
        self.book.put_all()
        before = self.pots()["left"]
        done = self.book.buy_goal(goal, 38500, "Shopping")
        self.assertEqual((self.pots()["left"], done["back"], self.book.goals(), self.book.finished()[0]["name"]), (before + 1500, 150000, [], "Laptop"))
        self.book.undo(done["change"])
        self.assertEqual((self.pots()["left"], self.book.goals()[0]["saved"]), (before, 4000000))
        self.assertEqual(self.book.buy_goal(goal, 41000)["from_month"], 100000)
        self.assertEqual(self.pots()["left"], before - 1000)

    def test_a_refund_comes_on_top(self):
        self.plan(50000)
        self.add(500, "Refund from Amazon", kind="income", category="Refund")
        self.assertEqual(self.pots()["comes_in"], 50500)
        self.add(50000, "Salary", kind="income")
        self.assertEqual((self.pots()["comes_in"], reports.overview(self.book)["income_open"]), (50500, 0))

    def test_a_gift_comes_on_top_but_a_salary_under_another_name_doesnt(self):
        self.plan(50000)
        self.add(2000, "Gift from grandma", kind="income", category="Other income")
        self.assertEqual((self.pots()["comes_in"], reports.overview(self.book)["income_open"]), (52000, 5000000))
        self.add(50000, "From the office", kind="income", category="Other income")
        self.assertEqual(self.pots()["comes_in"], 52000)

    def test_this_month_brought_less(self):
        self.plan(50000)
        self.book.month_income(30000)
        self.assertEqual((self.pots()["comes_in"], reports.overview(self.book)["income_open"]), (30000, 0))


if __name__ == "__main__":
    unittest.main()
