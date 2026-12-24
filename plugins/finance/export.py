"""Writes a month into storage/finance/: a CSV for Excel and a report to read. Never replaces a file."""
from __future__ import annotations

import csv
import os
from pathlib import Path

if __package__:
    from . import money, reports
    from .book import Book
else:  # tests
    import money
    import reports
    from book import Book

FOLDER = "finance"


def _free(folder: Path, name: str, suffix: str) -> Path:
    n = 1
    while (path := folder / f"{name}{'' if n == 1 else f' ({n})'}{suffix}").exists():
        n += 1
    return path


def _cell(text: str) -> str:
    """Excel runs a cell that starts with = + - @ as a formula, and a shop's name on a statement can be anything."""
    return "'" + text if text[:1] in "=+-@\t\r" and text else text


def _md(text) -> str:
    return str(text).replace("|", "/")


def write(book: Book, start=None, end=None) -> dict:
    """start, end: months (YYYY-MM). Default: this month."""
    first = money.month(start, book.today)
    last = money.month(end, book.today) if end else first
    if last < first:
        raise ValueError("the last month is before the first one")
    cur, places = book.currency(), money.decimals(book.currency())
    rows = book.rows("SELECT * FROM entries WHERE date BETWEEN ? AND ? ORDER BY date, id", f"{first}-01", f"{last}-31")
    if not rows:
        raise ValueError(f"nothing is written down for {first}" + (f" to {last}" if last != first else ""))
    folder = book.root / FOLDER
    folder.mkdir(exist_ok=True)
    name = first if first == last else f"{first} to {last}"
    table = _free(folder, name, ".csv")
    with table.open("x", encoding="utf-8-sig", newline="") as fh:  # with the mark Excel needs to read ₹ and accents
        out = csv.writer(fh)
        out.writerow(["Date", "Kind", "Category", "What", f"Amount ({cur})"])
        for r in rows:
            out.writerow([r["date"], r["kind"], _cell(r["category"]), _cell(r["what"]), f"{r['amount'] / 10 ** places:.{places}f}"])
    report = _free(folder, f"{name} report", ".md")
    with report.open("x", encoding="utf-8", newline="\n") as fh:
        fh.write(_report(book, first, last, rows))
    return {"files": [os.path.join(FOLDER, p.name).replace("\\", "/") for p in (table, report)], "entries": len(rows)}


def _report(book: Book, first: str, last: str, rows: list[dict]) -> str:
    show, spent = book.show, sum(r["amount"] for r in rows if r["kind"] == "expense")
    income = sum(r["amount"] for r in rows if r["kind"] == "income")
    lines = [f"# Finance report {first}" + (f" to {last}" if last != first else ""), "", f"Written on {book.today}.", "",
             f"- Came in: {show(income)}", f"- Spent: {show(spent)}", f"- Difference: {show(income - spent)}", ""]
    if first == last:
        o = reports.overview(book, first)
        lines += ["## Spending by category", "", "| Category | Spent | Limit | Left |", "|---|---:|---:|---:|"]
        lines += [f"| {_md(c['category'])} | {show(c['spent'])} | {show(c['limit']) if c['limit'] else ''} | {show(c['left']) if c['limit'] else ''} |" for c in o["categories"]]
        if o["biggest"]:
            lines += ["", "## Biggest expenses", ""] + [f"- {b['date']}: {_md(b['what'])}, {show(b['amount'])}" for b in o["biggest"]]
    else:
        lines += ["## Spending by category", "", "| Category | Spent |", "|---|---:|"]
        lines += [f"| {_md(c)} | {show(a)} |" for c, a in sorted(reports._by_category(rows).items(), key=lambda x: -x[1])]
        lines += ["", "## By month", "", "| Month | Came in | Spent |", "|---|---:|---:|"]
        for m in sorted({r["date"][:7] for r in rows}):
            here = [r for r in rows if r["date"].startswith(m)]
            lines.append(f"| {m} | {show(reports._sum(here, 'income'))} | {show(reports._sum(here, 'expense'))} |")
    return "\n".join(lines) + "\n"
