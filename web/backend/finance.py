"""The Finance page. Same code as the Finance agent (plugins/finance), so both follow the same rules; no AI here.

The agent asks before it deletes or takes over a statement. On the page you pressed the button yourself: it
happens at once, and the page offers Undo.
"""
from __future__ import annotations

import base64
import binascii
import re
from pathlib import Path

from .config import STORAGE, finance_book, finance_export, finance_money, finance_reports, finance_statement

SHOWN = 100  # rows of a statement the page shows before you save it


def camel(value):
    if isinstance(value, dict):
        return {re.sub(r"_(\w)", lambda m: m[1].upper(), k): camel(v) for k, v in value.items()}
    return [camel(v) for v in value] if isinstance(value, list) else value


class Finance:
    def __init__(self, root: Path = STORAGE, **kw):
        self.book = finance_book.Book(root, **kw)

    def state(self, month: str = "") -> dict:
        """Everything the page shows, for one month."""
        b, now = self.book, f"{self.book.today:%Y-%m}"
        try:
            currency = b.currency()
        except ValueError:
            return {"currency": None, "now": now}
        overview = finance_reports.overview(b, month)
        m = overview["month"]
        start = b.rows("SELECT MIN(date) AS d FROM entries")[0]["d"]
        return camel({
            "currency": currency, "decimals": finance_money.decimals(currency), "now": now, "first": min(start[:7] if start else now, now), "overview": overview,
            "entries": b.find(f"{m}-01", f"{m}-31", limit=2000)["entries"], "bills": finance_reports.bills(b), "trends": finance_reports.trends(b, 6)["months"],
            "categories": {"expense": b.categories("expense"), "income": b.categories("income")}, "every": list(finance_book.EVERY),
        })

    def find(self, text: str) -> dict:
        return camel(self.book.find(text=text, limit=200))

    def _file(self, a: dict) -> tuple:
        try:
            data = base64.b64decode(str(a.get("data") or ""), validate=True)
        except binascii.Error:
            raise ValueError("the file didn't arrive in one piece: try again") from None
        return data, a.get("categories") or {}, a.get("dayFirst"), a.get("plusIs")

    def _look(self, a: dict) -> dict:
        seen = finance_statement.look(self.book, *self._file(a))
        return {**seen, "entries": seen["entries"][:SHOWN]}

    def _save(self, a: dict) -> dict:
        data, *how = self._file(a)
        return finance_statement.save(self.book, data, str(a.get("id") or ""), *how)

    def do(self, action: str, a: dict) -> dict:
        b = self.book
        actions = {
            "quick": lambda: b.quick(a.get("text") or ""),
            "add": lambda: b.add([{**a, "source": "page"}]),
            "change": lambda: b.change(a.get("ids") or [], a),
            "delete": lambda: b.delete(a.get("what") or "", a.get("ids") or []),
            "budgets": lambda: b.set_budgets(a.get("budgets") or [], a.get("month")),
            "plan": lambda: finance_reports.plan(b, a.get("income"), a.get("save")),
            "bill-add": lambda: b.add_bill(a),
            "bill-change": lambda: b.change_bill(a.get("id"), a),
            "bill-pay": lambda: b.pay_bill(a.get("id"), a.get("amount"), a.get("date")),
            "bill-skip": lambda: b.skip_bill(a.get("id")),
            "goal-add": lambda: b.add_goal(a.get("name"), a.get("target"), a.get("by")),
            "goal-change": lambda: b.change_goal(a.get("id"), a),
            "goal-save": lambda: b.save_to_goal(a.get("id"), a.get("amount"), bool(a.get("take_out"))),
            "settle": lambda: b.settle(a.get("person"), a.get("amount")),
            "lend": lambda: b.lend(a.get("person"), a.get("amount"), bool(a.get("i_owe"))),
            "currency": lambda: b.set_currency(a.get("currency")),
            "statement-look": lambda: self._look(a),
            "statement-save": lambda: self._save(a),
            "export": lambda: finance_export.write(b, a.get("month")),
            "undo": lambda: b.undo(a.get("change")),
        }
        if action not in actions:
            raise ValueError(f"unknown action: {action}")
        return camel(actions[action]())
