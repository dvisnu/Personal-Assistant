"""The Finance agent's plugin (plugins/finance): amounts, the notebook, undo, reports, statements, and the limits.

No Hermes, no network. Run: python -m unittest tests.test_finance
"""
import ast
import importlib.util
import json
import sys
import tempfile
import threading
import unittest
from datetime import date, datetime
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent / "plugins" / "finance"
sys.path.insert(0, str(PLUGIN.parents[1] / "web"))
spec = importlib.util.spec_from_file_location("finance_plugin", PLUGIN / "__init__.py", submodule_search_locations=[str(PLUGIN)])
finance = importlib.util.module_from_spec(spec)
sys.modules["finance_plugin"] = finance
spec.loader.exec_module(finance)
money, reports, statement, export = finance.money, finance.reports, finance.statement, finance.export
Book = finance.Book
CARD = "4111 1111 1111 1111"


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "storage"
        self.root.mkdir()
        self.clock = datetime(2026, 12, 20, 10, 0)
        self.book = Book(self.root, now=lambda: self.clock, guess_currency=lambda: "INR")

    def tearDown(self):
        self._tmp.cleanup()

    def add(self, amount, what="Lunch", **more):
        return self.book.add([{"amount": amount, "what": what, **more}])["entries"][0]

    def dump(self):
        """Everything in the notebook except the list of changes."""
        return {t: self.book.rows(f"SELECT * FROM {t}") for t in ("entries", "budgets", "bills", "goals", "moves", "people", "rules")}


class Amounts(unittest.TestCase):
    def test_reading_and_writing(self):
        for text, minor in (("1,00,000.50", 10000050), ("₹ 250", 25000), ("Rs. 99", 9900), (0.1, 10), (19.99, 1999), ("1.234,56", 123456), ("12,5", 1250), ("1,234", 123400)):
            self.assertEqual(money.parse(text, "INR"), minor, text)
        self.assertEqual([money.show(m, "INR") for m in (12345678900, 10000000, 99900, 5)], ["₹12,34,56,789", "₹1,00,000", "₹999", "₹0.05"])
        self.assertEqual((money.show(123456789, "USD"), money.show(-500, "JPY"), money.show(1500, "KWD")), ("$1,234,567.89", "-¥500", "KWD 1.500"))

    def test_nonsense_is_refused(self):
        for bad in ("", None, True, "abc", 0, -5, "-5", "nan", float("inf"), float("nan"), "1e999", 10**15, "2k", "1.5 lakh", "1e5", "12 34", "12abc34", "--5"):
            with self.assertRaises(ValueError, msg=repr(bad)):
                money.parse(bad, "INR")

    def test_the_31st_stays_the_31st(self):
        d, seen = date(2027, 1, 31), []
        for _ in range(3):
            d = money.months_later(d, 1, 31)
            seen.append(d.isoformat())
        self.assertEqual(seen, ["2027-02-28", "2027-03-31", "2027-04-30"])


class Secrets(Base):
    def test_cards_accounts_and_codes_never_get_in(self):
        for text in (f"paid with {CARD}", "4111-1111-1111-1111", "5555555555554444", "IBAN GB82 WEST 1234 5698 7654 32", "DE89370400440532013000", "my pin is 4821", "CVV 123", "otp: 554433"):
            with self.assertRaises(ValueError, msg=text) as e:
                self.add(100, text)
            self.assertNotRegex(str(e.exception), r"\d{4}")  # the refusal doesn't repeat it
            for call in (lambda: self.book.add_bill({"name": text, "amount": 1, "due": "2027-01-01"}), lambda: self.book.add_goal(text, 5), lambda: self.book.lend(text, 5),
                         lambda: self.book.add([{"amount": 5, "what": "x", "category": text, "new_category": True}])):
                self.assertRaises(ValueError, call)
        self.assertEqual(self.dump(), {t: [] for t in self.dump()})

    def test_ordinary_numbers_stay(self):
        self.assertEqual(self.add(50, "Room 204, pin code 560001")["what"], "Room 204, pin code 560001")
        self.assertEqual(self.add(50, "Recharge 9876543210")["what"], "Recharge …3210")

    def test_the_plugin_has_no_way_out(self):
        """No network, no other programs. If you need one of these here, stop: this agent must not have it."""
        allowed = {"__future__", "ast", "calendar", "contextlib", "threading", "csv", "ctypes", "datetime", "decimal", "hashlib", "importlib", "io", "json", "logging", "os", "pathlib", "re",
                   "sqlite3", "statistics", "sys", "typing", "money", "book", "reports", "export", "statement"}
        for path in PLUGIN.glob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""] if isinstance(node, ast.ImportFrom) else []
                for name in names:
                    self.assertIn(name.split(".")[0], allowed | {""}, f"{path.name} imports {name}")
                if isinstance(node, ast.Attribute):
                    self.assertNotIn(node.attr, ("system", "popen", "startfile", "spawnl"), path.name)


