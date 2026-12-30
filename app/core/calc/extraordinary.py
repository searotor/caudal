"""Possible extraordinary expenses and income (SPEC 16.2.6): pure, it only proposes."""

from __future__ import annotations

from bisect import bisect_left
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal
from functools import cache
from statistics import median
from typing import Final

from app.core.calc.cashflow import add_months, month_start
from app.core.calc.model import CategoryInfo, CountedRow, Direction
from app.core.calc.numeric import ZERO, in_calc_context

EXTRA_MIN: Final = Decimal("150")
WINDOW_MONTHS: Final = 12
MIN_MONTHS: Final = 3
# What comes back every month at much the same price (a rent that goes up) is no surprise.
NEAR_MONTHS: Final = 6
REPEATED_MONTHS: Final = 3
SIMILAR: Final = Decimal("0.1")
COMES_BACK: Final = (5, 6, 7, 11, 12, 13)  # months: the two extra pays of a year, and next year's


@in_calc_context
def suggest_extraordinary(
    rows: Sequence[CountedRow],
    categories: Mapping[int, CategoryInfo],
    *,
    side: Direction = "expense",
) -> dict[int, Decimal]:
    """Movement id -> what its first-level category usually spent in a month, back then.

    An expense is proposed when it alone exceeds `EXTRA_MIN` and the median of the monthly totals
    of its first-level category over the twelve complete months before its own: an old expense is
    compared with the life of that time, not of today. A month without spending counts as zero,
    from the month of the oldest row on; with fewer than three months nothing is proposed. Nor is
    what repeats: in three of the months up to six before or after, its own category has another
    expense within a tenth of its amount. `rows`
    must therefore reach back a year more than what is asked about. Those already set apart are
    not proposed; a row cannot tell that the user said "no", so the caller leaves those out.

    With `side` "income", the same of what came in, but an extra pay is not one: nothing is
    proposed of who has paid in three of the months up to six before or after, by `text_key`, nor
    what had another alike half a year or a year away. The budget only asks for the expenses:
    income is set apart when the user says so, never on its own.
    """
    if not rows:
        return {}
    oldest = month_start(min(r.on for r in rows))

    def top(category_id: int) -> int:
        parent = categories[category_id].parent_id
        return category_id if parent is None else parent

    totals: dict[tuple[int, date], Decimal] = defaultdict(lambda: ZERO)
    values: dict[tuple[int, date], list[Decimal]] = defaultdict(list)
    paid: dict[str, set[date]] = defaultdict(set)  # who pays -> the months it did
    for r in rows:
        if r.side == side and r.category_id is not None:
            totals[(top(r.category_id), month_start(r.on))] += r.value
            values[(r.category_id, month_start(r.on))].append(r.value)
        if side == "income" and r.side == side and r.text_key is not None and r.value > 0:
            paid[r.text_key].add(month_start(r.on))
    for amounts in values.values():
        amounts.sort()

    @cache
    def usual(parent: int, month: date) -> Decimal | None:
        window = [add_months(month, -k) for k in range(1, WINDOW_MONTHS + 1)]
        window = [w for w in window if w >= oldest]
        if len(window) < MIN_MONTHS:
            return None
        return median(totals.get((parent, w), ZERO) for w in window)

    def alike(category: int, month: date, value: Decimal) -> bool:
        amounts = values.get((category, month))
        if not amounts:
            return False
        at = bisect_left(amounts, value * (1 - SIMILAR))
        return at < len(amounts) and amounts[at] <= value * (1 + SIMILAR)

    around = [k for k in range(-NEAR_MONTHS, NEAR_MONTHS + 1) if k]

    def repeats(category: int, month: date, value: Decimal) -> bool:
        seen = sum(alike(category, add_months(month, k), value) for k in around)
        return seen >= REPEATED_MONTHS

    def usual_income(r: CountedRow, category: int, month: date) -> bool:
        months = paid.get(r.text_key or "", set())
        if sum(add_months(month, k) in months for k in around) >= REPEATED_MONTHS:
            return True
        return any(
            alike(category, add_months(month, sign * k), r.value)
            for k in COMES_BACK
            for sign in (-1, 1)
        )

    found: dict[int, Decimal] = {}
    for r in rows:
        if r.side != side or r.category_id is None or r.extraordinary or r.value <= EXTRA_MIN:
            continue
        own = month_start(r.on)
        if side == "income" and usual_income(r, r.category_id, own):
            continue
        month = usual(top(r.category_id), own)
        if month is not None and r.value > month and not repeats(r.category_id, own, r.value):
            found[r.movement_id] = month
    return found
