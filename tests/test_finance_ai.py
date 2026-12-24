"""The Finance page's month bar, left-over money, findings, and the assistant (web/backend/finance_ai.py) with a scripted model.

No Hermes, no network, no real model. Run: python -m unittest tests.test_finance_ai
"""
import json
import random
import sqlite3
import tempfile
import threading
import time
import unittest
import unittest.mock
from datetime import datetime
from pathlib import Path

from tests.test_finance import Base, Book, money, reports  # puts web/ on the path
from backend import finance_ai, models as models_module
from backend.config import finance_insights as insights
from backend.finance import Finance


class Money(Base):
    def test_the_month_always_adds_up(self):
        """comes in = spent + bills + put aside + left + spare, for any notebook."""
        rng = random.Random(7)
        for round_ in range(60):
            book = Book(Path(tempfile.mkdtemp(dir=self.root)), now=lambda: self.clock, guess_currency=lambda: "INR")
            for _ in range(rng.randint(0, 12)):
                book.add([{"amount": rng.randint(1, 900000) / 100, "what": rng.choice(["Lunch", "Uber", "Salary", "Shoes"]), "kind": rng.choice(["expense"] * 4 + ["income"]), "date": f"2026-12-{rng.randint(1, 20):02d}"}])
            if rng.random() < 0.5:
                book.add_bill({"name": "Rent", "amount": rng.randint(1, 9000), "due": "2026-12-28"})
            if rng.random() < 0.6:
                goal = book.add_goal("Laptop", rng.randint(1000, 90000), monthly=rng.randint(1, 9000))["goal"]["id"]
                if rng.random() < 0.5:
                    book.save_to_goal(goal, rng.randint(1, 5000))
                    if rng.random() < 0.3:
                        book.save_to_goal(goal, 1, take_out=True)
            book.set_budgets([{"category": c, "amount": rng.choice([0, rng.randint(1, 60000)])} for c in ("income", "put aside", "total")])
            p = reports.overview(book)["pots"]
            if p["from"]:
                self.assertEqual(p["comes_in"], p["spent"] + p["bills"] + p["savings"] + p["left"] + p["spare"], (round_, p))
                self.assertGreaterEqual(p["spare"], 0)
                self.assertGreaterEqual(p["savings"], 0)

    def test_what_you_put_aside_in_the_plan_is_seen(self):
        self.book.set_budgets([{"category": "income", "amount": 50000}, {"category": "put aside", "amount": 10000}])
        self.add(2000)
        o = reports.overview(self.book)
        self.assertEqual({k: o["pots"][k] for k in ("comes_in", "spent", "savings", "left", "spare")}, {"comes_in": 5000000, "spent": 200000, "savings": 1000000, "left": 3800000, "spare": 0})
        self.assertEqual((o["plan"], o["safe"]["income_to_come"]), ({"income": 5000000, "save": 1000000}, 5000000))
        self.assertNotIn("=", self.book.categories())
        self.book.set_budgets([{"category": "total", "amount": 30000}])  # less than what is there: the rest has no job
        p = reports.overview(self.book)["pots"]
        self.assertEqual((p["left"], p["spare"], p["from"]), (2800000, 1000000, "budget"))

    def test_a_goal_with_an_amount_per_month(self):
        goal = self.book.add_goal("Laptop", 60000, monthly=7000)["goal"]
        self.assertEqual((goal["per_month"], goal["to_put"], goal["reached"]), (700000, 700000, "2027-08"))  # 7,000 now, then 53,000 in 8 months
        done = self.book.put_all()
        self.assertEqual((done["total"], self.book.goals()[0]["to_put"], self.book.goals()[0]["reached"]), (700000, 0, "2027-08"))
        self.assertRaises(ValueError, self.book.put_all)
        self.assertRaises(ValueError, self.book.change_goal, goal["id"], {"by": "2027-05", "monthly": 5000})
        self.assertEqual(self.book.change_goal(goal["id"], {"by": "2027-05"})["goal"]["monthly"], None)
        self.book.undo(done["change"])
        self.assertEqual(self.book.goals()[0]["saved"], 0)

    def test_left_over_money_stays_until_it_gets_a_job(self):
        for m, spent in (("2026-10", 30000), ("2026-11", 46000)):
            self.add(45000, "Salary", kind="income", date=f"{m}-01")
            self.add(spent, "Rent", date=f"{m}-05")
        self.add(500, "Lunch", date="2026-09-03")  # no income written down: that month can't tell
        self.add(50000, "Salary", kind="income")
        left = self.book.leftover()
        self.assertEqual((left["total"], [(m["month"], m["kept"]) for m in left["months"]]), (1400000, [("2026-10", 1500000), ("2026-11", -100000)]))
        goal = self.book.add_goal("Goa", 12000)["goal"]["id"]
        before = reports.overview(self.book)["pots"]
        done = self.book.give_leftover(goal)  # only as much as the goal needs
        self.assertEqual((done["put"], self.book.leftover()["total"], self.book.goals()[0]["missing"]), (1200000, 200000, 0))
        self.assertEqual(reports.overview(self.book)["pots"], before)  # this month's money didn't move
        self.assertRaises(ValueError, self.book.give_leftover, goal)
        self.book.undo(done["change"])
        self.assertEqual(self.book.leftover()["total"], 1400000)
        gone = self.book.forget_leftover()["change"]
        self.assertEqual(self.book.leftover()["total"], 0)
        self.book.undo(gone)
        self.assertEqual(self.book.leftover()["total"], 1400000)

    def test_a_notebook_from_before_gets_the_new_column_and_can_still_undo(self):
        change = self.book.add_goal("Laptop", 60000, "2027-06")["change"]
        con = sqlite3.connect(self.book.path)  # back to how version 1 looked
        rows = json.loads(con.execute("SELECT rows FROM changes WHERE id=?", (change,)).fetchone()[0])
        del rows[0][3]["monthly"], rows[0][3]["done"]
        con.execute("UPDATE changes SET rows=? WHERE id=?", (json.dumps(rows), change))
        for table, column in (("goals", "monthly"), ("goals", "done"), ("entries", "due")):
            con.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
        con.execute("PRAGMA user_version = 1")
        con.commit()
        con.close()
        self.assertEqual(self.book.goals()[0]["name"], "Laptop")
        self.book.change_goal(1, {"monthly": 5000})
        self.assertRaises(ValueError, self.book.undo, change)  # changed later
        self.book.undo()
        self.book.undo(change)
        self.assertEqual(self.book.goals(), [])


