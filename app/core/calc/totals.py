"""Totals of the open positions (0.1.0.dev14): invested (cost of what is still held, FIFO, in the
base currency), market value and unrealised gain. One function, so the Portfolio page and the
Summary page never disagree."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from app.core.calc.model import Holding
from app.core.calc.numeric import calc_context

ZERO = Decimal(0)


@dataclass(frozen=True)
class InvestmentTotals:
    cost: Decimal
    value: Decimal
    unrealized: Decimal
    unrealized_pct: Decimal | None  # unrealized / cost as a fraction; None with no cost
    complete: bool  # False: some position has no known cost (in transit), left out of the cost
    positions: int


def investment_totals(holdings: Iterable[Holding]) -> InvestmentTotals:
    """Of the positions in instruments (cash is left out). The gain uses the cost of what is
    still held, not the net flows: they differ once something was sold."""
    cost = value = unrealized = ZERO
    complete, positions = True, 0
    for h in holdings:
        if h.instrument_id is None:
            continue
        positions += 1
        value += h.value_base
        if h.cost_base is None or h.unrealized_base is None:
            complete = False
            continue
        cost += h.cost_base
        unrealized += h.unrealized_base
    with calc_context():
        pct = unrealized / cost if cost > 0 else None
    return InvestmentTotals(cost, value, unrealized, pct, complete, positions)
