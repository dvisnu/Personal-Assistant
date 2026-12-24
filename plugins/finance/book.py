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
EVERY = {"once": 0, "week": 7, "2 weeks": 14, "month": 1, "2 months": 2, "3 months": 3, "6 months": 6, "year": 12}
MAX_ITEMS = 50

# Words that say what something was, for statements and quick notes. What you correct yourself always wins.
HINTS = {
    "Groceries": "grocery groceries supermarket bigbasket blinkit zepto dmart instamart kirana tesco lidl aldi walmart costco vegetables milk fruit",
    "Eating out": "swiggy zomato restaurant cafe coffee starbucks lunch dinner breakfast pizza dominos mcdonalds kfc burger tea snacks canteen biryani ubereats doordash deliveroo",
    "Transport": "uber ola rapido auto taxi cab bus metro train petrol fuel diesel parking toll fastag lyft shell",
    "Housing": "rent hostel mortgage landlord",
    "Utilities": "electricity water gas bescom broadband",
    "Phone & internet": "airtel jio vodafone recharge internet wifi mobile",
    "Subscriptions": "netflix spotify prime hotstar youtube icloud chatgpt claude disney subscription",
    "Shopping": "amazon flipkart myntra ajio ikea clothes shoes meesho decathlon",
    "Health": "pharmacy medicine doctor hospital apollo medplus dentist gym clinic",
    "Education": "tuition college school course udemy coursera books exam",
    "Entertainment": "movie cinema pvr inox bookmyshow concert steam game",
    "Travel": "hotel flight airbnb irctc makemytrip indigo booking hostelworld",
    "Personal care": "salon haircut barber",
    "Fees & taxes": "fee fees charges tax penalty",
}
SALARY = {"Salary": "salary payroll wages", "Refund": "refund cashback reversal", "Interest": "interest", "Allowance": "allowance pocket"}

TABLES = {  # table -> its key
    "entries": "id", "budgets": "id", "bills": "id", "goals": "id", "moves": "id", "people": "id", "rules": "word", "settings": "name"}