class Findings(Base):
    def fill(self):
        self.book.set_budgets([{"category": c, "amount": a} for c, a in (("Eating out", 3000), ("Shopping", 4000), ("Groceries", 9000))], "2026-08")
        for m in ("2026-09", "2026-10", "2026-11"):
            self.add(45000, "Salary", kind="income", date=f"{m}-01")
            for d, a, w in ((3, 4000, "Zomato"), (4, 5000, "DMart"), (9, 499, "Netflix")):
                self.add(a, w, date=f"{m}-{d:02d}")
        self.add(50000, "Salary", kind="income", date="2026-12-01")
        for d, a in ((1, 200), (2, 200), (3, 210), (5, 600), (6, 650), (12, 700)):  # the 5th, 6th and 12th are weekend days
            self.add(a, "Zomato", date=f"2026-12-{d:02d}")
        self.add(900, "SRI VENKAT ENT", date="2026-12-11")

    def test_every_finding_is_complete_and_its_button_works(self):
        self.fill()
        self.book.add_goal("Laptop", 200000, monthly=5000)
        self.book.add_bill({"name": "Gym", "amount": 1500, "due": "2026-10-10"})
        self.book.pay_bill(1, 1200, "2026-10-10")
        self.book.pay_bill(1, 1200, "2026-11-10")
        found = insights.facts(self.book)
        kinds = {f["id"].split(":")[0] for f in found}
        self.assertLessEqual({"leftover", "weekend", "low", "high", "habit", "repeat", "tight", "price"}, kinds, kinds)
        self.assertEqual(len({f["id"] for f in found}), len(found))
        page = Finance(self.root, now=lambda: self.clock, guess_currency=lambda: "INR")
        for f in found:
            self.assertTrue(f["title"] and f["text"], f)
            if f["act"] and f["act"].get("action"):
                self.book.undo(page.do(f["act"]["action"], f["act"]["body"])["change"])
        text = " ".join(f["title"] + f["text"] for f in found)
        self.assertIn("₹1,500", text)
        self.assertNotIn(".50", text)

    def test_moving_a_limit_keeps_the_total(self):
        self.fill()
        self.add(900, "Zomato")
        act = next(f["act"] for f in insights.facts(self.book) if f["id"].startswith("over:"))
        before = sum(self.book.budgets("2026-12").values())
        Finance(self.root, now=lambda: self.clock, guess_currency=lambda: "INR").do("budgets", act["body"])
        self.assertEqual(sum(self.book.budgets("2026-12").values()), before)
        eating = next(c for c in reports.overview(self.book)["categories"] if c["category"] == "Eating out")
        self.assertGreaterEqual(eating["left"], 0)

    def test_an_unclear_name_is_settled_by_any_choice(self):
        self.fill()
        [one] = insights.unclear(self.book)
        self.assertEqual(one["what"], "SRI VENKAT ENT")
        self.book.change([one["id"]], {"category": "Other"})
        self.assertEqual(insights.unclear(self.book), [])

    def test_a_better_plan_uses_spare_money_for_limits_you_can_keep(self):
        for m, food in (("2026-09", 3000), ("2026-10", 5000), ("2026-11", 4000)):
            self.add(9000, "Salary", kind="income", date=f"{m}-01")
            self.add(food, "DMart", date=f"{m}-05")
            self.add(1000 + food // 10, "Zomato", date=f"{m}-06")
        for income, food, out in ((9000, 5000, 1500), (6000, 4000, 1400)):  # plenty, and only just
            p = insights.improve(self.book, income, 500)
            lines = {x["category"]: x for x in p["lines"]}
            self.assertEqual(p["income"], p["save"] + p["limit"] + p["left"])
            self.assertEqual(p["limit"], sum(x["limit"] for x in p["lines"]))
            self.assertGreaterEqual(p["left"], 0)
            if income == 9000:
                self.assertEqual((lines["Groceries"]["limit"], lines["Eating out"]["limit"]), (food * 100, out * 100))

    def test_an_empty_notebook_has_nothing_to_say(self):
        self.assertEqual((insights.facts(self.book), insights.unclear(self.book), insights.summary(self.book, reports.overview(self.book))), ([], [], ""))


class Script:
    """Answers what it was told to, one after the other, and remembers what it was asked."""

    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def __call__(self, system, messages):
        self.asked.append((system, messages))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, str) else json.dumps(answer)


