"""The planner's notebook (plugins/planner): plain words, repeats, to-dos, undo, two programs at once, a year of use.

No Hermes, no network. Run: python -m unittest tests.test_planner
"""
import calendar
import random
import sys
import tempfile
import threading
import types
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent / "plugins" / "planner"
package = types.ModuleType("planner_core")  # without __init__.py: that one talks to Hermes
package.__path__ = [str(PLUGIN)]
sys.modules.setdefault("planner_core", package)
from planner_core import book, dates, words  # noqa: E402

NOW = datetime(2026, 12, 25, 14, 10)  # a Friday


class Words(unittest.TestCase):
    def check(self, text, title, day=None, time="", remind=0, rep="", list_="", now=NOW):
        got = words.read(text, now, ("Personal", "College", "Home"))
        self.assertEqual((got["title"], got["date"], got["time"], got["remind"], got["rep"], got["list"]),
                         (title, day, time, remind if day else None, rep, list_), text)

    def test_days(self):
        for text, title, day in (
                ("return the books tomorrow", "Return the books", "2026-12-26"), ("Pay rent today", "Pay rent", "2026-12-25"),
                ("call Ravi day after tomorrow", "Call Ravi", "2026-12-27"), ("finish report by monday", "Finish report", "2026-12-28"),
                ("gym on friday", "Gym", "2027-01-01"), ("buy gift on 3 Jan", "Buy gift", "2027-01-03"), ("buy gift on Jan 3rd", "Buy gift", "2027-01-03"),
                ("exam 14 march 2027", "Exam", "2027-03-14"), ("exam on 2027-03-14", "Exam", "2027-03-14"), ("dentist 5/1", "Dentist", "2027-01-05"),
                ("dentist 05/01/2028", "Dentist", "2028-01-05"), ("pay rent on the 5th", "Pay rent", "2027-01-05"), ("send form by the 31st", "Send form", "2026-12-31"),
                ("renew card in 3 days", "Renew card", "2026-12-28"), ("renew card in two weeks", "Renew card", "2027-01-08"), ("renew card in a month", "Renew card", "2027-01-25"),
                ("clean room this weekend", "Clean room", "2026-12-26"), ("submit form end of month", "Submit form", "2026-12-31"), ("party 29 feb", "Party", "2028-02-29"),
                ("pay 5000 to Ravi on 10th", "Pay 5000 to Ravi", "2027-01-10"), ("birthday of Mia is on Feb 3", "Birthday of Mia", "2027-02-03"), ("plan trip next week", "Plan trip", "2027-01-01"), ("passport next month", "Passport", "2027-01-25"), ("pay fees due monday", "Pay fees", "2026-12-28")):
            self.check(text, title, day)

    def test_times(self):
        for text, title, day, time in (
                ("pay the hostel fees today at 6", "Pay the hostel fees", "2026-12-25", "18:00"), ("call mom at 9pm", "Call mom", "2026-12-25", "21:00"),
                ("call mom at 9", "Call mom", "2026-12-26", "09:00"), ("call mom 7:30 pm", "Call mom", "2026-12-25", "19:30"), ("call mom at 7.30pm", "Call mom", "2026-12-25", "19:30"),
                ("wake up 06:30", "Wake up", "2026-12-26", "06:30"), ("wake up at 06:00 tomorrow", "Wake up", "2026-12-26", "06:00"), ("lunch with Ann tomorrow at noon", "Lunch with Ann", "2026-12-26", "12:00"),
                ("take medicine tonight", "Take medicine", "2026-12-25", "20:00"), ("take medicine tomorrow morning", "Take medicine", "2026-12-26", "09:00"),
                ("take medicine tomorrow evening at 8", "Take medicine", "2026-12-26", "20:00"), ("run tomorrow morning at 6", "Run", "2026-12-26", "06:00"),
                ("check the oven in 20 minutes", "Check the oven", "2026-12-25", "14:30"), ("check the oven in half an hour", "Check the oven", "2026-12-25", "14:40"),
                ("join call in 11 hours", "Join call", "2026-12-26", "01:10"), ("movie 12 am tomorrow", "Movie", "2026-12-26", "00:00"), ("movie 12 pm tomorrow", "Movie", "2026-12-26", "12:00"),
                ("meet Sam on 12 jan 3pm-4pm", "Meet Sam", "2027-01-12", "15:00"), ("call dad at 8 tonight", "Call dad", "2026-12-25", "20:00"), ("submit it by 11:59 pm on sunday", "Submit it", "2026-12-27", "23:59"),
                ("meet at 14:10", "Meet", "2026-12-26", "14:10"), ("meet Priya tomorrow at 5 o'clock", "Meet Priya", "2026-12-26", "17:00")):
            self.check(text, title, day, time)

    def test_repeats(self):
        for text, title, day, time, rep in (
                ("water the plants every monday", "Water the plants", "2026-12-28", "", "week"), ("gym every mon, wed and fri at 7am", "Gym", "2026-12-26", "07:00", "days 0,2,4"),
                ("take vitamins every day at 8am", "Take vitamins", "2026-12-26", "08:00", "day"), ("journal every night", "Journal", "2026-12-25", "20:00", "day"),
                ("standup every weekday at 10:00", "Standup", "2026-12-26", "10:00", "weekdays"), ("pay rent every month on the 1st", "Pay rent", "2027-01-01", "", "month"),
                ("pay rent on the 31st every month", "Pay rent", "2026-12-31", "", "month"), ("car service every 6 months", "Car service", "2026-12-26", "", "6 months"),
                ("Ann's birthday 3 march every year", "Ann's birthday", "2027-03-03", "", "year"), ("call grandma every sunday at 6", "Call grandma", "2026-12-27", "18:00", "week"),
                ("clean desk weekly", "Clean desk", "2026-12-26", "", "week"), ("laundry every two weeks", "Laundry", "2026-12-26", "", "2 weeks")):
            day = {"days 0,2,4": "2026-12-28", "weekdays": "2026-12-28"}.get(rep, day)  # moved to the first day that fits
            self.check(text, title, day, time, 0, rep)

    def test_reminders_and_lists(self):
        self.check("remind me to pay the hostel fees tomorrow at 6, an hour before #college", "Pay the hostel fees", "2026-12-26", "18:00", 60, "", "College")
        self.check("report on monday at 10, remind me 1 day before", "Report", "2026-12-28", "10:00", 1440)
        self.check("report tomorrow no reminder", "Report", "2026-12-26", "", None)
        self.check("flight 3 jan 18:00 3 hours before", "Flight", "2027-01-03", "18:00", 180)
        self.check("fix the lamp #balcony_garden", "Fix the lamp", None, list_="Balcony garden")
        self.check("please remind me about the meeting tomorrow at 3pm", "The meeting", "2026-12-26", "15:00")

    def test_words_that_are_not_days_stay(self):
        for text, title in (("buy 2 apples", "Buy 2 apples"), ("read 1984", "Read 1984"), ("ask May about the trip", "Ask May about the trip"), ("the cat sat on my book", "The cat sat on my book"),
                            ("buy sun cream", "Buy sun cream"), ("sort the photos", "Sort the photos"), ("pay 1/2 of the bill #home", "Pay 1/2 of the bill"), ("look at 3/4 inch pipes", "Look at 3/4 inch pipes"),
                            ("order pizza for 4", "Order pizza for 4"), ("score 10-15 goals", "Score 10-15 goals"), ("call 98450 12345", "Call 98450 12345"), ("", ""), ("task", "Task"), ("buy present for the 3rd grade class", "Buy present for the 3rd grade class"), ("take the 5 train", "Take the 5 train"), ("remind me", "Remind me")):
            got = words.read(text, NOW, ("Home",))
            self.assertEqual((got["title"], got["date"]), (title, None), text)
        self.assertEqual(words.read("dinner on 32 dec", NOW)["date"], None)
        self.assertEqual(words.read("meet at 25:00", NOW)["time"], "")

    def test_never_fails(self):
        rng, bits = random.Random(4), "remind me to at in on every the by next 5 31 29 feb monday week day month 6pm 18:00 99:99 0/0 31/2 #x , an hour before end of half tonight 2099-99-99 no reminder ५ 🙂 may".split()
        for _ in range(20_000):
            text = " ".join(rng.choices(bits, k=rng.randint(0, 9)))
            got = words.read(text, NOW, ("Home",))
            if got["date"]:
                dates.day(got["date"])
            if got["time"]:
                dates.clock(got["time"])
            dates.repeat(got["rep"])
            self.assertFalse(got["time"] and not got["date"], text)


