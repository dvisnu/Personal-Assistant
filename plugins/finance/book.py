"""The notebook: one SQLite file, every change to it, and undo.

SQLite because two programs use it at the same time (Hermes for the agent, web/server.py for the page): it
makes one wait for the other, and a crash never leaves half a change.

Every change goes through _Change, which remembers each row before and after in `changes`. So undo works the
same for everything, also for a delete or a whole bank statement, and a deleted row isn't lost.
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Callable, Optional

if __package__:
    from . import money
else:  # tests
    import money

FOLDER, FILE = ".finance", "finance.db"  # hidden: the File agent, search and the Drive backup leave it alone
EXPENSE = ("Groceries", "Eating out", "Housing", "Utilities", "Phone & internet", "Transport", "Health", "Education", "Shopping",
           "Entertainment", "Subscriptions", "Personal care", "Travel", "Gifts", "Fees & taxes", "Other")
INCOME = ("Salary", "Allowance", "Freelance", "Refund", "Interest", "Other income")
NEEDS = {"Groceries", "Housing", "Utilities", "Phone & internet", "Transport", "Health", "Education", "Fees & taxes"}
KINDS = ("expense", "income", "transfer")  # transfer = between your own accounts: not spending
TRANSFER = "Own accounts"
ALL = "*"  # the budget for the whole month
EARN, SAVE = "=", "+"  # kept like limits, because they count from a month on too: what normally comes in, and what to put aside
WHOLE = (ALL, EARN, SAVE)  # not categories
NAMED = {ALL: (ALL, "total", "all", "overall", "whole month"), EARN: (EARN, "income"), SAVE: (SAVE, "put aside", "set aside")}
EVERY = {"once": 0, "week": 7, "2 weeks": 14, "month": 1, "2 months": 2, "3 months": 3, "6 months": 6, "year": 12}
MAX_ITEMS = 50

# Words that say what something was, for statements and quick notes. What you correct yourself always wins.
HINTS = {
    "Groceries": "grocery groceries supermarket bigbasket blinkit zepto dmart instamart kirana tesco lidl aldi walmart costco vegetables milk fruit fruits eggs bread rice chicken",
    "Eating out": "swiggy zomato restaurant cafe coffee starbucks lunch dinner breakfast pizza dominos mcdonalds kfc burger tea snacks canteen biryani dosa juice icecream restaurant bakery ubereats doordash deliveroo",
    "Transport": "uber ola rapido auto taxi cab bus metro train petrol fuel diesel parking toll fastag lyft shell",
    "Housing": "rent hostel mortgage landlord",
    "Utilities": "electricity electric power water gas bescom",
    "Phone & internet": "airtel jio vodafone recharge internet wifi mobile broadband phone",
    "Subscriptions": "netflix spotify prime hotstar youtube icloud chatgpt claude disney subscription",
    "Shopping": "headphones earphones laptop camera watch bag backpack amazon flipkart myntra ajio ikea clothes shoes dress shirt jeans kurta saree utensils furniture meesho decathlon",
    "Health": "pharmacy medicine doctor hospital apollo medplus dentist gym clinic",
    "Education": "tuition college school course udemy coursera books exam stationery",
    "Entertainment": "movie cinema pvr inox bookmyshow concert steam game",
    "Travel": "hotel flight airbnb irctc makemytrip indigo booking hostelworld",
    "Personal care": "salon haircut barber shampoo soap",
    "Gifts": "gift gifts present",
    "Fees & taxes": "fee fees charges tax penalty",
}
SALARY = {"Salary": "salary payroll wages", "Refund": "refund cashback reversal", "Interest": "interest", "Allowance": "allowance pocket"}

TABLES = {  # table -> its key
    "entries": "id", "budgets": "id", "bills": "id", "goals": "id", "moves": "id", "people": "id", "rules": "word", "settings": "name"}
SCHEMA = """
CREATE TABLE entries (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, amount INTEGER NOT NULL, paid INTEGER, date TEXT NOT NULL,
  category TEXT NOT NULL, what TEXT NOT NULL, bill_id INTEGER, source TEXT NOT NULL, created TEXT NOT NULL, due TEXT);
CREATE INDEX by_date ON entries(date);
CREATE TABLE budgets (id TEXT PRIMARY KEY, category TEXT NOT NULL, month TEXT NOT NULL, amount INTEGER NOT NULL);
CREATE TABLE bills (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, kind TEXT NOT NULL, amount INTEGER NOT NULL, category TEXT NOT NULL,
  every TEXT NOT NULL, due TEXT NOT NULL, anchor INTEGER NOT NULL, active INTEGER NOT NULL);
CREATE TABLE goals (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, target INTEGER NOT NULL, by TEXT, monthly INTEGER, done TEXT);
CREATE TABLE moves (id INTEGER PRIMARY KEY AUTOINCREMENT, goal_id INTEGER NOT NULL, amount INTEGER NOT NULL, date TEXT NOT NULL);
CREATE TABLE people (id INTEGER PRIMARY KEY AUTOINCREMENT, person TEXT NOT NULL, amount INTEGER NOT NULL, date TEXT NOT NULL, what TEXT NOT NULL,
  entry_id INTEGER);
CREATE TABLE rules (word TEXT PRIMARY KEY, category TEXT NOT NULL);
CREATE TABLE settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE changes (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, label TEXT NOT NULL, rows TEXT NOT NULL, undone INTEGER NOT NULL DEFAULT 0);
PRAGMA user_version = 3;
"""
NEWER = {1: ("ALTER TABLE goals ADD COLUMN monthly INTEGER",),  # what a notebook of that version still needs
         2: ("ALTER TABLE entries ADD COLUMN due TEXT", "ALTER TABLE goals ADD COLUMN done TEXT")}  # due: the day of the bill it paid
VERSION = 3

EARLY = {"week": 3, "2 weeks": 6}  # so many days before its day a payment still counts for that bill, else 10
LATE = 45  # and so many days after it
STILL_OPEN = 14  # a bill from an earlier month counts as "still to pay" for so many days. After that we ask what happened
SPARSE = {"Refund", "Interest"}  # comes on top of what normally comes in


def on_top(planned: int, sparse: int, other: int) -> int:
    """What of a month's income is extra. A small "Other income" is a gift; one that is half the plan or more is the salary itself."""
    return sparse + (other if other * 2 < planned else 0)


# Words that say nothing about which bill it is
FILLER = set("bill bills payment paid pay pays my our the a an for of to on in this last month months monthly every rs inr due new "
             "jan feb mar apr may jun jul aug sep sept oct nov dec january february march april june july august september october november december".split())


def _key(text: str) -> list[str]:
    all_ = money.words(text).split()
    return [w for w in all_ if w not in FILLER] or all_


def _alike(a: str, b: str) -> bool:
    """electric and electricity are the same word here."""
    n = min(len(a), len(b))
    return a == b or n >= 5 and a[:n] == b[:n]


def _named(options, name: str) -> Optional[str]:
    return next((o for o in options if o.lower() == name.lower()), None)