class Entries(Base):
    def test_category_from_words_and_from_your_corrections(self):
        self.assertEqual([self.add(1, w)["category"] for w in ("Swiggy order", "Uber to college", "Qwerty")], ["Eating out", "Transport", "Other"])
        first = self.add(300, "Gym Raj")
        self.book.change([first["id"]], {"category": "Personal care"})
        self.assertEqual(self.add(300, "GYM raj 44")["category"], "Personal care")

    def test_a_mistyped_category_isnt_a_new_one(self):
        with self.assertRaisesRegex(ValueError, "no category 'Grocerys'"):
            self.add(5, "x", category="Grocerys")
        self.assertEqual(self.add(5, "x", category="groceries")["category"], "Groceries")
        self.assertEqual(self.add(5, "x", category="cat food", new_category=True)["category"], "Cat food")
        self.assertEqual(self.add(5, "x", category="CAT FOOD")["category"], "Cat food")

    def test_all_or_nothing(self):
        with self.assertRaisesRegex(ValueError, "item 2.*Nothing was saved"):
            self.book.add([{"amount": 5, "what": "a"}, {"amount": -5, "what": "b"}])
        self.assertEqual(self.dump()["entries"], [])

    def test_no_future_no_unknown_currency(self):
        self.assertRaisesRegex(ValueError, "future", self.add, 5, date="2026-12-21")
        self.assertRaisesRegex(ValueError, "rate", self.add, 5, currency="USD")
        e = self.add(20, "Book", currency="usd", rate=84.5)
        self.assertEqual((e["amount"], e["what"]), (169000, "Book ($20)"))
        nowhere = Book(self.root / "..", now=lambda: self.clock, guess_currency=lambda: None)
        self.assertRaisesRegex(ValueError, "picks it on the Finance page", nowhere.add, [{"amount": 5, "what": "x"}])

    def test_the_same_twice_is_said(self):
        self.add(50, "Tea")
        self.assertEqual(len(self.book.add([{"amount": 50, "what": "tea"}])["maybe_twice"]), 1)

    def test_quick_notes(self):
        for text, want in (("250 auto to college", ("expense", 25000, "Auto to college", "Transport")), ("+5000 salary", ("income", 500000, "Salary", "Salary")), ("salary 5,000", ("income", 500000, "Salary", "Salary")),
                           ("tea at the station ₹12.50", ("expense", 1250, "Tea at the station", "Eating out")), ("500g rice 40", ("expense", 4000, "500g rice", "Groceries")), ("1.5k shoes", ("expense", 150000, "Shoes", "Shopping"))):
            e = self.book.quick(text)["entries"][0]
            self.assertEqual((e["kind"], e["amount"], e["what"], e["category"]), want)
        for bad in ("lunch", "250", ""):
            self.assertRaises(ValueError, self.book.quick, bad)

    def test_search_takes_words_as_they_are(self):
        self.add(5, "100% juice")
        self.add(7, "Juice bar")
        self.assertEqual([self.book.find(text=t)["count"] for t in ("juice", "100%", "%", "_", "bar juice", "' OR 1=1")], [2, 1, 1, 0, 1, 0])


class Split(Base):
    def test_only_your_share_counts_and_no_paisa_is_lost(self):
        e = self.add(1000, "Dinner", split_with=["Ravi", "Ann"])
        self.assertEqual((e["amount"], e["paid"]), (33334, 100000))
        self.assertEqual({p["person"]: p["balance"] for p in self.book.owed()}, {"Ravi": 33333, "Ann": 33333})
        self.assertEqual(reports.overview(self.book)["spent"], 33334)

    def test_somebody_else_paid(self):
        self.assertEqual(self.add(600, "Movie", split_with=["ravi", "Ann"], paid_by="Ravi")["amount"], 20000)
        self.assertEqual({p["person"]: p["balance"] for p in self.book.owed()}, {"Ravi": -20000})
        self.assertEqual(self.add(100, "Snack", paid_by="Ann")["amount"], 10000)  # Ann paid for something of yours: all of it is yours
        self.assertEqual({p["person"]: p["balance"] for p in self.book.owed()}, {"Ravi": -20000, "Ann": -10000})

    def test_own_share_given(self):
        self.assertEqual(self.add(900, "Cab", split_with=["Ravi"], my_share=300)["amount"], 30000)
        self.assertEqual(self.book.owed()[0]["balance"], 60000)
        self.assertRaises(ValueError, self.add, 100, "x", split_with=["Ravi"], my_share=200)

    def test_settle_is_not_income(self):
        self.add(1000, "Dinner", split_with=["Ravi"])
        self.assertEqual(self.book.settle("ravi", 200)["balance"], 30000)
        self.assertRaises(ValueError, self.book.settle, "Ravi", 400)
        self.assertEqual(self.book.settle("Ravi")["balance"], 0)
        self.assertRaisesRegex(ValueError, "nothing is open", self.book.settle, "Ravi")
        self.assertEqual(reports.overview(self.book)["income"], 0)

    def test_deleting_takes_the_debt_with_it_and_undo_brings_both_back(self):
        e = self.add(1000, "Dinner", split_with=["Ravi"])
        before = self.dump()
        done = self.book.delete("entries", [e["id"]])
        self.assertEqual((self.book.owed(), self.dump()["entries"]), ([], []))
        self.book.undo(done["change"])
        self.assertEqual(self.dump(), before)