class Repeats(unittest.TestCase):
    def test_month_ends_and_leap_years(self):
        d, seen = date(2027, 1, 31), []
        for _ in range(13):
            d = dates.after(d, "month", 31, d)
            seen.append(d)
        self.assertEqual([x.day for x in seen], [calendar.monthrange(x.year, x.month)[1] for x in seen])
        self.assertEqual(dates.after(date(2028, 2, 29), "year", 29, date(2028, 2, 29)), date(2029, 2, 28))
        self.assertEqual(dates.after(date(2031, 2, 28), "year", 29, date(2031, 2, 28)), date(2032, 2, 29))

    def test_against_counting_day_by_day(self):
        rng = random.Random(1)
        for _ in range(3000):
            start, rep = date(2026, 1, 1) + timedelta(days=rng.randint(0, 1500)), rng.choice([*dates.REPEATS, "days 1,3", "days 6"])
            start = dates.fits(start, rep)
            than = start + timedelta(days=rng.choice([0, 0, 1, 40, 400, -30]))

            def hit(d):
                if rep in dates.DAYS:
                    return (d - start).days % dates.DAYS[rep] == 0
                if rep in dates.MONTHS:
                    n = (d.year - start.year) * 12 + d.month - start.month
                    return n % dates.MONTHS[rep] == 0 and d.day == min(start.day, calendar.monthrange(d.year, d.month)[1])
                return dates.fits(d, rep) == d
            want = max(start, than) + timedelta(days=1)
            while not hit(want):
                want += timedelta(days=1)
            self.assertEqual(dates.after(start, rep, start.day, than), want, (start, rep, than))

    def test_spelling(self):
        self.assertEqual([dates.repeat(x) for x in ("", None, "Week", "days 4,0,0", "days 0,1,2,3,4", "days 0,1,2,3,4,5,6")], ["", "", "week", "days 0,4", "weekdays", "day"])
        self.assertEqual([dates.says(x, date(2026, 12, 28)) for x in ("week", "days 0,2,4", "3 months", "")], ["Every Monday", "Every Monday, Wednesday and Friday", "Every 3 months", ""])
        for bad in ("days 7", "hourly", "days"):
            self.assertRaises(ValueError, dates.repeat, bad)


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root, self.clock = Path(self._tmp.name) / "storage", NOW
        self.p = book.Planner(self.root, now=lambda: self.clock)

    def tearDown(self):
        self._tmp.cleanup()

    def add(self, text, **more):
        return self.p.add([{"text": text, **more}])["todos"][0]

    def dump(self):
        return self.p._rows("SELECT * FROM todos ORDER BY id")