class _Change:
    """Writes rows and remembers how they were."""

    def __init__(self, con: sqlite3.Connection):
        self.con, self.rows = con, []

    def _row(self, table: str, key) -> Optional[dict]:
        row = self.con.execute(f"SELECT * FROM {table} WHERE {TABLES[table]} = ?", (key,)).fetchone()
        return dict(row) if row else None

    def put(self, table: str, row: dict):
        """Adds the row, or replaces the one with its key. Returns the key."""
        key = row.get(TABLES[table])
        before = self._row(table, key) if key is not None else None
        row = {**(before or {}), **row}
        if row == before:
            return key
        done = self.con.execute(f"INSERT OR REPLACE INTO {table} ({','.join(row)}) VALUES ({','.join('?' * len(row))})", list(row.values()))
        key = done.lastrowid if key is None else key
        self.rows.append([table, key, before, self._row(table, key)])
        return key

    def drop(self, table: str, key) -> None:
        before = self._row(table, key)
        if before:
            self.con.execute(f"DELETE FROM {table} WHERE {TABLES[table]} = ?", (key,))
            self.rows.append([table, key, before, None])


class Book:
    def __init__(self, root: Path, now: Callable[[], datetime] = datetime.now, guess_currency: Callable[[], Optional[str]] = money.windows_currency):
        """root: the storage folder. The file is made at the first use."""
        self.root, self.path, self.now, self.guess_currency = Path(root), Path(root) / FOLDER / FILE, now, guess_currency
        self._here = threading.local()  # the connection of reading(), per thread

    @property
    def today(self) -> date:
        return self.now().date()

    @contextmanager
    def _open(self, write: bool = False):
        self.path.parent.mkdir(exist_ok=True)
        con = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        con.row_factory = sqlite3.Row
        try:
            if con.execute("PRAGMA user_version").fetchone()[0] == 0:
                con.execute("BEGIN IMMEDIATE")
                if con.execute("PRAGMA user_version").fetchone()[0] == 0:  # the other program may have been first
                    for statement in SCHEMA.split(";"):
                        con.execute(statement)
                con.execute("COMMIT")
            if con.execute("PRAGMA user_version").fetchone()[0] < VERSION:
                con.execute("BEGIN IMMEDIATE")
                for old in range(con.execute("PRAGMA user_version").fetchone()[0], VERSION):
                    for statement in NEWER[old]:
                        con.execute(statement)
                    if old == 2:
                        self._heal(con)
                    con.execute(f"PRAGMA user_version = {old + 1}")
                con.execute("COMMIT")
            con.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield con
            con.execute("COMMIT")
        except BaseException:
            if con.in_transaction:
                con.execute("ROLLBACK")
            raise
        finally:
            con.close()

    @contextmanager
    def reading(self):
        """Everything read inside comes from the same moment, over one connection. Don't write inside."""
        if getattr(self._here, "con", None):
            yield
            return
        with self._open() as con:
            self._here.con = con
            try:
                yield
            finally:
                self._here.con = None

    def rows(self, sql: str, *args) -> list[dict]:
        con = getattr(self._here, "con", None)
        if con:
            return [dict(r) for r in con.execute(sql, args)]
        with self._open() as con:
            return [dict(r) for r in con.execute(sql, args)]

    def _change(self, label: str, work: Callable[[_Change], object]) -> tuple[int, object]:
        """Everything in `work` happens, or nothing. Returns (number for undo, what work returned)."""
        currency = self.currency()
        with self._open(write=True) as con:
            c = _Change(con)
            if not con.execute("SELECT 1 FROM settings WHERE name='currency'").fetchone():
                con.execute("INSERT INTO settings VALUES ('currency', ?)", (currency,))  # not part of the change: undo keeps it
            result = work(c)
            once: dict = {}  # a row changed twice counts as one step, or undo couldn't check it
            for table, key, before, after in c.rows:
                once[table, key] = [table, key, once[table, key][2] if (table, key) in once else before, after]
            done = con.execute("INSERT INTO changes (at, label, rows) VALUES (?,?,?)", (self.now().isoformat(timespec="seconds"), label, json.dumps(list(once.values()), ensure_ascii=False)))
            return done.lastrowid, result

    # ---------------------------------------------------------------- settings

    def currency(self) -> str:
        saved = self.rows("SELECT value FROM settings WHERE name='currency'")
        code = saved[0]["value"] if saved else self.guess_currency()
        if not code:
            raise ValueError("no currency is set yet: the user picks it on the Finance page")
        return code

    def set_currency(self, code: str) -> dict:
        """Only the name changes. Amounts aren't converted."""
        code = money.currency_code(code)
        saved = self.rows("SELECT value FROM settings WHERE name='currency'")
        used = any(self.rows(f"SELECT 1 FROM {t} LIMIT 1") for t in ("entries", "budgets", "bills", "goals", "people"))
        if used and saved and money.decimals(code) != money.decimals(saved[0]["value"]):
            raise ValueError(f"{code} counts in other small units than {saved[0]['value']}, so the amounts you already have would be wrong")
        with self._open(write=True) as con:
            con.execute("INSERT OR REPLACE INTO settings VALUES ('currency', ?)", (code,))
        return {"currency": code}

    def note(self, name: str, default=None):
        """Something the page keeps for itself (what the assistant noticed). Not part of your money, so undo leaves it alone."""
        saved = self.rows("SELECT value FROM settings WHERE name=?", name)
        return json.loads(saved[0]["value"]) if saved else default

    def keep(self, name: str, value) -> None:
        if name == "currency":
            raise ValueError("use set_currency")
        with self._open(write=True) as con:
            con.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (name, json.dumps(value, ensure_ascii=False)))

    def newest_change(self) -> int:
        """Goes up with every change, also with an undo."""
        found = self.rows("SELECT COALESCE(MAX(id), 0) AS a, COALESCE(SUM(undone), 0) AS b FROM changes")[0]
        return found["a"] * 1000 + found["b"]

    def show(self, minor: int) -> str:
        return money.show(minor, self.currency())

    # ---------------------------------------------------------------- categories

    def categories(self, kind: str = "expense") -> list[str]:
        if kind == "transfer":
            return [TRANSFER]
        known = list(EXPENSE if kind == "expense" else INCOME)
        own = self.rows("SELECT DISTINCT category FROM entries WHERE kind=? UNION SELECT DISTINCT category FROM bills WHERE kind=? ORDER BY 1", kind, kind)
        if kind == "expense":
            own += self.rows("SELECT DISTINCT category FROM budgets WHERE category NOT IN (?,?,?)", *WHOLE)
        return known + sorted({r["category"] for r in own} - set(known))

    def category(self, kind: str, name, new: bool = False) -> str:
        text = money.clean(name, "category", 40)
        found = _named(self.categories(kind), text)
        if found or (new and text and text not in WHOLE):
            return found or text[:1].upper() + text[1:]
        raise ValueError(f"there is no category '{text}'. Use one of: {', '.join(self.categories(kind))}. Or, if the user asked for a new one, say new_category: true")

    def guess(self, what: str, kind: str = "expense") -> Optional[str]:
        """Your own corrections first, then the word list."""
        text = money.words(what)
        have = set(text.split())
        rules = sorted(self.rows("SELECT word, category FROM rules"), key=lambda r: -len(r["word"]))
        for r in rules:
            if set(r["word"].split()) <= have and r["category"] in self.categories(kind):
                return r["category"]
        hints = HINTS if kind == "expense" else SALARY if kind == "income" else {}
        return next((c for c, h in hints.items() if have & set(h.split())), None)

    # ---------------------------------------------------------------- entries

    def _entry(self, item: dict) -> dict:
        """Checks one item. Returns the row, plus what it does to people and bills."""
        if not isinstance(item, dict):
            raise ValueError("each item must be an object")
        kind = str(item.get("kind") or "expense").lower()
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {', '.join(KINDS)}")
        home = self.currency()
        what = money.clean(item.get("what"), "what")
        code = money.currency_code(item.get("currency") or home)
        if code != home:
            if not item.get("rate"):
                raise ValueError(f"the notebook is in {home}. For {code}, give rate: how much {home} one {code} costs. Never guess it")
            rate, there = money.number(item["rate"]), money.number(item.get("amount"))
            amount = money.parse(there * rate, home)
            what = f"{what} ({money.show(money.parse(there, code), code)})".strip()
        else:
            amount = money.parse(item.get("amount"), home)
        when = money.day(item.get("date"), self.today)
        if when > self.today:
            raise ValueError(f"{when} is in the future. For something still to come use a bill (money_bill)")
        given = item.get("category")
        category = TRANSFER if kind == "transfer" else self.category(kind, given, bool(item.get("new_category"))) if given else self.guess(what, kind) or ("Other" if kind == "expense" else "Other income")
        row = {"kind": kind, "amount": amount, "paid": None, "date": when.isoformat(), "category": category, "what": what or category,
               "bill_id": None, "due": None, "source": str(item.get("source") or "chat")}
        debts: list[tuple[str, int]] = []
        others = item.get("split_with") or []
        others = [others] if isinstance(others, str) else others
        payer = money.clean(item.get("paid_by"), "paid_by", 40)
        if payer.lower() in ("me", "i", "user", "myself"):
            payer = ""
        others = list({p.lower(): p for p in (money.clean(o, "name", 40) for o in others) if p}.values())
        if others or payer:
            if kind != "expense":
                raise ValueError("only an expense can be split")
            if payer and _named(others, payer) is None and others:
                others.append(payer)
            if item.get("my_share") not in (None, ""):
                mine = money.parse(item["my_share"], home, zero=True)
                if mine > amount:
                    raise ValueError("my_share is more than the whole amount")
            else:
                mine = amount - amount // (len(others) + 1) * len(others)  # what can't be divided is yours
            if payer:
                debts = [(payer, -mine)]
            else:
                each, extra = divmod(amount - mine, len(others))
                debts = [(p, each + (1 if i < extra else 0)) for i, p in enumerate(others)]
                row["paid"] = amount
            row["amount"] = mine
        return {"row": row, "debts": [(self.person(p), a) for p, a in debts if a]}

    def person(self, name: str) -> str:
        text = money.clean(name, "name", 40)
        if not text:
            raise ValueError("the person's name is missing")
        known = [r["person"] for r in self.rows("SELECT DISTINCT person FROM people")]
        return _named(known, text) or text[:1].upper() + text[1:]

    @staticmethod
    def names_it(bill: dict, row: dict, text: str = "") -> bool:
        """Is this entry a payment of that bill, going by its words and amount? "Rent" and "paid my house rent for dec" are."""
        if bill["kind"] != row["kind"]:
            return False
        name, said = _key(bill["name"]), _key(row["what"])
        more = said + (_key(text) if text else [])
        all_in = lambda a, b: bool(a) and all(any(_alike(x, y) for y in b) for x in a)
        low, high = sorted((bill["amount"], row["paid"] or row["amount"]))
        if all_in(name, said) and all_in(said, name):  # the same words: the amount may differ, like electricity does
            return high * 2 <= low * 5
        return (all_in(name, more) or all_in(said, name)) and (high - low) * 4 <= bill["amount"]

    def slot(self, bill: dict, day: date, back: bool = False) -> Optional[date]:
        """The due day a payment on `day` is for: the last one until then, or one that is nearly there.
        back: also days before the one that is due next."""
        until, due, found = date.fromordinal(day.toordinal() + EARLY.get(bill["every"], 10)), date.fromisoformat(bill["due"]), None
        if due <= until:
            found = self.dates(bill, until)[-1]
        elif back and bill["every"] != "once":
            for n in range(1, 600):
                d = date.fromordinal(due.toordinal() - n * EVERY[bill["every"]]) if "week" in bill["every"] else money.months_later(due, -n * EVERY[bill["every"]], bill["anchor"])
                if d <= until:
                    found = d
                    break
        return found if found and (day - found).days <= LATE else None

    def link(self, planned: list[dict]) -> None:
        """Finds the bill an entry pays. One entry per due day. Earlier days nobody wrote down are passed over."""
        open_bills = {b["id"]: b for b in self.bills()}
        for p in sorted(planned, key=lambda p: p["row"]["date"]):
            row = p["row"]
            for b in open_bills.values():
                due = self.slot(b, date.fromisoformat(row["date"])) if b["active"] and self.names_it(b, row, p.get("text", "")) else None
                if due:
                    p["bill"] = b
                    row.update(bill_id=b["id"], due=due.isoformat())
                    b.update(self._after(b, due))  # the next payment in this list is for the next day
                    break

    def paid_before(self, row: dict) -> Optional[dict]:
        """An entry that already paid the same bill around that day."""
        day = date.fromisoformat(row["date"])
        for b in self.rows("SELECT * FROM bills WHERE kind=?", row["kind"]):
            if self.names_it(b, row):
                for e in self.rows("SELECT * FROM entries WHERE bill_id=? ORDER BY date DESC LIMIT 3", b["id"]):
                    if abs((date.fromisoformat(e["date"]) - day).days) <= EARLY.get(b["every"], 10):
                        return e
        return None

    def adopt(self, bill: dict, entries: list[dict]) -> list[tuple[dict, date]]:
        """Entries written down before the bill was: (entry, the due day it paid). bill["due"] moves on past them."""
        taken: dict[date, dict] = {}
        for e in entries:
            day = date.fromisoformat(e["date"])
            due = self.slot(bill, day, back=True) if e["bill_id"] is None and self.names_it(bill, e) else None
            if due and (due not in taken or abs((day - due).days) < abs((date.fromisoformat(taken[due]["date"]) - due).days)):
                taken[due] = e
        out = [(e, due) for due, e in sorted(taken.items())]
        while out and bill["active"] and date.fromisoformat(bill["due"]) in taken:
            bill.update(self._after(bill))
        if out and bill["active"] and out[-1][1] > date.fromisoformat(bill["due"]):
            bill.update(self._after(bill, out[-1][1]))
        return out

    def _heal(self, con) -> None:
        """Version 2 counted a bill as unpaid if its payment was written down before the bill was."""
        entries = [dict(r) for r in con.execute("SELECT * FROM entries WHERE bill_id IS NULL")]
        for row in con.execute("SELECT * FROM bills WHERE active=1").fetchall():
            bill = dict(row)
            if bill["every"] == "once":
                continue
            found = self.adopt(bill, entries)
            for e, due in found:
                con.execute("UPDATE entries SET bill_id=?, due=? WHERE id=?", (bill["id"], due.isoformat(), e["id"]))
                e["bill_id"] = bill["id"]
            if found:
                category = found[-1][0]["category"] if bill["category"] == "Other" else bill["category"]
                con.execute("UPDATE bills SET due=?, active=?, category=? WHERE id=?", (bill["due"], bill["active"], category, bill["id"]))

    def _write(self, c: _Change, planned: list[dict]) -> list[dict]:
        out = []
        for p in planned:
            row, bill = {**p["row"], "created": self.now().isoformat(timespec="seconds")}, p.get("bill")
            if bill:
                c.put("bills", {"id": bill["id"], "due": bill["due"], "active": bill["active"]})
            key = c.put("entries", row)
            for name, amount in p.get("debts", []):
                c.put("people", {"person": name, "amount": amount, "date": row["date"], "what": row["what"], "entry_id": key})
            out.append({"id": key, **row, **({"bill": bill["name"]} if bill else {})})
        return out

    def add(self, items: list) -> dict:
        """All items, or none if one is wrong."""
        items = items if isinstance(items, list) else [items]
        if not 1 <= len(items) <= MAX_ITEMS:
            raise ValueError(f"give 1 to {MAX_ITEMS} items")
        planned = []
        for n, item in enumerate(items, 1):
            try:
                planned.append(self._entry(item))
            except ValueError as exc:
                raise ValueError(f"item {n}: {exc}. Nothing was saved" if len(items) > 1 else str(exc)) from None
        same = [p["row"] for p in planned if self.rows("SELECT 1 FROM entries WHERE date=? AND kind=? AND amount=? AND lower(what)=lower(?)",
                                                       p["row"]["date"], p["row"]["kind"], p["row"]["amount"], p["row"]["what"])]
        self.link(planned)
        same += [r for p in planned if not p.get("bill") and p["row"] not in same and (r := self.paid_before(p["row"]))]
        first = planned[0]["row"]
        label = f"{first['what']}, {self.show(first['amount'])}" + (f" and {len(planned) - 1} more" if len(planned) > 1 else "")
        change, entries = self._change(f"Added {label}", lambda c: self._write(c, planned))
        return {"change": change, "entries": entries, "maybe_twice": [f"{r['what']}, {self.show(r['amount'])}, {r['date']}" for r in same]}

    def quick(self, text: str) -> dict:
        """'250 auto to college' or '+5000 salary', without an AI. The first number is the amount."""
        text = money.clean(text, "note")
        m = re.search(r"(?<![\w.,])([+-]?)\s*(?:rs\.?|[₹$€£¥])?\s*(\d[\d.,]*)(k)?(?![\w.,])", text, re.I)
        if not m:
            raise ValueError("Start with the amount, like: 250 auto to college")
        what = re.sub(r"^(?:on|for|at)\s+", "", money.tidy(text[:m.start()] + " " + text[m.end():]), flags=re.I)
        if not what:
            raise ValueError("Say what it was for, like: 250 auto to college")
        kind = "income" if m[1] == "+" or (self.guess(what) is None and self.guess(what, "income")) else "expense"
        amount = money.number(m[2].rstrip(".,")) * (1000 if m[3] else 1)
        return self.add([{"amount": str(amount), "what": what[:1].upper() + what[1:], "kind": kind, "source": "page"}])

    def get(self, table: str, ids) -> list[dict]:
        ids = ids if isinstance(ids, list) else [ids]
        try:
            ids = list(dict.fromkeys(int(i) for i in ids))
        except (TypeError, ValueError):
            raise ValueError("ids must be numbers") from None
        if not ids:
            raise ValueError("say which one: its id is missing")
        found = {r["id"]: r for r in self.rows(f"SELECT * FROM {table} WHERE id IN ({','.join('?' * len(ids))})", *ids)}
        gone = [i for i in ids if i not in found]
        if gone:
            raise ValueError(f"nothing has the id {', '.join(map(str, gone))}: look it up first")
        return [found[i] for i in ids]

    def change(self, ids, fields: dict) -> dict:
        """The same new values for every entry in ids. A new category is remembered for next time."""
        rows, fields = self.get("entries", ids), {k: v for k, v in fields.items() if v not in (None, "")}
        if not fields:
            raise ValueError("say what to change: amount, what, category, date or kind")
        new = []
        for r in rows:
            kind = str(fields.get("kind") or r["kind"]).lower()
            if kind not in KINDS:
                raise ValueError(f"kind must be one of {', '.join(KINDS)}")
            split = self.rows("SELECT 1 FROM people WHERE entry_id=?", r["id"])
            if split and ("amount" in fields or kind != r["kind"]):
                raise ValueError(f"'{r['what']}' is split with somebody: delete it and add it again with the right amount")
            after = dict(r, kind=kind)
            if "amount" in fields:
                after["amount"] = money.parse(fields["amount"], self.currency())
            if "what" in fields:
                after["what"] = money.clean(fields["what"], "what")
            if "date" in fields:
                when = money.day(fields["date"], self.today)
                if when > self.today:
                    raise ValueError(f"{when} is in the future")
                after["date"] = when.isoformat()
            if kind == "transfer":
                after["category"] = TRANSFER
            elif "category" in fields:
                after["category"] = self.category(kind, fields["category"], bool(fields.get("new_category")))
            elif kind != r["kind"]:
                after["category"] = self.guess(after["what"], kind) or ("Other" if kind == "expense" else "Other income")
            new.append(after)

        def work(c: _Change):
            for old, r in zip(rows, new):
                if r["kind"] != old["kind"] and r["bill_id"]:
                    self._unpay(c, old)
                    r.update(bill_id=None, due=None)
                c.put("entries", r)
                word = money.words(r["what"])
                if "category" in fields and r["kind"] != "transfer" and word and word != money.words(r["category"]):
                    c.put("rules", {"word": word, "category": r["category"]})
            return new
        change, _ = self._change(f"Changed {new[0]['what']}" + (f" and {len(new) - 1} more" if len(new) > 1 else ""), work)
        return {"change": change, "entries": new, "before": rows}

    def delete(self, what: str, ids) -> dict:
        """what: entries, bills or goals. An entry takes its split with it, a goal the money put into it."""
        if what not in ("entries", "bills", "goals"):
            raise ValueError("what must be entries, bills or goals")
        rows = self.get(what, ids)

        def work(c: _Change):
            for r in sorted(rows, key=lambda r: r.get("date") or "", reverse=True):
                if what == "entries" and r["bill_id"]:
                    self._unpay(c, r)
                for table, link in {"entries": [("people", "entry_id")], "goals": [("moves", "goal_id")]}.get(what, []):
                    for child in c.con.execute(f"SELECT id FROM {table} WHERE {link}=?", (r["id"],)).fetchall():
                        c.drop(table, child["id"])
                c.drop(what, r["id"])
        name = rows[0].get("what") or rows[0].get("name")
        change, _ = self._change(f"Deleted {name}" + (f" and {len(rows) - 1} more" if len(rows) > 1 else ""), work)
        return {"change": change, "deleted": rows}

    def _unpay(self, c: _Change, entry: dict) -> None:
        """The payment is gone, so its bill is due again. Not if a later one is already paid."""
        bill = c._row("bills", entry["bill_id"])
        if not bill:
            return
        slot = date.fromisoformat(entry["due"]) if entry["due"] else self.slot(bill, date.fromisoformat(entry["date"]), back=True)
        after = self._after(bill, slot) if slot else None
        if after and (after.get("due") == bill["due"] if bill["active"] else not after["active"]):
            c.put("bills", {"id": bill["id"], "due": slot.isoformat(), "active": 1})

    def find(self, start: str = "", end: str = "", category: str = "", text: str = "", kind: str = "", limit: int = 50) -> dict:
        where, args = ["1=1"], []
        for sql, value in (("date >= ?", start), ("date <= ?", end), ("kind = ?", kind)):
            if value:
                where.append(sql)
                args.append(value)
        if category:
            where.append("lower(category) = lower(?)")
            args.append(category)
        for word in str(text or "").split():
            where.append("(what LIKE ? ESCAPE '\\' OR category LIKE ? ESCAPE '\\')")
            args += ["%" + re.sub(r"([%_\\])", r"\\\1", word) + "%"] * 2
        rows = self.rows(f"SELECT * FROM entries WHERE {' AND '.join(where)} ORDER BY date DESC, id DESC", *args)
        totals = {k: sum(r["amount"] for r in rows if r["kind"] == k) for k in KINDS}
        return {"entries": rows[:max(1, int(limit))], "count": len(rows), "spent": totals["expense"], "income": totals["income"]}

    # ---------------------------------------------------------------- budgets

    def budgets(self, month: str) -> dict[str, int]:
        """Category -> limit in that month. A limit counts from the month it was set until the next one."""
        out: dict[str, int] = {}
        for r in self.rows("SELECT * FROM budgets WHERE month <= ? ORDER BY month", month):
            out[r["category"]] = r["amount"]
        return {c: a for c, a in out.items() if a > 0}

    def set_budgets(self, limits: list, month: Optional[str] = None) -> dict:
        """[{category, amount}], amount 0 = no limit. Earlier months keep theirs.
        category 'total' = the whole month, 'income' = what normally comes in, 'put aside' = what to save (see NAMED)."""
        month = money.month(month, self.today)
        rows = []
        for item in limits if isinstance(limits, list) else [limits]:
            name = str((item or {}).get("category") or "").strip()
            category = next((k for k, names in NAMED.items() if name.lower() in names), None) or self.category("expense", name, bool(item.get("new_category")))
            rows.append({"id": f"{month}|{category}", "category": category, "month": month, "amount": money.parse(item.get("amount"), self.currency(), zero=True)})
        if not rows:
            raise ValueError("budgets are missing")
        before = self.budgets(month)
        change, _ = self._change("Changed the budget", lambda c: [c.put("budgets", r) for r in rows])
        return {"change": change, "month": month, "budgets": [{"category": r["category"], "limit": r["amount"], "before": before.get(r["category"], 0)} for r in rows]}

    # ---------------------------------------------------------------- bills

    def bills(self) -> list[dict]:
        return self.rows("SELECT * FROM bills WHERE active=1 ORDER BY due, id")

    @staticmethod
    def next(bill: dict, due: date) -> Optional[date]:
        every = bill["every"]
        if every == "once":
            return None
        if "week" in every:
            return date.fromordinal(due.toordinal() + EVERY[every])
        return money.months_later(due, EVERY[every], bill["anchor"])

    def _after(self, bill: dict, paid: Optional[date] = None) -> dict:
        """The bill once the one due on `paid` (the next one, if not given) is paid or skipped."""
        due = self.next(bill, paid or date.fromisoformat(bill["due"]))
        return {"due": due.isoformat(), "active": 1} if due else {"due": bill["due"], "active": 0}

    def open_dates(self, bill: dict, end: date) -> tuple[list[date], list[date]]:
        """(days from earlier months nobody wrote down, days still to pay until `end`)."""
        first = date(self.today.year, self.today.month, 1)
        gone = lambda d: d < first and (self.today - d).days > STILL_OPEN
        days = self.dates(bill, max(end, self.today))
        return [d for d in days if gone(d)], [d for d in days if not gone(d) and d <= end]

    def might_be(self, bill: dict, due: date) -> list[dict]:
        """Entries that could be this bill under another name: "BESCOM 1,980" for the electric bill."""
        near = self.rows("SELECT * FROM entries WHERE bill_id IS NULL AND kind=? AND date BETWEEN ? AND ? ORDER BY date DESC", bill["kind"],
                         date.fromordinal(due.toordinal() - 10).isoformat(), date.fromordinal(due.toordinal() + 25).isoformat())
        said = self.note("not_a_payment", [])
        def fits(e):  # electricity is different every time, a gym isn't
            low, high = sorted((e["amount"], bill["amount"]))
            return low == high or e["category"] == bill["category"] != "Other" and (high * 2 <= low * 5 if bill["category"] == "Utilities" else (high - low) * 5 <= bill["amount"] * 2)
        return [e for e in near if self.slot(bill, date.fromisoformat(e["date"])) == due and f"{bill['id']}:{e['id']}" not in said
                and fits(e)][:3]

    def dates(self, bill: dict, end: date) -> list[date]:
        """Every day it is due, from the next one until `end`."""
        out, due = [], date.fromisoformat(bill["due"])
        while due and due <= end and len(out) < 600:
            out.append(due)
            due = self.next(bill, due)
        return out

    def add_bill(self, item: dict) -> dict:
        kind = str(item.get("kind") or "expense").lower()
        if kind not in ("expense", "income"):
            raise ValueError("kind must be expense or income")
        name = money.clean(item.get("name"), "name", 60)
        if not name:
            raise ValueError("the bill's name is missing")
        if _named([b["name"] for b in self.bills()], name):
            raise ValueError(f"there already is a bill called '{name}': change that one")
        every = self._every(item.get("every"))
        if not item.get("due"):
            raise ValueError("due is missing: when does it have to be paid next?")
        due = money.day(item["due"], self.today)
        category = self.category(kind, item["category"], bool(item.get("new_category"))) if item.get("category") else self.guess(name, kind) or ("Other" if kind == "expense" else "Other income")
        row = {"name": name, "kind": kind, "amount": money.parse(item.get("amount"), self.currency()), "category": category, "every": every,
               "due": due.isoformat(), "anchor": due.day, "active": 1}
        # You may have written the payment down before you made it a bill: then that one is paid.
        since = date.fromordinal(self.today.toordinal() - 400).isoformat()
        found = [] if every == "once" and due >= self.today else self.adopt(row, self.rows("SELECT * FROM entries WHERE bill_id IS NULL AND kind=? AND date >= ? ORDER BY date", kind, since))
        if not row["active"]:
            raise ValueError(f"'{name}' is already written down on {found[-1][0]['date']}: it doesn't have to be paid again")
        if found and row["category"].startswith("Other") and not item.get("category"):
            row["category"] = found[-1][0]["category"]

        def work(c: _Change):
            key = c.put("bills", row)
            for e, paid in found:
                c.put("entries", {"id": e["id"], "bill_id": key, "due": paid.isoformat()})
            return key
        change, key = self._change(f"Added the bill {name}", work)
        return {"change": change, "bill": {"id": key, **row}, "counted": [{"date": e["date"], "amount": e["amount"], "what": e["what"]} for e, _ in found]}

    @staticmethod
    def _every(value) -> str:
        every = str(value or "month").strip().lower()
        every = {"weekly": "week", "monthly": "month", "yearly": "year", "annual": "year", "quarter": "3 months", "quarterly": "3 months", "one-off": "once"}.get(every, every)
        if every not in EVERY:
            raise ValueError(f"every must be one of: {', '.join(EVERY)}")
        return every

    def _bill(self, bill_id) -> dict:
        [bill] = self.get("bills", bill_id)
        if not bill["active"]:
            raise ValueError(f"'{bill['name']}' has ended")
        return bill

    def change_bill(self, bill_id, fields: dict) -> dict:
        bill = self._bill(bill_id)
        new = dict(bill)
        if fields.get("name"):
            new["name"] = money.clean(fields["name"], "name", 60)
        if fields.get("amount") not in (None, ""):
            new["amount"] = money.parse(fields["amount"], self.currency())
        if fields.get("category"):
            new["category"] = self.category(bill["kind"], fields["category"], bool(fields.get("new_category")))
        if fields.get("every"):
            new["every"] = self._every(fields["every"])
        if fields.get("due"):
            due = money.day(fields["due"], self.today)
            new.update(due=due.isoformat(), anchor=due.day)
        if new == bill:
            raise ValueError("say what to change: name, amount, category, every or due")
        if new["name"].lower() != bill["name"].lower() and _named([b["name"] for b in self.bills()], new["name"]):
            raise ValueError(f"there already is a bill called '{new['name']}'")
        found = self.adopt(new, self.rows("SELECT * FROM entries WHERE bill_id IS NULL AND kind=? AND date >= ?", bill["kind"], date.fromordinal(self.today.toordinal() - 60).isoformat())) if fields.get("due") and new["every"] != "once" else []
        change, _ = self._change(f"Changed the bill {new['name']}", lambda c: [c.put("bills", new)] + [c.put("entries", {"id": e["id"], "bill_id": bill["id"], "due": d.isoformat()}) for e, d in found])
        return {"change": change, "bill": new, "before": bill}

    def pay_bill(self, bill_id, amount=None, when=None, due=None, keep: bool = False) -> dict:
        """Writes down that it was paid (or, for income, came in). Moves no money. keep: the bill costs that much from now on."""
        bill = self._bill(bill_id)
        slot = money.day(due, self.today) if due else (self.open_dates(bill, self.today)[1] or [date.fromisoformat(bill["due"])])[0]
        if slot < date.fromisoformat(bill["due"]):
            raise ValueError(f"'{bill['name']}' of {slot} is already done")
        paid = money.parse(amount, self.currency()) if amount not in (None, "") else bill["amount"]
        day = money.day(when, self.today)
        if day > self.today:
            raise ValueError(f"{day} is in the future")
        row = {"kind": bill["kind"], "amount": paid, "paid": None, "date": day.isoformat(), "category": bill["category"], "what": bill["name"],
               "bill_id": bill["id"], "due": slot.isoformat(), "source": "bill", "created": self.now().isoformat(timespec="seconds")}
        after = self._after(bill, slot)

        def work(c: _Change):
            c.put("bills", {"id": bill["id"], **after, **({"amount": paid} if keep else {})})
            return {"id": c.put("entries", row), **row}
        change, entry = self._change(f"Paid {bill['name']}", work)
        return {"change": change, "entry": entry, "next_due": after["due"] if after["active"] else None, "usual": bill["amount"]}

    def skip_bill(self, bill_id) -> dict:
        bill = self._bill(bill_id)
        after = self._after(bill)
        change, _ = self._change(f"Skipped {bill['name']}", lambda c: c.put("bills", {"id": bill["id"], **after}))
        return {"change": change, "bill": bill["name"], "next_due": after["due"] if after["active"] else None}

    def match_bill(self, bill_id, entry_id) -> dict:
        """An entry you already have was the payment of this bill."""
        bill, [entry] = self._bill(bill_id), self.get("entries", entry_id)
        if entry["bill_id"]:
            raise ValueError(f"'{entry['what']}' already counts for a bill")
        due = self.slot(bill, date.fromisoformat(entry["date"])) or date.fromisoformat(bill["due"])

        def work(c: _Change):
            c.put("bills", {"id": bill["id"], **self._after(bill, due)})
            c.put("entries", {"id": entry["id"], "bill_id": bill["id"], "due": due.isoformat()})
        change, _ = self._change(f"{entry['what']} was {bill['name']}", work)
        return {"change": change, "bill": bill["name"], "entry": entry}

    def catch_up(self, bill_id, paid: bool) -> dict:
        """Days of earlier months nobody wrote down. paid: write each one down on its day. Else they are passed over."""
        bill = self._bill(bill_id)
        gone = self.open_dates(bill, self.today)[0]
        if not gone:
            raise ValueError(f"nothing is missing for '{bill['name']}'")
        at = self.now().isoformat(timespec="seconds")

        def work(c: _Change):
            c.put("bills", {"id": bill["id"], **self._after(bill, gone[-1])})
            for d in gone if paid else []:
                c.put("entries", {"kind": bill["kind"], "amount": bill["amount"], "paid": None, "date": d.isoformat(), "category": bill["category"], "what": bill["name"], "bill_id": bill["id"],
                                  "due": d.isoformat(), "source": "bill", "created": at})
        change, _ = self._change(f"{'Wrote down' if paid else 'Passed over'} {len(gone)} times {bill['name']}", work)
        return {"change": change, "bill": bill["name"], "times": len(gone), "written": len(gone) if paid else 0}

    # ---------------------------------------------------------------- goals

    def goals(self) -> list[dict]:
        """per_month: what you chose, or what the day needs. put: this month so far. to_put: still to do this month.
        reached: the month you get there if you keep to it (None: no plan, or it's reached)."""
        out, unit = [], 10 ** money.decimals(self.currency()) if self.rows("SELECT 1 FROM goals LIMIT 1") else 1
        now = f"{self.today:%Y-%m}"
        for g in self.rows("SELECT g.*, COALESCE((SELECT SUM(amount) FROM moves WHERE goal_id=g.id), 0) AS saved, "
                           "COALESCE((SELECT SUM(amount) FROM moves WHERE goal_id=g.id AND amount > 0 AND substr(date,1,7)=?), 0) AS put FROM goals g WHERE done IS NULL ORDER BY by IS NULL, by, id", now):
            missing, per_month, reached = max(0, g["target"] - g["saved"]), None, None
            whole = missing + g["put"]  # what was missing when the month began: the amount stays the same all month
            if g["by"]:
                end = date.fromisoformat(g["by"])
                months = max(1, (end.year - self.today.year) * 12 + end.month - self.today.month + (1 if end.day > self.today.day else 0))
                per_month = max(0, whole) if months == 1 else max(0, whole) // (months * unit) * unit
            elif g["monthly"]:
                per_month = min(g["monthly"], max(0, whole))
            to_put = min(missing, max(0, (per_month or 0) - g["put"]))
            if missing and g["by"] and g["by"] >= self.today.isoformat():
                reached = g["by"][:7]
            elif missing and g["monthly"] and not g["by"]:
                reached = money.shift(now, -(-(missing - to_put) // g["monthly"]))
            out.append({**g, "missing": missing, "per_month": per_month if missing or g["put"] else None, "to_put": to_put, "reached": reached,
                        "percent": min(100, g["saved"] * 100 // g["target"]), "late": bool(missing and g["by"] and g["by"] < self.today.isoformat())})
        return out

    def _monthly(self, monthly, by) -> Optional[int]:
        if monthly in (None, ""):
            return None
        if by:
            raise ValueError("give a day or an amount per month, not both: one follows from the other")
        return money.parse(monthly, self.currency())

    def add_goal(self, name, target, by=None, monthly=None) -> dict:
        name = money.clean(name, "name", 60)
        if not name:
            raise ValueError("the goal's name is missing")
        if _named([g["name"] for g in self.goals()], name):
            raise ValueError(f"there already is a goal called '{name}'")
        row = {"name": name, "target": money.parse(target, self.currency()), "by": self._by(by), "monthly": self._monthly(monthly, by)}
        change, key = self._change(f"Added the goal {name}", lambda c: c.put("goals", row))
        return {"change": change, "goal": next(g for g in self.goals() if g["id"] == key)}

    def _by(self, by) -> Optional[str]:
        if not by:
            return None
        text = str(by).strip()
        end = money.last(text) if re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", text) else money.day(text, self.today)
        if end <= self.today:
            raise ValueError("by must be a day still to come")
        return end.isoformat()

    def change_goal(self, goal_id, fields: dict) -> dict:
        [goal] = self.get("goals", goal_id)
        new = dict(goal)
        if fields.get("name"):
            new["name"] = money.clean(fields["name"], "name", 60)
        if fields.get("target") not in (None, ""):
            new["target"] = money.parse(fields["target"], self.currency())
        if fields.get("by"):
            new.update(by=self._by(fields["by"]), monthly=None)
        if fields.get("monthly") not in (None, ""):
            new.update(monthly=self._monthly(fields["monthly"], fields.get("by")), by=None)
        if new == goal:
            raise ValueError("say what to change: name, target, by or monthly")
        change, _ = self._change(f"Changed the goal {new['name']}", lambda c: c.put("goals", new))
        return {"change": change, "goal": next(g for g in self.goals() if g["id"] == new["id"])}

    def save_to_goal(self, goal_id, amount, take_out: bool = False) -> dict:
        self.get("goals", goal_id)
        goal = next(g for g in self.goals() if g["id"] == int(goal_id))
        value = money.parse(amount, self.currency())
        if take_out and value > goal["saved"]:
            raise ValueError(f"only {self.show(goal['saved'])} is in '{goal['name']}'")
        change, _ = self._change(f"{'Took from' if take_out else 'Put into'} {goal['name']}: {self.show(value)}",
                                 lambda c: c.put("moves", {"goal_id": goal["id"], "amount": -value if take_out else value, "date": self.today.isoformat()}))
        return {"change": change, "goal": next(g for g in self.goals() if g["id"] == goal["id"])}

    def buy_goal(self, goal_id, amount=None, category=None, when=None, new: bool = False) -> dict:
        """You got what you saved for: writes it down and pays it from the goal, so the month doesn't look overspent. The goal is done."""
        self.get("goals", goal_id)
        goal = next((g for g in self.goals() if g["id"] == int(goal_id)), None)
        if not goal:
            raise ValueError("that goal is already done")
        planned = self._entry({"amount": amount if amount not in (None, "") else money.plain(goal["target"], self.currency()), "what": goal["name"], "category": category, "new_category": new, "date": when, "source": "page"})
        price = planned["row"]["amount"]

        def work(c: _Change):
            if goal["saved"] > 0:
                c.put("moves", {"goal_id": goal["id"], "amount": -goal["saved"], "date": planned["row"]["date"]})
            c.put("goals", {"id": goal["id"], "done": planned["row"]["date"]})
            return self._write(c, [planned])[0]
        change, entry = self._change(f"Bought {goal['name']}, {self.show(price)}", work)
        return {"change": change, "entry": entry, "goal": goal["name"], "from_goal": min(price, goal["saved"]), "from_month": max(0, price - goal["saved"]), "back": max(0, goal["saved"] - price)}

    def finished(self) -> list[dict]:
        return self.rows("SELECT id, name, target, done FROM goals WHERE done IS NOT NULL ORDER BY done DESC")

    def put_all(self) -> dict:
        """This month's amount into every goal that has a plan, in one step."""
        todo = [g for g in self.goals() if g["to_put"]]
        if not todo:
            raise ValueError("no goal needs anything more this month")
        total = sum(g["to_put"] for g in todo)
        change, _ = self._change(f"Put aside {self.show(total)}", lambda c: [c.put("moves", {"goal_id": g["id"], "amount": g["to_put"], "date": self.today.isoformat()}) for g in todo])
        return {"change": change, "total": total, "goals": [{"name": g["name"], "put": g["to_put"]} for g in todo]}

    # ---------------------------------------------------------------- what was left over

    def came_in(self) -> dict[str, dict]:
        """Month -> {amount, written, assumed}, for every earlier month with spending in it. Many people never write their salary down:
        then the income in the plan counts. assumed says so, and month_income() corrects it."""
        now, known, out = f"{self.today:%Y-%m}", set(self.note("income_known", [])), {}
        for r in self.rows("SELECT substr(date,1,7) AS m, SUM(CASE WHEN kind='income' THEN amount ELSE 0 END) AS written, SUM(CASE WHEN kind='income' AND category IN ('Refund','Interest') THEN amount ELSE 0 END) AS sparse, "
                           "SUM(CASE WHEN kind='income' AND category='Other income' THEN amount ELSE 0 END) AS other "
                           "FROM entries WHERE date < ? GROUP BY m HAVING SUM(kind='expense') > 0 ORDER BY m", f"{now}-01"):
            planned = self.budgets(r["m"]).get(EARN, 0)
            extra = on_top(planned, r["sparse"], r["other"])
            assumed = r["m"] not in known and (r["written"] - extra) * 2 < planned
            out[r["m"]] = {"amount": planned + extra if assumed else r["written"], "written": r["written"], "assumed": assumed}
        return out

    def month_income(self, amount, month=None, when=None) -> dict:
        """What really came in, in all. Writes down what is missing."""
        now = f"{self.today:%Y-%m}"
        month, total = money.month(month, self.today), money.parse(amount, self.currency(), zero=True)
        if month > now:
            raise ValueError("that month is still to come")
        written = self.rows("SELECT COALESCE(SUM(amount), 0) AS a FROM entries WHERE kind='income' AND substr(date,1,7)=?", month)[0]["a"]
        if total < written:
            raise ValueError(f"{self.show(written)} is already written down for that month: correct those entries if it was less")
        day = money.day(when, self.today) if when else min(self.today, money.last(month))
        if f"{day:%Y-%m}" != month or day > self.today:
            raise ValueError(f"{day} isn't a day of that month until today")
        row = {"kind": "income", "amount": total - written, "paid": None, "date": day.isoformat(), "category": "Salary", "what": "Income", "bill_id": None, "due": None, "source": "page",
               "created": self.now().isoformat(timespec="seconds")}

        def work(c: _Change):
            c.put("settings", {"name": "income_known", "value": json.dumps(sorted({*self.note("income_known", []), month}))})
            return c.put("entries", row) if total > written else None
        change, _ = self._change(f"{self.show(total)} came in", work)
        return {"change": change, "month": month, "income": total}

    def carried(self, month: str) -> int:
        """Left-over money you took into that month."""
        return self.note("carried", {}).get(month, 0)

    def _start(self) -> dict:
        """Where counting begins: {month, amount you had then}."""
        return self.note("leftover_start") or {"month": self.note("leftover_since", "")[:7], "amount": 0}

    def leftover(self) -> dict:
        """Money from the months before this one that wasn't spent and isn't in a goal."""
        start, now = self._start(), f"{self.today:%Y-%m}"
        spent = {r["m"]: r["a"] for r in self.rows("SELECT substr(date,1,7) AS m, SUM(amount) AS a FROM entries WHERE kind='expense' GROUP BY m")}
        aside = {r["m"]: r["a"] for r in self.rows("SELECT substr(date,1,7) AS m, SUM(amount) AS a FROM moves GROUP BY m")}
        months = [{"month": m, "kept": i["amount"] - spent.get(m, 0) - aside.get(m, 0), "assumed": i["assumed"]} for m, i in self.came_in().items() if m >= start["month"] and i["amount"]]
        total = start["amount"] + sum(m["kept"] for m in months) - self.carried(now)
        return {"total": max(0, total), "short": max(0, -total), "months": months, "used": self.carried(now), "had": start["amount"], "since": start["month"]}

    def give_leftover(self, goal_id, amount=None) -> dict:
        """Puts it into a goal. Dated in the months it is from, so this month's money stays as it is. No amount = all that fits."""
        self.get("goals", goal_id)
        goal, left = next((g for g in self.goals() if g["id"] == int(goal_id)), None), self.leftover()
        if not left["total"]:
            raise ValueError("nothing is left over from earlier months")
        if not goal or not goal["missing"]:
            raise ValueError(f"'{goal['name'] if goal else 'that goal'}' is already reached")
        value = self._part(left, amount, min(left["total"], goal["missing"]))
        moves, open_ = [], value
        for m in left["months"]:
            part = min(open_, max(0, m["kept"]))
            if part:
                moves.append({"goal_id": goal["id"], "amount": part, "date": money.last(m["month"]).isoformat()})
                open_ -= part
        start = self._start()

        def work(c: _Change):
            for row in moves:
                c.put("moves", row)
            if open_:  # from what you said you had when counting began
                c.put("moves", {"goal_id": goal["id"], "amount": open_, "date": money.last(money.shift(start["month"], -1)).isoformat()})
                c.put("settings", {"name": "leftover_start", "value": json.dumps({**start, "amount": start["amount"] - open_})})
        change, _ = self._change(f"Put {self.show(value)} left over into {goal['name']}", work)
        return {"change": change, "put": value, "goal": next(g for g in self.goals() if g["id"] == goal["id"])}

    def _part(self, left: dict, amount, else_: int) -> int:
        value = money.parse(amount, self.currency()) if amount not in (None, "") else else_
        if value > left["total"]:
            raise ValueError(f"only {self.show(left['total'])} is left over")
        return value

    def use_leftover(self, amount=None) -> dict:
        """Takes left-over money into this month, to spend."""
        left, now = self.leftover(), f"{self.today:%Y-%m}"
        if not left["total"]:
            raise ValueError("nothing is left over from earlier months")
        value = self._part(left, amount, left["total"])
        change, _ = self._change(f"Took {self.show(value)} left over into this month", lambda c: c.put("settings", {"name": "carried", "value": json.dumps({**self.note("carried", {}), now: self.carried(now) + value})}))
        return {"change": change, "used": value}

    def cover_short(self, goal_id) -> dict:
        """Earlier months used more than came in, so a part of what a goal holds is really spent. Takes it out."""
        self.get("goals", goal_id)
        goal, short = next((g for g in self.goals() if g["id"] == int(goal_id)), None), self.leftover()["short"]
        value = min(short, goal["saved"] if goal else 0)
        if not value:
            raise ValueError("there is nothing to take out")
        row = {"goal_id": goal["id"], "amount": -value, "date": money.last(money.shift(f"{self.today:%Y-%m}", -1)).isoformat()}
        change, _ = self._change(f"Took {self.show(value)} out of {goal['name']}, spent in earlier months", lambda c: c.put("moves", row))
        return {"change": change, "taken": value, "goal": goal["name"]}

    def set_leftover(self, amount) -> dict:
        """What you really still have from earlier months. 0: count again from this month on."""
        value, now = money.parse(amount, self.currency(), zero=True), f"{self.today:%Y-%m}"
        change, _ = self._change(f"Left over is {self.show(value)}", lambda c: c.put("settings", {"name": "leftover_start", "value": json.dumps({"month": now, "amount": value + self.carried(now)})}))
        return {"change": change, "total": value}

    def forget_leftover(self) -> dict:
        """The money isn't there any more."""
        return self.set_leftover(0)

    # ---------------------------------------------------------------- who owes whom

    def owed(self) -> list[dict]:
        """balance > 0: they owe you. < 0: you owe them."""
        return self.rows("SELECT person, SUM(amount) AS balance, MAX(date) AS last FROM people GROUP BY person HAVING SUM(amount) != 0 ORDER BY ABS(SUM(amount)) DESC")

    def lend(self, person, amount, i_owe: bool = False, what: str = "", when=None) -> dict:
        """A debt that isn't spending: money lent or borrowed."""
        name, value = self.person(person), money.parse(amount, self.currency())
        day = money.day(when, self.today)
        row = {"person": name, "amount": -value if i_owe else value, "date": day.isoformat(), "what": money.clean(what, "what") or ("Borrowed" if i_owe else "Lent"), "entry_id": None}
        change, _ = self._change(f"{'Borrowed from' if i_owe else 'Lent to'} {name}: {self.show(value)}", lambda c: c.put("people", row))
        return {"change": change, "person": name, "balance": self._balance(name)}

    def _balance(self, name: str) -> int:
        return next((p["balance"] for p in self.owed() if p["person"] == name), 0)

    def settle(self, person, amount=None) -> dict:
        """They paid you back, or you paid them. No amount = all of it. Not income and not spending: your share already counted."""
        name = self.person(person)
        balance = self._balance(name)
        if not balance:
            raise ValueError(f"nothing is open with {name}. Open: {', '.join(p['person'] for p in self.owed()) or 'nobody'}")
        value = money.parse(amount, self.currency()) if amount not in (None, "") else abs(balance)
        if value > abs(balance):
            raise ValueError(f"only {self.show(abs(balance))} is open with {name}")
        row = {"person": name, "amount": -value if balance > 0 else value, "date": self.today.isoformat(), "what": "Paid back", "entry_id": None}
        change, _ = self._change(f"Settled {self.show(value)} with {name}", lambda c: c.put("people", row))
        return {"change": change, "person": name, "paid_back": value, "who_paid": "them" if balance > 0 else "you", "balance": self._balance(name)}

    # ---------------------------------------------------------------- undo

    def last_changes(self, limit: int = 10) -> list[dict]:
        return self.rows("SELECT id, at, label FROM changes WHERE undone=0 ORDER BY id DESC LIMIT ?", limit)

    def undo(self, change_id=None) -> dict:
        """Puts every row of one change back. No id: the newest change."""
        with self._open(write=True) as con:
            if change_id in (None, ""):
                found = con.execute("SELECT * FROM changes WHERE undone=0 ORDER BY id DESC LIMIT 1").fetchone()
            else:
                found = con.execute("SELECT * FROM changes WHERE id=?", (int(change_id),)).fetchone()
            if not found:
                raise ValueError("there is nothing to undo")
            if found["undone"]:
                raise ValueError(f"'{found['label']}' was already undone")
            c, rows = _Change(con), json.loads(found["rows"])
            for table, key, _, after in reversed(rows):
                now = c._row(table, key)
                if now is None or after is None:
                    same = now is after
                else:
                    same = {k: now.get(k) for k in after} == after  # `after` may be from before the notebook got a new column
                if not same:
                    raise ValueError(f"'{found['label']}' can't be undone any more: something in it was changed later. Undo that first")
                # put back below, only when all of them still match
            for table, key, before, _ in reversed(rows):
                if before:
                    c.put(table, before)
                else:
                    c.drop(table, key)
            con.execute("UPDATE changes SET undone=1 WHERE id=?", (found["id"],))
            return {"undone": found["label"], "change": found["id"]}