class Undo(Base):
    def test_every_kind_of_change_can_be_taken_back(self):
        b = self.book
        e = self.add(100, "Tea")
        bill = b.add_bill({"name": "Rent", "amount": 9000, "due": "2026-12-25"})["bill"]["id"]
        goal = b.add_goal("Laptop", 60000, "2027-06")["goal"]["id"]
        b.lend("Ravi", 50)
        for do in (lambda: b.add([{"amount": 5, "what": "x"}, {"amount": 6, "what": "y", "split_with": ["Zoe"]}]), lambda: b.change([e["id"]], {"amount": 120, "category": "Groceries"}),
                   lambda: b.set_budgets([{"category": "total", "amount": 20000}, {"category": "Transport", "amount": 1000}]), lambda: b.pay_bill(bill), lambda: b.skip_bill(bill),
                   lambda: b.change_bill(bill, {"amount": 9500, "due": "2026-12-28"}), lambda: b.change_goal(goal, {"target": 70000}), lambda: b.save_to_goal(goal, 500),
                   lambda: b.settle("Ravi"), lambda: b.delete("bills", [bill]), lambda: b.delete("goals", [goal]), lambda: b.delete("entries", [e["id"]])):
            before = self.dump()
            change = do()["change"]
            self.assertNotEqual(self.dump(), before)
            b.undo(change)
            self.assertEqual(self.dump(), before)
            self.assertRaisesRegex(ValueError, "already undone", b.undo, change)

    def test_an_older_change_never_wipes_out_a_newer_one(self):
        first = self.book.add([{"amount": 100, "what": "Tea"}])
        self.book.change([first["entries"][0]["id"]], {"amount": 200})
        before = self.dump()
        self.assertRaisesRegex(ValueError, "changed later", self.book.undo, first["change"])
        self.assertEqual(self.dump(), before)
        self.book.undo()  # the newest: the correction
        self.book.undo(first["change"])
        self.assertEqual(self.dump()["entries"], [])

    def test_a_row_touched_twice_in_one_change(self):
        a, b = self.add(1, "Foo bar"), self.add(2, "foo BAR")
        before = self.dump()
        self.book.undo(self.book.change([a["id"], b["id"]], {"category": "Health"})["change"])
        self.assertEqual(self.dump(), before)

    def test_two_programs_at_once(self):
        def many():
            other = Book(self.root, now=lambda: self.clock, guess_currency=lambda: "INR")
            for _ in range(15):
                other.add([{"amount": 1, "what": "x"}])
        threads = [threading.Thread(target=many) for _ in range(4)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(self.book.find()["count"], 60)


class Bills(Base):
    def rent(self, **more):
        return self.book.add_bill({"name": "Rent", "amount": 9000, "due": "2026-12-31", "category": "Housing", **more})["bill"]

    def test_paying_writes_it_down_and_moves_the_day(self):
        done = self.book.pay_bill(self.rent()["id"])
        self.assertEqual((done["entry"]["category"], done["entry"]["amount"], done["next_due"]), ("Housing", 900000, "2027-01-31"))
        self.assertEqual(self.book.skip_bill(1)["next_due"], "2027-02-28")
        self.assertEqual(self.book.skip_bill(1)["next_due"], "2027-03-31")

    def test_one_off_ends(self):
        b = self.rent(every="once")
        self.assertIsNone(self.book.pay_bill(b["id"])["next_due"])
        self.assertEqual(self.book.bills(), [])
        self.assertRaisesRegex(ValueError, "ended", self.book.pay_bill, b["id"])

    def test_an_entry_that_is_a_bill_marks_it_paid(self):
        self.rent(due="2026-12-28")
        self.assertEqual(self.add(9200, "Paid rent")["bill"], "Rent")
        self.assertEqual(self.book.bills()[0]["due"], "2027-01-28")
        self.assertNotIn("bill", self.add(9200, "Paid rent"))  # January's isn't due yet
        self.assertNotIn("bill", self.add(100, "Rent a bike"))  # another amount

    def test_yearly_cost_and_repeating_payments(self):
        self.rent()
        for m in ("2026-10-05", "2026-11-05", "2026-12-05"):
            self.add(649, "NETFLIX.COM", date=m)
            self.add(100, "Tea", date=m)
        self.add(100, "Tea", date="2026-12-06")  # twice in a month: not a subscription
        got = reports.bills(self.book)
        self.assertEqual((got["per_year"], got["per_month"]), (9000 * 1200, 900000))
        self.assertEqual([(m["name"], m["per_year"]) for m in got["maybe"]], [("NETFLIX.COM", 649 * 1200)])
        self.book.add_bill({"name": "Netflix", "amount": 649, "due": "2027-01-05"})
        self.assertEqual(reports.bills(self.book)["maybe"], [])


class Reports(Base):
    def history(self):
        for m in ("2026-09", "2026-10", "2026-11"):
            self.add(30000, "Salary", kind="income", date=f"{m}-01")
            self.add(8000, "Room", category="Housing", date=f"{m}-02")
            self.add(6000, "Food", category="Groceries", date=f"{m}-10")
            self.add(9000, "Clothes", category="Shopping", date=f"{m}-20")

    def test_budget_counts_from_its_month(self):
        self.book.set_budgets([{"category": "Transport", "amount": 1000}], "2026-11")
        self.book.set_budgets([{"category": "Transport", "amount": 2000}])
        self.assertEqual([self.book.budgets(m).get("Transport") for m in ("2026-10", "2026-11", "2026-12", "2027-01")], [None, 100000, 200000, 200000])
        self.book.set_budgets([{"category": "Transport", "amount": 0}])
        self.assertEqual(self.book.budgets("2026-12"), {})

    def test_overview_adds_up(self):
        self.add(20000, "Salary", kind="income", date="2026-12-01")
        self.add(5000, "Food", category="Groceries", date="2026-12-10")
        self.add(3000, "To savings account", kind="transfer")
        self.book.add_bill({"name": "Rent", "amount": 8000, "due": "2026-12-28"})
        self.book.set_budgets([{"category": "Groceries", "amount": 6000}])
        goal = self.book.add_goal("Laptop", 12000, "2027-05-31")["goal"]
        self.assertEqual(goal["per_month"], 200000)  # December to May
        o = reports.overview(self.book)
        self.assertEqual((o["spent"], o["income"], o["left"]), (500000, 2000000, 1500000))
        self.assertEqual((o["safe"]["total"], o["safe"]["days_left"], o["safe"]["per_day"]), (500000, 12, 500000 // 12))
        self.book.save_to_goal(goal["id"], 2000)  # setting it aside doesn't change what is safe: it was already taken off
        self.assertEqual(reports.overview(self.book)["safe"]["total"], 500000)
        self.assertIn("Groceries: 83% used", " ".join(a["text"] for a in o["alerts"]))
        self.assertEqual(o["forecast"], 500000 + 800000 + 500000 * 11 // 20)
        self.book.set_budgets([{"category": "total", "amount": 15000}])  # now the budget is the smaller one
        self.assertEqual((reports.overview(self.book)["safe"]["because_of"], reports.overview(self.book)["safe"]["total"]), ("budget", 200000))

    def test_one_big_purchase_isnt_a_pace(self):
        for d in range(1, 11):
            self.add(100, "Tea", date=f"2026-12-{d:02d}")
        self.add(50000, "Laptop", date="2026-12-11")
        self.assertEqual(reports.overview(self.book)["forecast"], 5100000 + 100000 * 11 // 20)

    def test_an_empty_notebook_works(self):
        o = reports.overview(self.book)
        self.assertEqual((o["spent"], o["safe"], o["alerts"], o["before"]), (0, None, [], None))
        self.assertEqual(len(reports.trends(self.book)["months"]), 1)
        self.assertRaisesRegex(ValueError, "give the monthly income", reports.plan, self.book)
        self.assertEqual(reports.afford(self.book, 5)["answer"], "unknown")

    def test_plan_from_history_fits_the_income_and_spares_the_needs(self):
        self.history()
        p = reports.plan(self.book)
        self.assertEqual((p["income"], p["save"], p["saved"]), (3000000, 300000, False))
        by = {c["category"]: c["limit"] for c in p["categories"]}
        self.assertEqual(by, {"Housing": 800000, "Groceries": 600000, "Shopping": 900000})
        tight = reports.plan(self.book, income=25000, save=5000)
        by = {c["category"]: c["limit"] for c in tight["categories"]}
        self.assertEqual(by, {"Housing": 800000, "Groceries": 600000, "Shopping": 600000})
        self.assertGreaterEqual(tight["left"], 0)
        self.assertIn("can't work", " ".join(reports.plan(self.book, income=10000)["notes"]))
        self.assertEqual(self.book.budgets("2026-12"), {})  # only a suggestion

    def test_plan_without_history(self):
        self.book.add_bill({"name": "Hostel", "amount": 10000, "due": "2027-01-01"})
        p = reports.plan(self.book, income=30000)
        by = {c["category"]: c["limit"] for c in p["categories"]}
        self.assertEqual((by["Housing"], p["save"]), (1000000, 600000))
        self.assertEqual((p["limit"] + p["save"], p["left"]), (3000000, 0))
        self.assertIn("50/30/20", p["based_on"])

    def test_a_plan_never_spends_more_than_comes_in(self):
        p = reports.plan(self.book, income=50000)  # rounding each limit up made 40,700 of it
        self.assertEqual((p["limit"], p["save"], p["left"]), (4000000, 1000000, 0))
        self.assertEqual({c["category"]: c["limit"] // 100 for c in p["categories"]}, {"Housing": 12500, "Groceries": 5000, "Transport": 2500, "Utilities": 2000, "Health": 1750, "Phone & internet": 1250,
                                                                                    "Eating out": 5250, "Shopping": 4500, "Entertainment": 3000, "Personal care": 2250})
        p = reports.plan(self.book, income=5000000, save=10000)  # what isn't put aside is shared out, all of it
        self.assertEqual((p["limit"], p["save"], p["left"]), (498999800, 1000000, 200))  # 2 rupees: the paise cut from ten limits
        self.assertRaisesRegex(ValueError, "can't put aside", reports.plan, self.book, 100, 200)
        self.book.add_bill({"name": "Phone", "amount": 333.33, "due": "2027-01-01", "category": "Phone & internet"})
        with_history = Book(self.root.parent / "other", now=lambda: self.clock, guess_currency=lambda: "INR")
        with_history.root.mkdir()
        for m in ("2026-09", "2026-10", "2026-11"):
            with_history.add([{"amount": a, "what": "x", "category": c, "date": f"{m}-01"} for c, a in (("Groceries", 2555.55), ("Shopping", 7777), ("Eating out", 4449), ("Gifts", 950))])
        for book in (self.book, with_history):
            for income in [*range(4000, 120000, 1731), 50000.55, 99999.99]:
                for save in (None, 0, 1234.5):
                    p = reports.plan(book, income=income, save=save)
                    self.assertEqual(p["limit"] + p["save"] + p["left"], p["income"])
                    self.assertEqual(sum(c["limit"] for c in p["categories"]), p["limit"])
                    self.assertGreaterEqual(p["left"], 0, (income, save))
                    if book is self.book:  # only the small change of ten limits stays over
                        self.assertLess(p["left"], 1200, (income, save))

    def test_afford(self):
        self.history()
        self.add(30000, "Salary", kind="income", date="2026-12-01")
        self.assertEqual(reports.afford(self.book, 29000)["answer"], "yes")
        later = reports.afford(self.book, 50000)
        self.assertEqual((later["answer"], later["spare_per_month"], later["months_to_wait"], later["from_month"]), ("not this month", 700000, 3, "2027-03"))
        self.book.set_budgets([{"category": "Shopping", "amount": 1000}])
        self.assertEqual(reports.afford(self.book, 2000, "shopping")["answer"], "yes, but")

    def test_a_first_month_that_started_late_isnt_a_normal_month(self):
        self.add(500, "Tea", date="2026-11-25")
        self.assertEqual(reports.full_months(self.book, "2026-12"), [])


HDFC = """Statement of account,,,,,,
Account No : 50100123456789,,,,,,
Date,Narration,Chq./Ref.No.,Value Dt,Withdrawal Amt.,Deposit Amt.,Closing Balance
01/12/26,NEFT CR-ACME LTD-SALARY DEC-0000123456789,0000123456,01/12/26,,"50,000.00","75,000.00"
03/12/26,UPI/DR/434512345678/SWIGGY/YESB/swiggy@ybl,0000434512,03/12/26,"1,250.50",,"73,749.50"
05/12/26,ATM WDL CASH KORAMANGALA,0000,05/12/26,2000.00,,"71,749.50"
06/12/26,POS 411111XXXXXX1111 ZZQ STORES,0000,06/12/26,300.00,,"71,449.50"
06/12/26,POS 411111XXXXXX1111 ZZQ STORES,0000,06/12/26,300.00,,"71,149.50"
,,,,,,
Total,,,,3850.50,50000.00,
"""


class Statements(Base):
    def test_an_indian_bank(self):
        s = statement.look(self.book, HDFC.encode())
        self.assertEqual((s["new"], s["spent"], s["income"], s["own_accounts"], s["from"], s["to"], s["skipped_rows"]), (5, 185050, 5000000, 1, "2026-12-01", "2026-12-06", 1))
        self.assertEqual([(e["what"], e["category"], e["kind"]) for e in s["entries"]][1:3], [("Swiggy", "Eating out", "expense"), ("Atm Wdl Cash Koramangala", "Own accounts", "transfer")])
        self.assertEqual([(u["times"], u["amount"]) for u in s["unplaced"]], [(2, 60000)])
        self.assertEqual(self.book.find()["count"], 0)  # looking saves nothing

    def test_no_account_or_card_number_gets_through(self):
        text = f'Date,Description,Amount\n2026-12-01,"PAY {CARD} ACC 50100123456789 IBAN GB82WEST12345698765432 REF 123456789012",-5\n'
        s = statement.look(self.book, text.encode())
        statement.save(self.book, text.encode(), s["id"])
        self.assertNotRegex(json.dumps(self.book.rows("SELECT * FROM entries") + self.book.rows("SELECT * FROM changes")).replace("\\u2026", " "), r"\d{4} 1111|50100123|WEST1234|123456789")

    def test_a_card_the_bank_already_masked(self):
        rows = "\n".join(f'2026-12-0{n},"{t}",-5' for n, t in enumerate(("POS 411111XXXXXX1111 ZZQ STORES", "VISA XXXX-XXXX-XXXX-1111 ZZQ STORES", "ZZQ STORES **1111", "XXL SHIRTS 24"), 1))
        got = [e["what"] for e in statement.look(self.book, f"Date,Description,Amount\n{rows}\n".encode())["entries"]]
        self.assertEqual(sorted(got), ["Xxl Shirts 24", "Zzq Stores", "Zzq Stores", "Zzq Stores"])

    def test_other_ways_to_write_a_csv(self):
        german = "Buchungstag;Verwendungszweck;Betrag\n24.11.2026;Miete;-1.200,50\n25.11.2026;Gehalt;3.000,00\n".encode("cp1252")
        self.assertEqual([(r["date"], r["kind"], r["amount"]) for r in statement.read(german, "EUR", date(2026, 12, 20))["rows"]], [("2026-11-24", "expense", 120050), ("2026-11-25", "income", 300000)])
        us = "Transaction Date,Description,Amount\n11/24/2026,COFFEE,4.50\n12/02/2026,BOOKS,20.00\n"
        got = statement.read(us.encode("utf-16"), "USD", date(2026, 12, 20))
        self.assertEqual([(r["date"], r["kind"]) for r in got["rows"]], [("2026-11-24", "expense"), ("2026-12-02", "expense")])
        self.assertIn("minus", got["assumed"][0])
        typed = "Date\tDetails\tType\tAmount\n1 Dec 2026\tShop\tDR\t10.00\n02-Dec-26\tRefund\tCR\t4.00\n"
        self.assertEqual([(r["date"], r["kind"], r["amount"]) for r in statement.read(typed.encode(), "INR", date(2026, 12, 20))["rows"]], [("2026-12-01", "expense", 1000), ("2026-12-02", "income", 400)])
        self.assertIn("day/month", statement.read(b"Date,Payee,Amount\n01/02/2026,x,-5\n", "INR", date(2026, 12, 20))["assumed"][0])

    def test_what_isnt_a_statement_is_refused(self):
        for data in (b"PK\x03\x04zip", b"%PDF-1.7", b"hello", b"", b"Date,Amount\n,\n", b"\x00\x01\x02" * 50):
            self.assertRaises(ValueError, statement.look, self.book, data)

    def test_taking_it_over_twice_adds_nothing(self):
        s = statement.look(self.book, HDFC.encode())
        statement.save(self.book, HDFC.encode(), s["id"])
        again = statement.look(self.book, HDFC.encode())
        self.assertEqual((again["new"], again["already_there"]), (0, 5))
        self.assertRaisesRegex(ValueError, "already in the notebook", statement.save, self.book, HDFC.encode(), again["id"])

    def test_what_you_typed_yourself_isnt_added_again(self):
        self.add(1250.50, "Pizza with Ann", date="2026-12-01", split_with=["Ann"])  # the bank writes the whole amount, two days later
        self.assertEqual(statement.look(self.book, HDFC.encode())["already_there"], 1)

    def test_only_what_was_shown_is_saved(self):
        s = statement.look(self.book, HDFC.encode())
        changed = HDFC.replace("300.00", "900.00")
        self.assertRaisesRegex(ValueError, "Look at it again", statement.save, self.book, changed.encode(), s["id"])
        self.assertRaisesRegex(ValueError, "Look at it again", statement.save, self.book, HDFC.encode(), s["id"], {"ZZQ": "Gifts"})
        self.assertRaisesRegex(ValueError, "Look at it again", statement.save, self.book, HDFC.encode(), "")

    def test_your_categories_are_remembered_and_one_undo_takes_all_back(self):
        self.book.add_bill({"name": "Salary", "amount": 50000, "due": "2026-12-01", "kind": "income"})
        before = self.dump()
        s = statement.look(self.book, HDFC.encode(), {"zzq stores": "gifts"})
        done = statement.save(self.book, HDFC.encode(), s["id"], {"zzq stores": "gifts"})
        self.assertEqual((done["written"], done["bills_paid"], self.book.guess("ZZQ STORES 9")), (5, ["Salary"], "Gifts"))
        self.book.undo(done["change"])
        self.assertEqual(self.dump(), before)

    def test_only_a_csv_inside_storage(self):
        (self.root / ".finance").mkdir(exist_ok=True)
        (self.root / ".finance" / "x.csv").write_text("a")
        (self.root.parent / "out.csv").write_text("a")
        (self.root / "note.md").write_text("a")
        for bad in ("../out.csv", "..\\out.csv", "C:/Windows/win.ini", "C:out.csv", "/etc/passwd", "\\\\server\\x.csv", ".finance/x.csv", "note.md", "gone.csv", "", "note.csv:hidden"):
            self.assertRaises(ValueError, statement.resolve, self.root, bad)


class Export(Base):
    def test_files_for_excel_and_for_reading(self):
        self.add(99.5, '=HYPERLINK("http://evil","x")')
        self.add(50, "Tea | biscuits")
        first, second = export.write(self.book), export.write(self.book)
        self.assertEqual(first["files"], ["finance/2026-12.csv", "finance/2026-12 report.md"])
        self.assertEqual(second["files"][0], "finance/2026-12 (2).csv")  # never replaces a file
        text = (self.root / first["files"][0]).read_text(encoding="utf-8-sig")
        self.assertIn("\"'=HYPERLINK", text)  # text, not a formula
        self.assertIn("99.50", text)
        self.assertIn("| Eating out | ₹50 |", (self.root / first["files"][1]).read_text(encoding="utf-8"))
        self.assertRaises(ValueError, export.write, self.book, "2025-01")


class Context:
    def __init__(self, **settings):
        self.settings, self.tools, self.hooks = settings, {}, {}

    def get_config(self, key):
        return self.settings.get(key)

    def register_tool(self, name, toolset, schema, handler, **kw):
        self.tools[name] = (toolset, handler)

    def register_hook(self, event, fn):
        self.hooks[event] = fn


class Wiring(Base):
    """As Hermes uses it: tools, and the question before a big change. The real clock."""

    def setUp(self):
        super().setUp()
        self.ctx = self.load(root=str(self.root))
        Book(self.root, guess_currency=lambda: "INR").set_currency("INR")

    def load(self, **settings):
        ctx = Context(**settings)
        finance.register(ctx)
        return ctx

    def call(self, tool, ctx=None, turn="t1", yes=True, **args):
        """What Hermes does: hook first, then the tool, unless the user said no."""
        ctx = ctx or self.ctx
        self.asked = ctx.hooks["pre_tool_call"](tool, args, session_id="s", turn_id=turn)
        if self.asked and (self.asked["action"] == "block" or not yes):
            return self.asked
        return json.loads(ctx.tools[tool][1](args, session_id="s"))

    def test_tools_match_the_manifest_and_the_page(self):
        listed = (PLUGIN / "plugin.yaml").read_text(encoding="utf-8").split("provides_tools: [")[1].split("]")[0].split(", ")
        self.assertEqual(sorted(self.ctx.tools), sorted(listed))
        self.assertEqual({t for t, _ in self.ctx.tools.values()}, {"finance"})
        from backend.agents import TOOLSETS
        self.assertEqual(sorted(TOOLSETS["finance"]), sorted(listed))

    def test_writing_down_doesnt_ask_and_amounts_come_back_as_text(self):
        self.call("money_budget", budgets=[{"category": "Eating out", "amount": 1000}])
        got = self.call("money_add", entries=[{"amount": 850, "what": "Pizza", "category": "Eating out"}])
        self.assertIsNone(self.asked)
        self.assertEqual((got["saved"][0]["amount"], got["limits"][0]["left"], got["limits"][0]["percent"]), ("₹850", "₹150", 85))
        for tool in ("money_overview", "money_trends", "money_bills", "money_plan", "money_list"):
            self.assertNotIn("85000", json.dumps(self.call(tool)), tool)

    def test_delete_asks_with_the_name_and_a_no_is_final(self):
        entry = self.call("money_add", entries=[{"amount": 850, "what": "Ravi's pizza"}])["saved"][0]["id"]
        no = self.call("money_delete", yes=False, what="entries", ids=[entry])
        self.assertEqual((no["action"], no["message"].split("\n")[0].split(", 20")[0]), ("approve", "delete from your finance notebook: 'Ravi’s pizza, ₹850"))
        self.assertEqual(self.call("money_delete", what="entries", ids=[entry])["action"], "block")  # the same request again
        self.assertEqual(self.call("money_list")["count"], 1)
        self.assertEqual(self.call("money_delete", turn="t2", what="entries", ids=[entry])["deleted"][0].split(",")[0], "Ravi's pizza")

    def test_without_the_question_nothing_is_deleted(self):
        entry = self.call("money_add", entries=[{"amount": 850, "what": "Pizza"}])["saved"][0]["id"]
        got = json.loads(self.ctx.tools["money_delete"][1]({"what": "entries", "ids": [entry]}, session_id="s"))
        self.assertIn("permission step didn't run", got["error"])
        self.assertEqual(self.call("money_list")["count"], 1)

    def test_a_yes_is_for_that_delete_only(self):
        ids = [e["id"] for e in self.call("money_add", entries=[{"amount": n, "what": f"Thing {n}"} for n in (1, 2)])["saved"]]
        self.call("money_delete", what="entries", ids=[ids[0]])
        self.call("money_delete", what="entries", ids=[ids[1]])
        self.assertEqual(self.asked["action"], "approve")  # asked again

    def test_many_corrections_at_once_ask(self):
        ids = [e["id"] for e in self.call("money_add", entries=[{"amount": n, "what": "Thing"} for n in range(1, 8)])["saved"]]
        self.call("money_change", ids=ids[:5], category="Gifts")
        self.assertIsNone(self.asked)
        self.call("money_change", turn="t2", ids=ids, category="Health")
        self.assertIn("change in your finance notebook: '7 entries'", self.asked["message"])

    def test_statement_from_storage_asks_before_saving(self):
        (self.root / "bank.csv").write_text("Date,Payee,Amount\n2025-12-01,Zed,-40\n2025-12-02,Boss,900\n", encoding="utf-8")
        seen = self.call("money_import", file="bank.csv")
        self.assertIsNone(self.asked)
        self.assertTrue(seen["nothing_saved_yet"])
        done = self.call("money_import", file="bank.csv", save_id=seen["save_id"])
        self.assertIn("add to your finance notebook: '2 payments from a statement'", self.asked["message"])
        self.assertEqual(done["written"], 2)
        self.assertIn("Look at it again", self.call("money_import", turn="t2", file="bank.csv", save_id="nonsense")["error"])

    def test_wrong_calls_are_explained_not_asked_about(self):
        for tool, args in (("money_delete", {"what": "entries", "ids": [99]}), ("money_delete", {"what": "changes", "ids": [1]}), ("money_delete", {}), ("money_add", {}), ("money_add", {"entries": ["x"]}),
                           ("money_bill", {"action": "pay"}), ("money_goal", {"action": "x"}), ("money_people", {}), ("money_afford", {}), ("money_import", {}), ("money_undo", {"change": 999})):
            got = self.call(tool, **args)
            self.assertIsNone(self.asked, tool)
            self.assertIn("error", got, tool)

    def test_argus_must_delegate_and_no_folder_means_no_notebook(self):
        self.assertIn("profile='finance'", self.call("money_add", self.load(root=str(self.root), delegate_to="finance"), entries=[{"amount": 1, "what": "x"}])["error"])
        self.assertIn("isn't configured", self.call("money_list", self.load())["error"])

    def test_the_other_agents_cant_see_the_notebook(self):
        self.call("money_add", entries=[{"amount": 1, "what": "x"}])
        from backend.config import fs, kb
        store = fs.FileStore(self.root)
        self.assertEqual(store.list("", True)["entries"], [])
        for op in (lambda: store.read(".finance/finance.db"), lambda: store.delete(".finance"), lambda: store.move(".finance", "x")):
            self.assertRaises(ValueError, op)
        self.assertTrue(kb.is_hidden((self.root / ".finance" / "finance.db"), self.root))


if __name__ == "__main__":
    unittest.main()