SCHEMA = """
CREATE TABLE entries (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, amount INTEGER NOT NULL, paid INTEGER, date TEXT NOT NULL,
  category TEXT NOT NULL, what TEXT NOT NULL, bill_id INTEGER, source TEXT NOT NULL, created TEXT NOT NULL);
CREATE INDEX by_date ON entries(date);
CREATE TABLE budgets (id TEXT PRIMARY KEY, category TEXT NOT NULL, month TEXT NOT NULL, amount INTEGER NOT NULL);
CREATE TABLE bills (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, kind TEXT NOT NULL, amount INTEGER NOT NULL, category TEXT NOT NULL,
  every TEXT NOT NULL, due TEXT NOT NULL, anchor INTEGER NOT NULL, active INTEGER NOT NULL);
CREATE TABLE goals (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, target INTEGER NOT NULL, by TEXT);
CREATE TABLE moves (id INTEGER PRIMARY KEY AUTOINCREMENT, goal_id INTEGER NOT NULL, amount INTEGER NOT NULL, date TEXT NOT NULL);
CREATE TABLE people (id INTEGER PRIMARY KEY AUTOINCREMENT, person TEXT NOT NULL, amount INTEGER NOT NULL, date TEXT NOT NULL, what TEXT NOT NULL,
  entry_id INTEGER);
CREATE TABLE rules (word TEXT PRIMARY KEY, category TEXT NOT NULL);
CREATE TABLE settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE changes (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, label TEXT NOT NULL, rows TEXT NOT NULL, undone INTEGER NOT NULL DEFAULT 0);
PRAGMA user_version = 1;
"""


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
            con.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield con
            con.execute("COMMIT")
        except BaseException:
            if con.in_transaction:
                con.execute("ROLLBACK")
            raise
        finally:
            con.close()

    def rows(self, sql: str, *args) -> list[dict]:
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

    def show(self, minor: int) -> str:
        return money.show(minor, self.currency())

    # ---------------------------------------------------------------- categories

    def categories(self, kind: str = "expense") -> list[str]:
        if kind == "transfer":
            return [TRANSFER]
        known = list(EXPENSE if kind == "expense" else INCOME)
        own = self.rows("SELECT DISTINCT category FROM entries WHERE kind=? UNION SELECT DISTINCT category FROM bills WHERE kind=? ORDER BY 1", kind, kind)
        if kind == "expense":
            own += self.rows("SELECT DISTINCT category FROM budgets WHERE category != ?", ALL)
        return known + sorted({r["category"] for r in own} - set(known))

    def category(self, kind: str, name, new: bool = False) -> str:
        text = money.clean(name, "category", 40)
        found = _named(self.categories(kind), text)
        if found or (new and text and text != ALL):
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
               "bill_id": None, "source": str(item.get("source") or "chat")}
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

    def link(self, planned: list[dict]) -> None:
        """Finds the bill an entry pays: its name is in the text, about that amount, due around that day. One entry per bill."""
        open_bills = self.bills()
        for p in planned:
            row = p["row"]
            have = set(money.words(f"{row['what']} {p.get('text', '')}").split())
            for b in open_bills:
                name = set(money.words(b["name"]).split())
                near = abs((date.fromisoformat(b["due"]) - date.fromisoformat(row["date"])).days) <= 10
                if name and name <= have and b["kind"] == row["kind"] and near and abs(b["amount"] - row["amount"]) * 4 <= b["amount"]:
                    p["bill"] = b
                    row["bill_id"] = b["id"]
                    open_bills.remove(b)
                    break

    def _write(self, c: _Change, planned: list[dict]) -> list[dict]:
        out = []
        for p in planned:
            row, bill = {**p["row"], "created": self.now().isoformat(timespec="seconds")}, p.get("bill")
            if bill:
                c.put("bills", {"id": bill["id"], **self._after(bill)})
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
            for r in new:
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
            for r in rows:
                for table, link in {"entries": [("people", "entry_id")], "goals": [("moves", "goal_id")]}.get(what, []):
                    for child in c.con.execute(f"SELECT id FROM {table} WHERE {link}=?", (r["id"],)).fetchall():
                        c.drop(table, child["id"])
                c.drop(what, r["id"])
        name = rows[0].get("what") or rows[0].get("name")
        change, _ = self._change(f"Deleted {name}" + (f" and {len(rows) - 1} more" if len(rows) > 1 else ""), work)
        return {"change": change, "deleted": rows}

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
        """[{category, amount}], amount 0 = no limit. category '*' or 'total' = the whole month. Earlier months keep theirs."""
        month = money.month(month, self.today)
        rows = []
        for item in limits if isinstance(limits, list) else [limits]:
            name = str((item or {}).get("category") or "").strip()
            category = ALL if name.lower() in (ALL, "total", "all", "overall", "whole month") else self.category("expense", name, bool(item.get("new_category")))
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

    def _after(self, bill: dict) -> dict:
        """The bill once this one is paid or skipped."""
        due = self.next(bill, date.fromisoformat(bill["due"]))
        return {"due": due.isoformat()} if due else {"active": 0}

    def dates(self, bill: dict, end: date) -> list[date]:
        """Every day it is due, from the next one until `end`."""
        out, due = [], date.fromisoformat(bill["due"])
        while due and due <= end and len(out) < 100:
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
        change, key = self._change(f"Added the bill {name}", lambda c: c.put("bills", row))
        return {"change": change, "bill": {"id": key, **row}}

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
        change, _ = self._change(f"Changed the bill {new['name']}", lambda c: c.put("bills", new))
        return {"change": change, "bill": new, "before": bill}

    def pay_bill(self, bill_id, amount=None, when=None) -> dict:
        """Writes down that it was paid (or, for income, came in). Moves no money."""
        bill = self._bill(bill_id)
        paid = money.parse(amount, self.currency()) if amount not in (None, "") else bill["amount"]
        day = money.day(when, self.today)
        if day > self.today:
            raise ValueError(f"{day} is in the future")
        row = {"kind": bill["kind"], "amount": paid, "paid": None, "date": day.isoformat(), "category": bill["category"], "what": bill["name"],
               "bill_id": bill["id"], "source": "bill", "created": self.now().isoformat(timespec="seconds")}

        def work(c: _Change):
            c.put("bills", {"id": bill["id"], **self._after(bill)})
            return {"id": c.put("entries", row), **row}
        change, entry = self._change(f"Paid {bill['name']}", work)
        return {"change": change, "entry": entry, "next_due": self._after(bill).get("due"), "usual": bill["amount"]}

    def skip_bill(self, bill_id) -> dict:
        bill = self._bill(bill_id)
        change, _ = self._change(f"Skipped {bill['name']}", lambda c: c.put("bills", {"id": bill["id"], **self._after(bill)}))
        return {"change": change, "bill": bill["name"], "next_due": self._after(bill).get("due")}

    # ---------------------------------------------------------------- goals

    def goals(self) -> list[dict]:
        out, unit = [], 10 ** money.decimals(self.currency()) if self.rows("SELECT 1 FROM goals LIMIT 1") else 1
        for g in self.rows("SELECT g.*, COALESCE((SELECT SUM(amount) FROM moves WHERE goal_id=g.id), 0) AS saved FROM goals g ORDER BY by IS NULL, by, id"):
            missing = max(0, g["target"] - g["saved"])
            months = None
            if g["by"]:
                end = date.fromisoformat(g["by"])
                months = max(1, (end.year - self.today.year) * 12 + end.month - self.today.month + (1 if end.day > self.today.day else 0))
            out.append({**g, "missing": missing, "per_month": -(-missing // (months * unit)) * unit if months else None,
                        "percent": min(100, g["saved"] * 100 // g["target"]), "late": bool(missing and g["by"] and g["by"] < self.today.isoformat())})
        return out

    def add_goal(self, name, target, by=None) -> dict:
        name = money.clean(name, "name", 60)
        if not name:
            raise ValueError("the goal's name is missing")
        if _named([g["name"] for g in self.goals()], name):
            raise ValueError(f"there already is a goal called '{name}'")
        row = {"name": name, "target": money.parse(target, self.currency()), "by": self._by(by)}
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
            new["by"] = self._by(fields["by"])
        if new == goal:
            raise ValueError("say what to change: name, target or by")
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
                if c._row(table, key) != after:
                    raise ValueError(f"'{found['label']}' can't be undone any more: something in it was changed later. Undo that first")
                # put back below, only when all of them still match
            for table, key, before, _ in reversed(rows):
                if before:
                    c.put(table, before)
                else:
                    c.drop(table, key)
            con.execute("UPDATE changes SET undone=1 WHERE id=?", (found["id"],))
            return {"undone": found["label"], "change": found["id"]}
