"""How the closing of a month is said on its days 5, 10, 15 and 25 over the invented households of
`demo/`, against what was spent in the end, and how often it warns for nothing. Each way starts
from the same receipts and the same usual spending of the budget.

`python -m tests.budget.closing [n]` prints the tables, with 300 households if `n` is not said.
"""

from __future__ import annotations

import sys
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from typing import Any

from app.core.calc.budget import (
    WARNING_OVER,
    Estimate,
    EstimateInput,
    MonthPace,
    PaceInput,
    estimate,
    month_pace,
)
from app.core.calc.cashflow import add_months, month_end, month_start
from app.core.calc.model import CountedRow
from tests.budget.methods import ZERO, Book, book, households

DAYS = (5, 10, 15, 25)
WARNING_DAY = 10
MARGINS = (ZERO, WARNING_OVER)  # over the budget, to say that too much is spent
MIN_HISTORY = 8  # months: the closing uses the curve, not the first months of a household

LINEAR = "all linear"
RATE = "receipts on their date, the rest at the pace so far"
SHARE = "receipts on their date, the usual rest spread evenly"
CHOSEN = "chosen: receipts on their date, the usual rest by its curve"
HALF = "candidate: half by its curve, half spread evenly"


@dataclass
class Closing:
    error: dict[int, Decimal] = field(default_factory=lambda: defaultdict(lambda: ZERO))
    bias: dict[int, Decimal] = field(default_factory=lambda: defaultdict(lambda: ZERO))
    warned: dict[Decimal, int] = field(default_factory=lambda: defaultdict(int))


@dataclass
class Measure:
    ways: dict[str, Closing]
    months: int = 0
    within: int = 0  # months that ended inside the budget
    spent: Decimal = ZERO

    def error(self, way: str, day: int) -> Decimal:
        return 100 * self.ways[way].error[day] / self.spent

    def bias(self, way: str, day: int) -> Decimal:
        return 100 * self.ways[way].bias[day] / self.spent

    def false_warnings(self, way: str, margin: Decimal = ZERO) -> Decimal:
        return 100 * Decimal(self.ways[way].warned[margin]) / self.within


def closings(plan: Estimate, found: MonthPace, day: int) -> dict[str, Decimal]:
    """What each way says of the expenses. All but the first know the receipts, paid and to come,
    and add what is left of the contingency."""
    gone = Decimal(day) / month_end(found.month).day
    expenses = [x for x in found.movements if x.direction == "expense"]
    spent = sum((x.value for x in expenses), ZERO)
    due = sum((x.amount for x in found.pending if x.direction == "expense"), ZERO)
    own = sum((x.value for x in expenses if not x.receipt and not x.extraordinary), ZERO)
    known = spent - own - found.contingency.spent + found.contingency.closing + due
    usual = sum(
        (
            x.usual + x.special
            for x in plan.lines
            if x.direction == "expense" and x.month == found.month
        ),
        ZERO,
    )
    left = found.expense.closing - known - own  # of the usual, by its curve
    return {
        LINEAR: spent / gone,
        RATE: known + own / gone,
        SHARE: known + own + usual * (1 - gone),
        CHOSEN: found.expense.closing,
        HALF: known + own + (usual * (1 - gone) + left) / 2,
    }


def early(home: Any) -> Any:
    """The same household with about half of its purchases moved to the first ten days, as after a
    pay. The generator puts them on any day, so that there is no curve to learn."""
    moved = (
        replace(m, trade_date=m.trade_date.replace(day=1 + m.trade_date.day % 10))
        if m.kind == "purchase" and int(m.amount * 100) % 2 == 0
        else m
        for m in home.movements
    )
    return replace(home, movements=tuple(sorted(moved, key=lambda m: m.trade_date)))


def _months(home: Any) -> list[tuple[Book, date]]:
    """The last three months of a household, whole."""
    b, last = book(home), month_start(home.as_of)
    return [(b, add_months(last, -k)) for k in range(3)]


def _seen(data: EstimateInput, rows: list[CountedRow], today: date) -> tuple[Estimate, MonthPace]:
    now = replace(data, today=today, rows=[r for r in rows if r.on <= today])
    return estimate(now), month_pace(PaceInput(now, month_start(today), today))


def _spent(rows: Sequence[CountedRow], month: date) -> Decimal:
    return sum((r.value for r in rows if r.side == "expense" and r.on >= month), ZERO)


def measure(homes: Sequence[Any]) -> Measure:
    """The error is measured without the extraordinary expenses of the month, that nobody can
    expect, nor the contingency. The warnings, with everything: too much is said to be spent when
    the closing is over the budget by more than a margin."""
    out = Measure({way: Closing() for way in (LINEAR, RATE, SHARE, CHOSEN, HALF)})
    for b, month in (x for h in homes if h.months >= MIN_HISTORY for x in _months(h)):
        end = month_end(month)
        rows = [r for r in b.data.rows if r.on <= end]
        plain = [r for r in rows if r.on < month or b.kinds[r.movement_id] != "extraordinary"]
        # with every account loaded up to the day
        data = replace(b.data, data_until={}, months=1)

        real = _spent(plain, month)
        out.months += 1
        out.spent += real
        for day in DAYS:
            plan, pace = _seen(data, plain, month.replace(day=day))
            for way, said in closings(plan, pace, day).items():
                # what was set apart was spent too: only what is left of the reserve is not expected
                reserve = pace.contingency.closing - pace.contingency.spent
                miss = said - (ZERO if way == LINEAR else reserve) - real
                out.ways[way].error[day] += abs(miss)
                out.ways[way].bias[day] += miss
        plan, pace = _seen(data, rows, month.replace(day=WARNING_DAY))
        budget = plan.total(month, "expense")
        if _spent(rows, month) > budget:
            continue
        out.within += 1
        for way, said in closings(plan, pace, WARNING_DAY).items():
            for margin in MARGINS:
                out.ways[way].warned[margin] += said > budget * (1 + margin)
    return out


def table(found: Measure) -> str:
    lines = [f"{'error (bias)':62}" + "".join(f"{f'day {d}':>16}" for d in DAYS)]
    lines += [
        f"{way:62}"
        + "".join(f"{found.error(way, d):7.1f} ({found.bias(way, d):+5.1f})" for d in DAYS)
        for way in found.ways
    ]
    lines.append(f"{f'false warnings on day {WARNING_DAY}':62}over the budget    by 5 %")
    lines += [
        f"{way:62}" + "".join(f"{found.false_warnings(way, x):9.1f} %" for x in MARGINS)
        for way in found.ways
    ]
    lines.append(f"{found.months} months, {found.within} within the budget")
    return "\n".join(lines)


def main() -> None:
    size = int(sys.argv[1]) if len(sys.argv) > 1 else 300
    homes = households().sample(size, 42)
    for title, found in (
        ("Purchases on any day", homes),
        ("Half of the purchases in the first ten days", [early(h) for h in homes]),
    ):
        sys.stdout.write(f"{title}\n{table(measure(found))}\n")


if __name__ == "__main__":
    main()