class Todos(Base):
    def test_add_find_and_order(self):
        for t in ("sort photos", "call mom at 9pm", "pay rent on the 5th #Home", "return books today", "dentist tomorrow at 10"):
            self.add(t)
        self.assertEqual([t["title"] for t in self.p.find()["todos"]], ["Call mom", "Return books", "Dentist", "Pay rent", "Sort photos"])
        self.assertEqual([t["title"] for t in self.p.find(start="2026-12-26", end="2026-12-31")["todos"]], ["Dentist"])
        self.assertEqual(self.p.find("RENT home")["total"], 1)
        self.assertEqual(self.p.find(list_="#home")["total"], 1)

    def test_fields_win_over_words(self):
        t = self.add("pay rent tomorrow at 6", time="07:15", remind=30, title="Rent")
        self.assertEqual((t["title"], t["date"], t["time"], t["remind_at"]), ("Rent", "2026-12-26", "07:15", "2026-12-26T06:45"))

    def test_the_day_from_a_field_reminds_too(self):
        self.assertEqual(self.add("call Ann", date="2026-12-30", time="17:00")["remind_at"], "2026-12-30T17:00")
        self.assertIsNone(self.add("call Ann no reminder", date="2026-12-30")["remind_at"])

    def test_late_and_reminder(self):
        a, b, c = self.add("x today"), self.add("y", date="2026-12-25", time="14:09"), self.add("z", date="2026-12-24")
        self.assertEqual([a["late"], b["late"], c["late"]], [False, True, True])
        self.assertEqual(a["remind_at"], "2026-12-25T09:00")
        self.assertIsNone(self.add("no day")["remind_at"])

    def test_change_only_what_is_given(self):
        t = self.add("pay rent tomorrow at 6 #Home", note="to Anil")
        got = self.p.change(t["id"], {"date": "2027-01-02"})["todos"][0]
        self.assertEqual((got["time"], got["list"], got["note"]), ("18:00", "Home", "to Anil"))
        got = self.p.change(t["id"], {"date": None})["todos"][0]  # no day: no time, repeat or reminder either
        self.assertEqual((got["date"], got["time"], got["remind"]), (None, "", None))
        self.assertIsNone(self.p.change(t["id"], {"title": "Pay rent"})["change"])  # nothing changed: nothing to undo

    def test_refuses(self):
        t = self.add("x tomorrow")
        for bad in ({"title": " "}, {"title": "a" * 201}, {"date": "2026-02-30"}, {"time": "24:00"}, {"rep": "hourly"}, {"remind": -1}, {"remind": True}, {"remind": "5"}, {"date": "0001-01-01"}):
            with self.assertRaises(ValueError, msg=bad):
                self.p.change(t["id"], bad)
        for bad in ([], {}, [{}], [{"title": "x", "time": "10:00"}], ["x"], [{"title": "x"}] * 51):
            with self.assertRaises(ValueError, msg=bad):
                self.p.add(bad)
        self.assertRaises(ValueError, self.p.done, [99])
        self.assertRaises(ValueError, self.p.delete, ["1"])
        self.assertRaises(ValueError, self.p.undo, 999)

    def test_all_or_nothing(self):
        before = self.dump()
        self.assertRaises(ValueError, self.p.add, [{"title": "good"}, {"title": ""}])
        a = self.add("a")
        self.assertRaises(ValueError, self.p.delete, [a["id"], 99])
        self.assertEqual(len(self.dump()), len(before) + 1)

    def test_repeating_moves_on_and_keeps_what_you_did(self):
        t = self.add("rent on the 31st every month")
        nxt = self.p.done([t["id"]])["next"][0]
        self.assertEqual((nxt["id"], nxt["date"]), (t["id"], "2027-01-31"))
        self.assertEqual(self.p.done([t["id"]])["next"][0]["date"], "2027-02-28")
        self.assertEqual(self.p.done([t["id"]])["next"][0]["date"], "2027-03-31")
        self.assertEqual(self.p.find(done=True)["total"], 3)

    def test_late_repeating_skips_what_is_over(self):
        t = self.add("vitamins every day at 8am")
        self.clock = datetime(2027, 1, 10, 9, 0)
        self.assertEqual(self.p.done([t["id"]])["next"][0]["date"], "2027-01-11")

    def test_undo_everything(self):
        t, r = self.add("a tomorrow"), self.add("b every day")
        for act in (lambda: self.p.done([t["id"], r["id"]]), lambda: self.p.delete([t["id"], r["id"]]), lambda: self.p.change(t["id"], {"title": "c", "date": None}), lambda: self.p.add([{"title": "d"}])):
            before = self.dump()
            change = act()["change"]
            self.assertNotEqual(self.dump(), before)
            self.p.undo(change)
            self.assertEqual(self.dump(), before)
            self.assertRaises(ValueError, self.p.undo, change)

    def test_undo_never_loses_a_newer_change(self):
        t = self.add("a")
        old = self.p.change(t["id"], {"title": "b"})["change"]
        self.p.change(t["id"], {"title": "c"})
        self.assertRaises(ValueError, self.p.undo, old)
        self.assertEqual(self.dump()[0]["title"], "c")

    def test_done_twice_and_back(self):
        t = self.add("a")
        self.p.done([t["id"]])
        self.assertIsNone(self.p.done([t["id"]])["change"])
        self.p.done([t["id"]], False)
        self.assertEqual(self.p.find()["total"], 1)

    def test_state_and_version(self):
        v = self.p.state()["version"]
        change = self.p.add([{"text": "a #Garden"}])["change"]
        s = self.p.state()
        self.assertGreater(s["version"], v)
        self.assertEqual(s["lists"][0], "Garden")
        self.p.undo(change)
        self.assertGreater(self.p.version(), s["version"])

    def test_clear_done(self):
        self.p.done([self.add("a")["id"]])
        self.add("b")
        self.p.clear_done()
        self.assertEqual((self.p.find(done=True)["total"], self.p.find()["total"]), (0, 1))

    def test_two_programs_at_once(self):
        errors = []

        def work(n):
            try:
                mine = book.Planner(self.root, now=lambda: self.clock)
                for i in range(15):
                    t = mine.add([{"title": f"{n}-{i}"}])["todos"][0]
                    if i % 3 == 0:
                        mine.done([t["id"]])
            except Exception as exc:
                errors.append(exc)
        threads = [threading.Thread(target=work, args=(n,)) for n in range(6)]
        [t.start() for t in threads], [t.join() for t in threads]
        self.assertEqual(errors, [])
        self.assertEqual(self.p.find(limit=500)["total"] + self.p.find(done=True)["total"], 90)