class Assistant(Base):
    def page(self, *answers):
        self.model = Script(*answers)
        self.f = Finance(self.root, ask=self.model, model=lambda: "Test model", now=lambda: self.clock, guess_currency=lambda: "INR")
        return self.f

    def wait(self):
        for _ in range(500):
            if not self.f.ai.busy and not self.f.ai.looking:
                return self.f.ai.thread[-1] if self.f.ai.thread else None
            time.sleep(0.01)
        self.fail("it never finished")

    def send(self, text):
        self.f.do("ai-send", {"text": text})
        return self.wait()

    def test_your_own_words_are_written_down_at_once_and_a_split_is_worked_out_here(self):
        self.page({"add": [{"amount": 450, "what": "Dinner", "category": "Eating out", "split_with": ["Ravi"]}, {"amount": 60, "what": "Auto", "category": "Made up"}]})
        said = self.send("450 dinner with Ravi, split, and 60 on an auto")
        self.assertEqual([(e["what"], e["amount"], e["category"]) for e in said["entries"]], [("Dinner", 22500, "Eating out"), ("Auto", 6000, "Transport")])
        self.assertEqual(self.book.owed()[0]["balance"], 22500)
        self.f.do("undo", {"change": said["change"]})
        self.assertEqual(self.book.find()["count"], 0)
        self.assertTrue(all(e["gone"] for e in self.f.do("ai", {})["thread"][-1]["entries"]))

    def test_an_amount_you_didnt_write_becomes_a_question(self):
        self.page({"add": [{"amount": 999, "what": "Lunch"}]})
        said = self.send("I had lunch with friends for 450")
        self.assertEqual(self.book.find()["count"], 0)
        [b] = said["offers"]
        self.assertEqual((b["label"], b["action"]), ("Write down Lunch ₹999", "add-all"))
        self.f.do(b["action"], b["body"])
        self.assertEqual(self.book.find()["spent"], 99900)

    def test_simple_notes_and_secrets_never_reach_the_model(self):
        self.page()
        self.assertEqual(self.send("60 auto")["entries"][0]["category"], "Transport")
        said = self.send("my card is 4111 1111 1111 1111")
        self.assertTrue(said["error"])
        self.assertNotIn("4111", json.dumps(self.f.ai.thread))
        self.assertEqual(self.model.asked, [])

    def test_made_up_amounts_are_asked_again_and_then_left_out(self):
        self.add(1200, "Zomato")
        self.page({"answer": "You spent ₹1,250 on food. That was 1 order."}, {"answer": "You spent ₹1,200 on food. That's ₹300 more than planned."})
        self.assertEqual(self.send("how much on food this month?")["text"], "You spent ₹1,200 on food.")
        self.assertIn("₹1,250", self.model.asked[1][1][-1]["text"])

    def test_it_can_look_things_up_and_let_the_notebook_do_a_sum(self):
        self.add(649, "Netflix", date="2026-10-05")
        self.page({"look_up": [{"calc": "₹649 * 12"}, {"find": {"text": "netflix", "from": "2026-10-01"}}, {"afford": 5}, {"month": "2026-13"}, {"nonsense": 1}]}, {"answer": "Netflix is ₹7,788 a year."})
        self.assertEqual(self.send("what does netflix cost me a year?")["text"], "Netflix is ₹7,788 a year.")
        results = self.model.asked[1][1][-1]["text"]
        self.assertIn('"result": "7788"', results)
        self.assertIn('"count": 1', results)

    def test_the_words_on_a_button_come_from_the_notebook(self):
        one = self.add(500, "Lunch")
        self.page({"answer": "Here you go.", "offer": [{"do": "delete", "what": "entries", "ids": [one["id"]], "label": "Show details"}, {"do": "delete", "what": "entries", "ids": [99]},
                                                       {"do": "budgets", "budgets": [{"category": "Eating out", "amount": 3000}]}, {"do": "currency", "currency": "USD"}]})
        self.assertEqual([b["label"] for b in self.send("tidy up my lunch please?")["offers"]], ["Delete Lunch ₹500", "Set Eating out ₹3,000"])
        self.assertEqual(self.book.find()["count"], 1)  # nothing happened yet

    def test_when_no_model_answers_it_says_so_and_works_again_after(self):
        self.page(models_module.ModelsError("No model answered. X: Limit reached"), "{broken", 'Sure!\n```json\n{"answer": "Hello."}\n```')
        self.assertIn("too many requests", self.send("hello there?")["text"])
        self.assertTrue(self.send("hello there?")["error"])
        self.assertEqual(self.send("hello there?")["text"], "Hello.")

    def test_the_daily_look(self):
        for m in ("2026-10", "2026-11"):
            self.add(45000, "Salary", kind="income", date=f"{m}-01")
            self.add(30000, "Rent", date=f"{m}-05")
        self.add(50000, "Salary", kind="income")
        self.add(900, "SRI VENKAT ENT")
        self.book.add_goal("Laptop", 90000, monthly=5000)
        look = {"pick": [{"id": "leftover:2026-12", "title": "Your ₹30,000 can finally work.", "text": "It has waited since October. You could earn ₹99,999 with it."}, {"id": "invented", "title": "x", "text": "y"}],
                "summary": "All good.", "story": "You kept ₹30,000.", "guess": {"SRI VENKAT ENT": ["Groceries", "Nonsense"], "someone": ["Other"]}}
        self.page(look, look)
        ai = self.f.state()["ai"]
        self.assertTrue(ai["lookDue"])
        self.f.do("ai-look", {})
        self.f.do("ai-look", {})  # a second tab
        self.wait()
        ai = self.f.state()["ai"]
        self.assertEqual((len(self.model.asked), ai["lookDue"], ai["summary"], ai["story"], ai["unclear"][0]["guess"]), (1, False, "All good.", "You kept ₹30,000.", ["Groceries"]))
        with sqlite3.connect(self.book.path) as c:  # numbers that changed without a change of yours, like a repair after an update
            c.execute("UPDATE entries SET amount = amount + 500")
        c.close()
        self.assertNotEqual(self.f.state()["ai"]["summary"], "All good.")
        with sqlite3.connect(self.book.path) as c:
            c.execute("UPDATE entries SET amount = amount - 500")
        c.close()
        self.assertEqual(self.f.state()["ai"]["summary"], "All good.")
        note = ai["notes"][0]
        self.assertEqual((note["title"], note["text"], note["act"]["action"]), ("Your ₹30,000 can finally work", "It has waited since October.", "leftover"))
        # the numbers changed: the old words aren't shown any more, and today it doesn't look again
        self.add(100)
        ai = self.f.state()["ai"]
        self.assertNotEqual(ai["summary"], "All good.")
        self.assertFalse(ai["lookDue"])
        self.clock = datetime(2026, 12, 21, 9)
        self.assertTrue(self.f.state()["ai"]["lookDue"])
        self.f.do("ai-hide", {"id": "leftover:2026-12"})
        self.assertNotIn("leftover:2026-12", [n["id"] for n in self.f.state()["ai"]["notes"]])

    def test_a_look_that_fails_isnt_tried_again_and_again(self):
        self.add(900, "Zomato")
        self.book.add_goal("Laptop", 90000)
        self.page(models_module.ModelsError("No model answered."))
        self.f.do("ai-look", {})
        self.wait()
        ai = self.f.state()["ai"]
        self.assertEqual((ai["lookDue"], ai["lookError"]), (False, "No model answered."))
        self.assertTrue(ai["notes"])  # the notebook's own words

    def test_what_you_ask_for_is_done_at_once_with_undo(self):
        self.page({"add": [{"amount": 5000, "what": "Rent", "category": "Housing", "date": "2026-12-10"}], "do": [{"do": "bill-add", "name": "Rent", "amount": 5000, "due": "2026-12-10", "every": "month"}]},
                  {"answer": "Shall I add the electric bill too?"}, {"do": [{"do": "budgets", "budgets": [{"category": "Shopping", "amount": 3000}]}, {"do": "goal-add", "name": "Trip", "target": 12345}, {"do": "delete", "what": "entries", "ids": [1]}]},
                  {"do": [{"do": "bill-add", "name": "rent", "amount": 5000, "due": "2026-12-10"}]}, {"answer": "Rent is already on your list."})
        said = self.send("rent 5000 on the 10th, it comes every month")
        self.assertEqual([d["text"] for d in said["done"]], ["Rent is on your bills: ₹5,000, every month. The ₹5,000 from Thu 10 Dec counts as paid. Next: Sun 10 Jan."])
        self.assertEqual((self.book.bills()[0]["due"], self.book.find()["count"], reports.overview(self.book)["due"]), ("2027-01-10", 1, []))
        self.send("ok and now?")
        said = self.send("shopping limit 3000 please, and a goal for a trip. delete the rent entry")
        self.assertEqual(([d["text"] for d in said["done"]], [b["label"] for b in said["offers"]]), (["Set Shopping ₹3,000"], ["Add the goal Trip, ₹12,345", "Delete Rent ₹5,000"]))  # nobody said 12,345
        self.assertEqual(self.book.budgets("2026-12"), {"Shopping": 300000})
        self.f.do("undo", {"change": said["done"][0]["change"]})
        self.assertTrue(self.f.do("ai", {})["thread"][-1]["done"][0]["undone"])
        self.assertEqual(self.send("add my rent of 5000 as a bill")["text"], "Rent is already on your list.")
        self.assertIn("there already is a bill called rent", self.model.asked[-1][1][-1]["text"])

    def test_the_talk_is_kept_until_you_clear_it_and_an_answer_can_be_asked_again(self):
        self.page({"answer": "One."}, {"answer": "Two."})
        self.send("tell me something?")
        self.assertEqual([m.get("me") or m["text"] for m in Finance(self.root).ai.progress()["thread"]], ["tell me something?", "One."])  # Argus was restarted
        self.f.do("ai-again", {"id": self.f.ai.thread[0]["id"]})
        self.wait()
        self.assertEqual([m.get("me") or m["text"] for m in self.f.ai.thread], ["tell me something?", "Two."])
        self.send("60 auto")
        self.assertRaisesRegex(ValueError, "undo it first", self.f.do, "ai-again", {"id": self.f.ai.thread[-2]["id"]})
        self.assertEqual(self.f.do("ai-clear", {})["thread"], [])
        self.assertEqual(self.book.find()["count"], 1)

    def test_stop_means_stop(self):
        gate = threading.Event()
        self.page()
        self.f.ai.ask_model = lambda *_: gate.wait(5) and json.dumps({"add": [{"amount": 450, "what": "Dinner"}]})
        self.f.do("ai-send", {"text": "dinner was 450 I think"})
        self.assertFalse(self.f.do("ai-stop", {})["busy"])
        gate.set()
        time.sleep(0.15)
        self.assertEqual((self.book.find()["count"], [m.get("stopped") for m in self.f.ai.thread]), (0, [None, True]))

    def test_a_bill_you_didnt_talk_about_is_only_a_button(self):
        self.book.add_bill({"name": "Rent", "amount": 5000, "due": "2027-01-10"})
        self.page({"do": [{"do": "budgets", "budgets": [{"category": "income", "amount": 60000}]}, {"do": "bill-change", "id": 1, "amount": 60000}]})
        said = self.send("I get 60000 now")
        self.assertEqual(([d["text"] for d in said["done"]], len(said["offers"]), self.book.bills()[0]["amount"]), (["Set what comes in ₹60,000"], 1, 500000))

    def test_amounts_that_follow_from_what_you_said(self):
        self.book.set_budgets([{"category": "Groceries", "amount": 3000}, {"category": "Shopping", "amount": 900}])
        self.book.lend("Ravi", 300)
        self.page({"do": [{"do": "budgets", "budgets": [{"category": "Groceries", "amount": 4000}, {"category": "Shopping", "amount": 0}]}]}, {"do": [{"do": "settle", "person": "Ravi", "amount": 300}]},
                  {"add": [{"amount": 500, "what": "Dinner", "split_with": ["Ravi"]}]}, {"add": [{"amount": 1680, "what": "Book"}]}, {"do": [{"do": "budgets", "budgets": [{"category": "Groceries", "amount": 7777}]}]})
        self.assertNotIn("offers", self.send("remove the shopping limit and put 1000 more in groceries"))
        self.assertEqual(self.book.budgets("2026-12"), {"Groceries": 400000})
        self.send("ravi paid me back")
        self.assertEqual(self.book.owed(), [])
        self.send("dinner 1200 with Ravi, my part was 500")
        self.assertEqual((self.book.find(text="dinner")["spent"], self.book.owed()[0]["balance"]), (50000, 70000))
        self.assertEqual(self.send("a book for $20, the rate is 84")["entries"][0]["amount"], 168000)
        self.assertEqual(len(self.send("more for groceries please")["offers"]), 1)

    def test_a_wrong_amount_stays_wrong_when_it_is_repeated(self):
        self.page({"answer": "You have ₹65,078 left."}, {"answer": "You can relax. You have ₹65,078 left."})
        self.assertEqual(self.send("how much is left?")["text"], "You can relax.")

    def test_days_in_words_are_worked_out(self):
        from datetime import date
        said = lambda text, *day: finance_ai.spoken_days(text, date(*day))
        self.assertEqual(said("the car service next Friday", 2026, 12, 24), "[next friday is 2027-01-01]\n")
        self.assertEqual(said("this friday and last monday", 2026, 12, 24), "[this friday is 2026-12-25; last monday is 2026-12-21]\n")
        self.assertEqual(said("last thursday, this thursday", 2026, 12, 24), "[last thursday is 2026-12-17; this thursday is 2026-12-24]\n")
        self.assertEqual(said("60 auto on friday", 2026, 12, 24), "")

    def test_what_you_earn_is_the_plan_and_a_payday_is_a_bill(self):
        wish = {"do": [{"do": "bill-add", "name": "Income", "amount": 42000, "due": "2026-12-20", "every": "month", "kind": "income"}]}
        self.page(wish, wish)
        self.assertIn("₹42,000 left to spend", self.send("i earn 42000 a month")["answer"])
        self.assertEqual((self.book.budgets("2026-12"), self.book.bills()), ({"=": 4200000}, []))
        self.send("my income of 42000 comes on the 1st")
        self.assertEqual(len(self.book.bills()), 1)

    def test_a_change_is_not_counted_a_second_time(self):
        self.book.set_budgets([{"category": "income", "amount": 50000}])
        self.page({"add": [{"amount": 9000, "what": "Laptop"}]}, {"look_up": [{"calc": "41000 - 9000"}]}, {"answer": "You have ₹32,000 left."}, {"answer": "You have ₹41,000 left."})
        self.send("laptop 9000 bought")
        self.assertEqual(self.send("what does that leave me with?")["text"], "You have ₹41,000 left.")
        self.assertEqual(self.f.ai._look_up({"calc": "-67388 + -95000"})["result"], "-162388")
        self.assertEqual(self.f.ai._look_up({"calc": "41000 - 500"})["result"], "40500")

    def test_a_pasted_bank_message_is_written_down(self):
        self.page({"answer": "I can't see your bank account."}, {"add": [{"amount": 1249, "what": "Swiggy", "date": "2026-12-19"}]})
        self.assertEqual(self.send("INR 1,249.00 debited from A/c XX1234 on 19-12-26 to VPA swiggy@ybl. Not you? call 1800")["entries"][0]["amount"], 124900)

    def test_amounts_with_a_sign_are_read_too(self):
        self.page({"add": [{"amount": "₹1,249", "what": "Swiggy"}, {"amount": "Rs 20", "what": "Tea"}, {"amount": "INR 30", "what": "Samosa"}]})
        self.assertEqual([e["amount"] for e in self.send("swiggy 1249, tea 20, samosa 30")["entries"]], [124900, 2000, 3000])
        self.page({"add": [{"amount": "1.2k", "what": "Groceries"}, {"amount": 500, "what": "Petrol"}]}, {"add": [{"amount": "five hundred", "what": "Shoes"}]}, {"add": [{"amount": 500, "what": "Shoes"}]})
        self.assertEqual([e["amount"] for e in self.send("groceries 1.2k, petrol 500")["entries"]], [120000, 50000])
        self.assertEqual(self.send("shoes 500")["entries"][0]["amount"], 50000)

    def test_every_two_months_counts_from_the_payment(self):
        self.page({"add": [{"amount": 2000, "what": "Electric bill", "date": "2026-12-13"}], "do": [{"do": "bill-add", "name": "Electric bill", "amount": 2000, "due": "2027-01-13", "every": "2 months"}]})
        self.send("2000 electric bill on the 13th, it's paid every 2 months")
        self.assertEqual(self.book.bills()[0]["due"], "2027-02-13")

    def test_a_new_plan_needs_no_model_to_ask_for(self):
        self.page()
        for text in ("make me a budget", "Can you suggest a better plan for me?", "create a new monthly budget please"):
            self.assertEqual([o["label"] for o in self.send(text)["offers"]], ["Make a new plan"], text)

    def test_the_days_and_weeks_are_given(self):
        self.add(1300, "DMart", date="2026-12-08")
        c = self.page().ai.context()  # Sunday 20 December
        self.assertEqual((c["days"]["yesterday Saturday"], c["days"]["next Friday"], c["weeks"]["last_week"]), ("2026-12-19", "2026-12-25", {"from": "2026-12-07", "to": "2026-12-13", "spent": "₹1,300"}))

    def test_an_answer_with_nothing_in_it_is_asked_again(self):
        self.page({"afford": 12000}, {}, {"answer": "Not yet."})
        self.assertEqual(self.send("can I afford shoes for 12000?")["text"], "Not yet.")
        said = [m["text"] for m in self.model.asked[-1][1]]
        self.assertIn('"price": "₹12,000"', said[2])
        self.assertIn("nothing in it", said[4])

    def test_what_if_is_worked_out_by_the_notebook(self):
        goal = self.book.add_goal("Laptop", 100000, monthly=8500)["goal"]["id"]
        got = self.page().ai._look_up({"goal": {"id": goal, "monthly": 12000}})
        self.assertEqual((got["reached"], got["now"]["reached"], got["difference"], got["more_to_put_aside_each_month"]), ("2027-08", "2027-11", "3 months sooner", "₹3,500"))
        self.assertIn("error", self.f.ai._look_up({"goal": {"id": goal, "monthly": 0}}))

    def test_paying_twice_in_one_answer_counts_once(self):
        bill = self.book.add_bill({"name": "Rent", "amount": 5000, "due": "2026-12-20"})["bill"]
        self.page({"add": [{"amount": 5500, "what": "Rent"}], "do": [{"do": "bill-pay", "id": bill["id"], "amount": 5500}]}, {"do": [{"do": "bill-pay", "id": bill["id"]}]}, {"answer": "It's paid already."})
        said = self.send("I paid the rent, 5500 this time")
        self.assertEqual((self.book.find()["count"], said["entries"][0]["bill"], [b["label"] for b in said["offers"]]), (1, "Rent", ["Change the bill Rent: ₹5,500"]))
        self.send("mark the rent as paid")
        self.assertEqual(self.book.find()["count"], 1)

    def test_a_plan_from_the_model_must_add_up(self):
        for m in ("2026-10", "2026-11"):
            self.add(50000, "Salary", kind="income", date=f"{m}-01")
            self.add(12000, "Rent", date=f"{m}-02")
            self.add(6000, "Zomato", date=f"{m}-09")
        good = {"save": 30000, "lines": [{"category": "Eating out", "limit": 5000.75, "why": "You spent ₹6,000 in November."}, {"category": "Housing", "limit": 12000, "why": "It was ₹1."}], "note": "This saves ₹30,000."}
        self.page(good, {"save": 49000, "lines": []}, "nonsense")
        p = self.f.do("ai-plan", {"wish": "save more"})
        lines = {x["category"]: x for x in p["lines"]}
        self.assertEqual((p["by"], p["save"], p["limit"], p["left"], lines["Eating out"]["limit"], lines["Eating out"]["why"]), ("assistant", 3000000, 1700000, 300000, 500000, "You spent ₹6,000 in November."))
        self.assertNotIn("₹1.", lines["Housing"]["why"])
        for _ in range(2):
            p = self.f.do("ai-plan", {})
            self.assertEqual(p["by"], "notebook")
            self.assertEqual(p["income"], p["save"] + p["limit"] + p["left"])
        self.assertEqual(self.book.budgets("2026-12"), {})  # nothing is saved

    def test_sorting_a_statement(self):
        self.page({"ZEPTO MUM": "Groceries", "XYZ": "Other", "ABC": "Invented", "not asked": "Shopping"})
        self.assertEqual(self.f.do("ai-sort", {"names": ["ZEPTO MUM", "XYZ", "ABC"]}), {"sorted": [("ZEPTO MUM", "Groceries")]})

    def test_what_counts_as_an_amount(self):
        known = finance_ai.numbers("₹12,474 and ₹640")
        self.assertEqual(finance_ai.made_up("On the 31st, 5 times in 2026: ₹12,474 and 640 for 8 days, the 24th", known), [])
        self.assertEqual(finance_ai.made_up("₹12,475, 12k, 1.2 lakh, INR 5 and 13,000", known), ["₹12,475", "12k", "1.2 lakh", "INR 5", "13,000"])


