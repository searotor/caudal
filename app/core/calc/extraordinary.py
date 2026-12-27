"""Possible extraordinary expenses (SPEC 16.2.6): pure, it only proposes."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal
from statistics import median
from typing import Final

from app.core.calc.cashflow import add_months, month_start
from app.core.calc.model import CategoryInfo, CountedRow
from app.core.calc.numeric import ZERO, in_calc_context

EXTRA_MIN: Final = Decimal("150")
WINDOW_MONTHS: Final = 12
MIN_MONTHS: Final = 3


@in_calc_context
def suggest_extraordinary(
    rows: Sequence[CountedRow], categories: Mapping[int, CategoryInfo], today: date
) -> dict[int, Decimal]:
    """Movement id -> what its first-level category usually spends in a month.

    An expense is proposed when it alone exceeds `EXTRA_MIN` and the median of the monthly totals
    of its first-level category over the twelve complete months before `today`, taken without it.
    A month without spending counts as zero, from the month of the oldest row on; with fewer than
    three months nothing is proposed. `rows` must therefore reach back before the window when the
    data does. Those already set apart are not proposed; a row cannot tell that the user said
    "no", so the caller leaves those out.
    """
    end = month_start(today)
    if not rows:
        return {}
    month = max(month_start(min(r.on for r in rows)), add_months(end, -WINDOW_MONTHS))
    window: list[date] = []
    while month < end:
        window.append(month)
        month = add_months(month, 1)
    if len(window) < MIN_MONTHS:
        return {}

    def top(category_id: int) -> int:
        parent = categories[category_id].parent_id
        return category_id if parent is None else parent

    totals: dict[tuple[int, date], Decimal] = defaultdict(lambda: ZERO)
    for r in rows:
        if r.side == "expense" and r.category_id is not None:
            totals[(top(r.category_id), month_start(r.on))] += r.value
    found: dict[int, Decimal] = {}
    for r in rows:
        if r.side != "expense" or r.category_id is None or r.extraordinary or r.value <= EXTRA_MIN:
            continue
        parent, own = top(r.category_id), month_start(r.on)
        usual = median(
            totals.get((parent, m), ZERO) - (r.value if m == own else ZERO) for m in window
        )
        if r.value > usual:
            found[r.movement_id] = usual
    return found
