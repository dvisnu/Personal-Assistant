"""Reads a bank statement you downloaded yourself, as CSV. No connection to any bank.

Every bank writes its CSV differently, so the columns, the separator, the order of day and month and the decimal
sign are found from the file itself. What can't be known for sure is said in `assumed`.

Two steps: look() reads and saves nothing. save() needs the `id` look() gave, which stands for exactly those
entries. If the file or the notebook changed in between, the id no longer fits and nothing is saved.
Account and card numbers are cut to 4 digits before anything is saved or shown (money.mask).
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from datetime import date, timedelta
from pathlib import Path, PurePath

if __package__:
    from . import money
    from .book import TRANSFER, Book
else:  # tests
    import money
    from book import TRANSFER, Book

MAX_BYTES, MAX_ROWS = 5 * 1024 * 1024, 5000
TYPES = (".csv", ".tsv", ".txt")
COLUMNS = {
    "date": r"^(transaction |txn |tran |value |posting |posted |booking |completed |started )?date$|^(buchungstag|datum|fecha|data)$|date$",
    "what": r"narration|description|particular|details|remarks|payee|merchant|memo|reference text|verwendungszweck|^name$|^transaction$",
    "out": r"withdraw|debit|paid out|money out|\bdr\b|spent",
    "in": r"deposit|credit(?! card)|paid in|money in|\bcr\b|received",
    "amount": r"^(transaction |txn )?amount|^amount|^betrag|^importe|^value$",
    "type": r"^(dr ?/ ?cr|cr ?/ ?dr|type|transaction type|debit ?/ ?credit|credit ?/ ?debit|drcr)$",
}
MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
OWN = re.compile(r"\b(self transfer|own account|transfer to self|credit card (bill )?payment|card payment received|payment thank you|cc payment|autopay payment|atm (wdl|cash|withdrawal)|cash withdrawal|cash wdl|atw|nwd)\b", re.I)
NOISE = {"upi", "dr", "cr", "p2m", "p2a", "pos", "neft", "imps", "rtgs", "ach", "nach", "ecom", "payment", "from", "to", "by", "ref", "txn", "debit", "credit", "card", "purchase", "visa", "mastercard", "transfer", "bank", "pay"}


CHANGED = "this isn't what was shown before: the file, the notebook or a category changed. Look at it again first"


def resolve(root: Path, name: str) -> Path:
    """A CSV inside storage/, never outside it and never a hidden file."""
    text = str(name or "").strip().replace("\\", "/")
    pure = PurePath(text)
    if not text or pure.is_absolute() or pure.drive or text.startswith("/") or ":" in text:
        raise ValueError(f"'{text[:80]}' is not a file in storage: use a path like 'bank/december.csv'")
    root = root.resolve()
    path = (root / text).resolve()
    if root not in path.parents or any(p.startswith(".") for p in path.relative_to(root).parts):
        raise ValueError(f"'{text[:80]}' is outside storage or hidden")
    if path.suffix.lower() not in TYPES:
        raise ValueError("a statement must be a CSV file. Most banks offer it under Download or Export; Excel can save as CSV too")
    if not path.is_file():
        raise ValueError(f"there is no file '{text[:80]}' in storage")
    return path


# ---------------------------------------------------------------- reading the file

def _decode(data: bytes) -> str:
    if len(data) > MAX_BYTES:
        raise ValueError("the file is larger than 5 MB")
    if data[:4] == b"PK\x03\x04" or data[:4] == b"%PDF" or data[:4] == b"\xd0\xcf\x11\xe0":
        raise ValueError("this is an Excel or PDF file, not a CSV. Download the statement as CSV, or save it as CSV in Excel")
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", errors="replace")
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _table(text: str) -> tuple[dict[str, int], list[list[str]]]:
    """The columns we need, and the rows below the header. Banks put addresses and balances above it."""
    best = None
    for separator in (",", ";", "\t", "|"):
        rows = list(csv.reader(io.StringIO(text), delimiter=separator))
        for n, row in enumerate(rows[:60]):
            found: dict[str, int] = {}
            for i, cell in enumerate(row):
                name = re.sub(r"\(.*?\)|[^a-z/ ]", " ", cell.lower())
                name = " ".join(name.split())
                for column in ("type", "date", "amount", "out", "in", "what"):
                    if name and column not in found and re.search(COLUMNS[column], name):
                        found[column] = i
                        break
            if "date" in found and ("amount" in found or "out" in found or "in" in found):
                score = len(found)
                if best is None or score > best[0]:
                    best = (score, found, rows[n + 1:])
    if best is None:
        raise ValueError("no table with a date and an amount was found in this file. Is it really a bank statement in CSV form?")
    return best[1], best[2]


def _parts(cell: str):
    """(numbers in the order they are written, year first?) or None."""
    text = cell.strip().lower()
    m = re.match(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", text)
    if m:
        return (int(m[1]), int(m[2]), int(m[3])), True
    m = re.match(r"(\d{1,2})[-/. ]+([a-z]{3})[a-z]*[-/., ]+(\d{4}|\d{2})\b", text)
    if m and m[2] in MONTHS:
        return (int(m[3]), MONTHS[m[2]], int(m[1])), True
    m = re.match(r"([a-z]{3})[a-z]*[ .]+(\d{1,2}),? +(\d{4})", text)
    if m and m[1] in MONTHS:
        return (int(m[3]), MONTHS[m[1]], int(m[2])), True
    m = re.match(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4}|\d{2})\b", text)
    return ((int(m[1]), int(m[2]), int(m[3])), False) if m else None


def _amount(cell: str, comma: bool):
    """Decimal with its sign, or None for an empty cell. Understands (12.00), 12.00-, 12.00 Dr."""
    text = cell.strip()
    if not re.search(r"\d", text):
        return None
    minus = bool(re.search(r"^\(.*\)$|-\s*$|^\s*[^\d]*-|\bdr\b\.?$", text, re.I))
    digits = re.sub(r"[^\d.,]", "", text).strip(".,")
    digits = digits.replace(".", "").replace(",", ".") if comma else digits.replace(",", "")
    value = money.number(digits)
    return -value if minus else value


def merchant(text: str) -> str:
    """'UPI/DR/…5678/SWIGGY/YESB' -> 'Swiggy'. Leaves ordinary text alone."""
    parts = [p.strip() for p in re.split(r"[/|]|-(?=\S)", text) if p.strip()]
    if len(parts) >= 3:
        for p in parts:
            found = money.words(p).split()
            if "@" not in p and "…" not in p and any(len(w) > 2 and w not in NOISE for w in found):
                return p.title() if p.isupper() else p
    text = money.tidy(re.sub(r"…\w{2,4}", " ", text)) if len(money.words(text)) > 2 else text  # the number says nothing about the shop
    kept = re.sub(r"^(pos|visa|card|debit card|credit card|purchase|payment to|upi)\s+(purchase\s+)?", "", text, flags=re.I)
    return (kept.title() if kept.isupper() else kept) or text


def read(data: bytes, currency: str, today: date, day_first=None, plus_is=None) -> dict:
    columns, table = _table(_decode(data))
    if len(table) > MAX_ROWS:
        raise ValueError(f"more than {MAX_ROWS:,} rows: download a shorter period")
    assumed, skipped = [], 0

    def cell(row, name):
        i = columns.get(name)
        return row[i] if i is not None and i < len(row) else ""
    dated = [(row, _parts(cell(row, "date"))) for row in table if any(c.strip() for c in row)]
    loose = [p[0] for _, p in dated if p and not p[1]]
    if loose and day_first is None:
        if any(a > 12 for a, _, _ in loose):
            day_first = True
        elif any(b > 12 for _, b, _ in loose):
            day_first = False
        else:
            day_first = currency != "USD"
            assumed.append(f"dates are {'day/month' if day_first else 'month/day'}")
    money_cells = [cell(row, n).strip() for row, p in dated if p for n in ("amount", "out", "in") if cell(row, n).strip()]
    comma = sum(bool(re.search(r",\d{2}\D*$", c)) for c in money_cells) > len(money_cells) / 2
    rows = []
    for row, p in dated:
        if not p:
            skipped += 1
            continue
        try:
            y, mo, d = p[0] if p[1] else ((p[0][2], p[0][1], p[0][0]) if day_first else (p[0][2], p[0][0], p[0][1]))
            when = date(y + 2000 if y < 100 else y, mo, d)
            if "amount" in columns:
                value = _amount(cell(row, "amount"), comma)
                kind = cell(row, "type").strip().lower()
                if value is not None and re.match(r"(dr|debit|d\b|withdraw|out)", kind):
                    value = -abs(value)
                elif value is not None and re.match(r"(cr|credit|c\b|deposit|in\b)", kind):
                    value = abs(value)
            else:
                out, into = _amount(cell(row, "out"), comma), _amount(cell(row, "in"), comma)
                value = abs(into) if into else -abs(out) if out else None
        except ValueError:
            value = when = None
        if when is None or not value or when > today or when.year < 2000:
            skipped += 1
            continue
        rows.append([when, value, money.mask(cell(row, "what"))])
    if not rows:
        raise ValueError("no payments could be read from this file")
    if "amount" in columns and "type" not in columns:
        if plus_is is None and all(v > 0 for _, v, _ in rows):
            plus_is = "expense"
            assumed.append("every amount is an expense, because none has a minus sign")
        if plus_is == "expense":
            rows = [[w, -v, t] for w, v, t in rows]
    return {"rows": [{"date": w.isoformat(), "kind": "income" if v > 0 else "expense", "amount": money.parse(abs(v), currency), "text": t} for w, v, t in rows],
            "skipped": skipped, "assumed": assumed}


# ---------------------------------------------------------------- against the notebook

def look(book: Book, data: bytes, categories=None, day_first=None, plus_is=None) -> dict:
    """What would be saved. categories: {"words in the text": "Category"} for what we couldn't place."""
    if plus_is not in (None, "", "expense", "income"):
        raise ValueError("plus_is must be expense or income")
    got = read(data, book.currency(), book.today, day_first, plus_is or None)
    given = {money.words(k): v for k, v in (categories or {}).items() if money.words(k)}
    start, end = min(r["date"] for r in got["rows"]), max(r["date"] for r in got["rows"])
    known = book.rows("SELECT * FROM entries WHERE date BETWEEN ? AND ?", (date.fromisoformat(start) - timedelta(days=10)).isoformat(), (date.fromisoformat(end) + timedelta(days=10)).isoformat())
    left, twice, new, guesses = list(known), [], [], {}

    def match(r, near: bool):
        """The same payment in the notebook. One you typed yourself may be 3 days off the bank's date, a bill you ticked off 10."""
        for k in left:
            gap = (date.fromisoformat(r["date"]) - date.fromisoformat(k["date"])).days
            same = (k["paid"] or k["amount"]) == r["amount"] and (k["kind"] == r["kind"] or k["kind"] == "transfer")
            if same and (gap == 0 or near and abs(gap) <= (10 if k["bill_id"] else 3) and k["source"] != "import"):
                left.remove(k)
                return k
        return None
    for near in (False, True):
        for r in got["rows"]:
            if not r.get("twin"):
                r["twin"] = match(r, near)
    for r in got["rows"]:
        if r["twin"]:
            twice.append(r)
            continue
        what = merchant(r["text"]) or "No description"
        kind, category = r["kind"], None
        if OWN.search(r["text"]):
            kind, category = "transfer", TRANSFER
        else:
            text = set(money.words(r["text"] + " " + what).split())
            chosen = next((c for w, c in given.items() if set(w.split()) <= text), None)
            if chosen and str(chosen).lower() in (TRANSFER.lower(), "transfer"):
                kind, category = "transfer", TRANSFER
            elif chosen:
                category = book.category(kind, chosen)
            else:
                key = (kind, r["text"])
                if key not in guesses:
                    guesses[key] = book.guess(what + " " + r["text"], kind)
                category = guesses[key]
        new.append({"kind": kind, "amount": r["amount"], "paid": None, "date": r["date"], "category": category or ("Other" if kind == "expense" else "Other income"),
                    "what": what[:120], "bill_id": None, "due": None, "source": "import", "sure": category is not None, "text": r["text"]})
    unplaced: dict[str, dict] = {}
    for r in new:
        if not r["sure"]:
            u = unplaced.setdefault(r["what"], {"what": r["what"], "kind": r["kind"], "times": 0, "amount": 0})
            u["times"] += 1
            u["amount"] += r["amount"]
    totals: dict[tuple, dict] = {}
    for r in new:
        t = totals.setdefault((r["kind"], r["category"]), {"kind": r["kind"], "category": r["category"], "times": 0, "amount": 0})
        t["times"] += 1
        t["amount"] += r["amount"]
    code = hashlib.sha256(json.dumps(new, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]
    return {"id": code, "from": start, "to": end, "new": len(new), "already_there": len(twice), "skipped_rows": got["skipped"], "assumed": got["assumed"],
            "spent": sum(r["amount"] for r in new if r["kind"] == "expense"), "income": sum(r["amount"] for r in new if r["kind"] == "income"),
            "own_accounts": sum(r["kind"] == "transfer" for r in new), "categories": sorted(totals.values(), key=lambda t: -t["amount"]),
            "unplaced": sorted(unplaced.values(), key=lambda u: -u["amount"])[:30], "entries": new}


def save(book: Book, data: bytes, look_id: str, categories=None, day_first=None, plus_is=None) -> dict:
    """Saves exactly what look() showed under this id."""
    seen = look(book, data, categories, day_first, plus_is)
    if not look_id or seen["id"] != look_id:
        raise ValueError(CHANGED)
    if not seen["new"]:
        raise ValueError("everything in this statement is already in the notebook")
    planned = [{"row": {k: v for k, v in r.items() if k not in ("sure", "text")}, "text": r["text"]} for r in seen["entries"]]
    book.link(planned)
    names = {n.lower(): n for n in book.categories("income") + book.categories("expense")}

    def work(c):
        for w, category in (categories or {}).items():
            word = money.words(w)
            if word and names.get(str(category).strip().lower()):
                c.put("rules", {"word": word, "category": names[str(category).strip().lower()]})
        return book._write(c, planned)
    change, saved = book._change(f"Took over a statement, {seen['from']} to {seen['to']}", work)
    return {"change": change, "written": len(saved), "already_there": seen["already_there"], "from": seen["from"], "to": seen["to"], "spent": seen["spent"], "income": seen["income"],
            "bills_paid": [r["bill"] for r in saved if r.get("bill")]}