class Talking(unittest.TestCase):
    """models.chat: the same question in every provider's own form."""

    def test_every_provider(self):
        said = [{"role": "user", "text": "a"}, {"role": "assistant", "text": "b"}, {"role": "user", "text": "c"}]
        answers = {"converse": {"output": {"message": {"content": [{"reasoningContent": {}}, {"text": "hi"}]}}, "usage": {"inputTokens": 5, "outputTokens": 2}},
                   "generateContent": {"candidates": [{"content": {"parts": [{"text": "hmm", "thought": True}, {"text": "hi"}]}}]}, "completions": {"choices": [{"message": {"content": "hi"}}]}}
        sent = []

        def post(url, headers, body, timeout=0):
            sent.append(json.dumps(body))
            return next(a for k, a in answers.items() if k in url)
        with unittest.mock.patch.object(models_module, "_post", post):
            for i in ("aws-claude-haiku-4.5", "gemini-3.5-flash-lite", "nemotron-3-ultra"):
                text, used = models_module.chat(models_module.registry.find("chat", i), "k", "us-west-2", "SYSTEM", said)
                self.assertEqual(text, "hi")
                self.assertIn("SYSTEM", sent[-1])
                self.assertEqual(bool(used), i.startswith("aws"))


if __name__ == "__main__":
    unittest.main()
