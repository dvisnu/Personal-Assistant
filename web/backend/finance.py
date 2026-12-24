"""The Finance page. Same code as the Finance agent (plugins/finance), so both follow the same rules.
The numbers never come from an AI. The assistant beside them is in finance_ai.py.

The agent asks before it deletes or takes over a statement. On the page you pressed the button yourself: it
happens at once, and the page offers Undo.
"""
from __future__ import annotations

import base64
import binascii
import re
from pathlib import Path

from .config import STORAGE, finance_book, finance_export, finance_insights, finance_money, finance_reports, finance_statement
from .finance_ai import FinanceAI

SHOWN = 100  # rows of a statement the page shows before you save it


def camel(value):
    if isinstance(value, dict):
        return {re.sub(r"_(\w)", lambda m: m[1].upper(), k): v if k == "body" else camel(v) for k, v in value.items()}  # body goes back to do() as it is
    return [camel(v) for v in value] if isinstance(value, list) else value


def _nobody(_system, _messages):
    raise RuntimeError("no model is connected")


class Finance:
    def __init__(self, root: Path = STORAGE, ask=None, model=lambda: None, **kw):
        """ask(system, messages) -> text: the model picked for the Finance agent."""
        self.book = finance_book.Book(root, **kw)
        self.ai = FinanceAI(self.book, ask or _nobody, model, self._run)

    def state(self, month: str = "") -> dict:
        """Everything the page shows, for one month."""
        with self.book.reading():
            return self._state(month)

    def _state(self, month: str) -> dict:
        b, now = self.book, f"{self.book.today:%Y-%m}"
        try:
            currency = b.currency()
        except ValueError:
            return {"currency": None, "now": now, "today": b.today.isoformat()}
        overview = finance_reports.overview(b, month)
        m = overview["month"]
        start = b.rows("SELECT MIN(date) AS d FROM entries")[0]["d"]
        ai = self.ai.state(overview) if overview["current"] else {**self.ai.progress(), "story": finance_insights.story(b, overview), "notes": [], "unclear": []}
        return camel({
            "ai": ai,
            "currency": currency, "decimals": finance_money.decimals(currency), "now": now, "today": b.today.isoformat(), "first": min(start[:7] if start else now, now), "overview": overview,
            "entries": b.find(f"{m}-01", f"{m}-31", limit=2000)["entries"], "bills": finance_reports.bills(b), "trends": finance_reports.trends(b, 6)["months"],
            "categories": {"expense": b.categories("expense"), "income": b.categories("income")}, "every": list(finance_book.EVERY), "needs": sorted(finance_book.NEEDS),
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
        return camel(self._run(action, a))

    def _run(self, action: str, a: dict) -> dict:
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
            "bill-pay": lambda: b.pay_bill(a.get("id"), a.get("amount"), a.get("date"), a.get("due"), bool(a.get("keep"))),
            "bill-skip": lambda: b.skip_bill(a.get("id")),
            "bill-match": lambda: b.match_bill(a.get("id"), a.get("entry")),
            "bill-not": lambda: b.keep("not_a_payment", (b.note("not_a_payment", []) + [f"{a.get('id')}:{a.get('entry')}"])[-300:]) or {},
            "bill-catch-up": lambda: b.catch_up(a.get("id"), bool(a.get("paid"))),
            "income": lambda: b.month_income(a.get("amount"), a.get("month"), a.get("date")),
            "goal-buy": lambda: b.buy_goal(a.get("id"), a.get("amount"), a.get("category"), a.get("date"), bool(a.get("new_category"))),
            "goal-add": lambda: b.add_goal(a.get("name"), a.get("target"), a.get("by"), a.get("monthly")),
            "goal-change": lambda: b.change_goal(a.get("id"), a),
            "goal-save": lambda: b.save_to_goal(a.get("id"), a.get("amount"), bool(a.get("take_out"))),
            "goals-put": b.put_all,
            "leftover": lambda: b.give_leftover(a.get("id"), a.get("amount")),
            "leftover-cover": lambda: b.cover_short(a.get("id")),
            "leftover-use": lambda: b.use_leftover(a.get("amount")),
            "leftover-set": lambda: b.set_leftover(a.get("amount")),
            "add-all": lambda: b.add([{**i, "source": "page"} for i in a.get("entries") or []]),
            "settle": lambda: b.settle(a.get("person"), a.get("amount")),
            "lend": lambda: b.lend(a.get("person"), a.get("amount"), bool(a.get("i_owe")), a.get("what") or "", a.get("date")),
            "currency": lambda: b.set_currency(a.get("currency")),
            "statement-look": lambda: self._look(a),
            "statement-save": lambda: self._save(a),
            "export": lambda: finance_export.write(b, a.get("month")),
            "undo": lambda: b.undo(a.get("change")),
            # the assistant
            "ai": self.ai.progress,
            "ai-send": lambda: self.ai.send(a.get("text") or ""),
            "ai-look": lambda: self.ai.look(bool(a.get("force"))),
            "ai-stop": self.ai.stop,
            "ai-clear": self.ai.clear,
            "ai-again": lambda: self.ai.again(a.get("id")),
            "ai-hide": lambda: b.keep("ai_gone", (b.note("ai_gone", []) + [str(a.get("id"))])[-200:]) or {},
            "ai-sort": lambda: {"sorted": list(self.ai.sort(a.get("names") or []).items())},
            "ai-plan": lambda: self.ai.plan(a.get("income"), a.get("save"), a.get("wish") or ""),
        }
        if action not in actions:
            raise ValueError(f"unknown action: {action}")
        return actions[action]()
