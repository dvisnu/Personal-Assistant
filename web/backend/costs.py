"""What AWS Bedrock has cost so far: the tokens AWS counted x AWS's price for that model and region.

Every program that calls AWS notes its calls in one file (plugins/aws-costs/ledger.py): Hermes for the
agents, this server for searches and model tests. Here each call gets its price once, and it's kept.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Optional

from .config import HERMES_HOME, ledger, registry

RATES = {"input_tokens": "in", "output_tokens": "out", "cache_read_tokens": "cache_read", "cache_write_tokens": "cache_write"}


def cost_of(rates: dict, tokens: dict) -> Optional[float]:
    """USD, or None if AWS reported no tokens or we don't know a price that applies."""
    if any(n is None for n in tokens.values()) or any(n and RATES[t] not in rates for t, n in tokens.items()):
        return None
    return sum(n * rates.get(RATES[t], 0) for t, n in tokens.items()) / 1_000_000


class Costs:
    def __init__(self, home: Path = HERMES_HOME):
        self.home = home

    def record(self, model: str, region: str, source: str, usage: Optional[dict]) -> None:
        try:
            ledger.record(self.home, model=model, region=region, source=source, usage=usage)
        except Exception as exc:  # bookkeeping must never break a search
            print(f"aws-costs: a call to {model} wasn't recorded: {exc}")

    def state(self) -> dict:
        known = registry.aws_models()
        rows: dict[str, dict] = {}
        since = None
        if ledger.path(self.home).exists():
            with closing(ledger.connect(self.home)) as db, db:
                for i, model, region, *counts in db.execute(
                        f"SELECT id, model, region, {', '.join(ledger.TOKENS)} FROM calls WHERE cost IS NULL").fetchall():
                    rates = registry.rates(known[model], region) if model in known else {}
                    cost = cost_of(rates, dict(zip(ledger.TOKENS, counts)))
                    if cost is not None:
                        db.execute("UPDATE calls SET cost = ? WHERE id = ?", (cost, i))
                since = db.execute("SELECT MIN(at) FROM calls").fetchone()[0]
                for model, calls, read, written, cost, unpriced in db.execute(
                        "SELECT model, SUM(calls), "
                        "SUM(COALESCE(input_tokens,0) + COALESCE(cache_read_tokens,0) + COALESCE(cache_write_tokens,0)), "
                        "SUM(COALESCE(output_tokens,0)), SUM(COALESCE(cost,0)), "
                        "SUM(CASE WHEN cost IS NULL THEN calls ELSE 0 END) FROM calls GROUP BY model"):
                    rows[model] = {"model": model, "name": known[model]["name"] if model in known else model, "calls": calls,
                                   "read": read, "written": written, "cost": cost, "unpriced": unpriced}
        models = sorted(rows.values(), key=lambda r: (-r["cost"], r["name"]))
        return {"total": sum(r["cost"] for r in models), "calls": sum(r["calls"] for r in models),
                "unpriced": sum(r["unpriced"] for r in models), "models": models,
                "since": datetime.fromtimestamp(since).isoformat(timespec="seconds") if since else None}
