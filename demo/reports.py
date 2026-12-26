"""Income and expense reports (SPEC 5.11): the demo's independent reference (phase 8a).

Pure Python over the canonical ledger JSON (demo/LEDGER_FORMAT.md) and the category that
demo/cashflow.py assigned to each counted movement. Nothing here imports app/. All data is
invented.

- breakdown per month: value by category (a child also adds to its first-level parent) and side;
  uncategorized movements by their sign;
- counterparties per month and side: movements grouped by the normalized counterparty, or else
  by the normalized description (never mixed), with count and net value.
"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Any

from cashflow import CATEGORY_KINDS, UNCATEGORIZED, _cents, _parent_of, normalize

SIDES = ("income", "expense")


def compute(ledger: dict[str, Any], cashflow: dict[str, Any], seed: int) -> dict[str, Any]:
    """The oracle document of `expected/reports.json` (see demo/README.md)."""
    by_id = {str(m["id"]): m for m in ledger["movements"]}
    values: dict[tuple[str, str, str], Decimal] = defaultdict(Decimal)
    parties: dict[tuple[str, str, str, str], list[Decimal]] = defaultdict(list)
    for ident, category in cashflow["assignments"].items():
        movement = by_id[ident]
        month = movement["trade_date"][:7]
        amount = Decimal(movement["amount"])
        if category is None:
            side = "income" if amount > 0 else "expense"
        elif CATEGORY_KINDS[category] == "internal":
            continue
        else:
            side = CATEGORY_KINDS[category]
        value = amount if side == "income" else -amount
        key = UNCATEGORIZED if category is None else category
        values[(month, side, key)] += value
        parent = None if category is None else _parent_of(category)
        if parent is not None:
            values[(month, side, parent)] += value
        party = normalize(movement.get("counterparty"))
        source, text = ("cp", party) if party else ("desc", normalize(movement.get("description")))
        parties[(month, side, source if text else "", text)].append(value)

    months: dict[str, Any] = {}
    for entry in cashflow["months"]:
        month = entry["month"]
        document: dict[str, Any] = {}
        for side in SIDES:
            ranking = [
                {"text": text, "count": len(found), "value": _cents(sum(found, Decimal(0)))}
                for (m, s, _source, text), found in parties.items()
                if (m, s) == (month, side) and sum(found, Decimal(0)) > 0
            ]
            ranking.sort(key=lambda r: (-Decimal(r["value"]), r["text"]))
            document[side] = {
                "total": entry[side],
                "by_category": {
                    code: _cents(value)
                    for (m, s, code), value in sorted(values.items())
                    if (m, s) == (month, side) and value != 0
                },
                "counterparties": ranking,
            }
        months[month] = document
    return {
        "schema": 1,
        "description": "Invented demo oracle: income and expense reports (SPEC 5.11)",
        "seed": seed,
        "base_currency": cashflow["base_currency"],
        "months": months,
    }