class AYear(Base):
    def test_a_year_of_use(self):
        """Every day somebody adds, ticks, moves, deletes and takes back. A plain list next to it must always agree."""
        rng, mirror = random.Random(7), {}
        self.clock = datetime(2027, 6, 1, 7, 0)

        def same():
            got = {t["id"]: (t["title"], t["date"], bool(t["done"])) for t in self.p.find(limit=5000)["todos"]}
            self.assertEqual(got, {k: v for k, v in mirror.items() if not v[2]})
        for n in range(370):
            self.clock += timedelta(days=1)
            today = self.clock.date().isoformat()
            for _ in range(rng.randint(0, 3)):
                kind, open_ = rng.random(), [k for k, v in mirror.items() if not v[2]]
                if kind < 0.5 or not open_:
                    rep = rng.choice(["", "", "", " every week", " every month"])
                    t = self.add(f"thing {n}{rep}", **({} if rep else {"date": rng.choice([None, today])}))
                    mirror[t["id"]] = (t["title"], t["date"], False)
                elif kind < 0.8:
                    k = rng.choice(open_)
                    result = self.p.done([k])
                    if result["next"]:
                        self.assertGreater(result["next"][0]["date"], today)
                        mirror[k] = (mirror[k][0], result["next"][0]["date"], False)
                    else:
                        mirror[k] = (*mirror[k][:2], True)
                elif kind < 0.9:
                    k = rng.choice(open_)
                    self.p.undo(self.p.delete([k])["change"])
                else:
                    k = rng.choice(open_)
                    self.p.delete([k])
                    del mirror[k]
            same()


if __name__ == "__main__":
    unittest.main()
