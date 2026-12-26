"""Detection of recurring planned items (SPEC 5.8.3): pure, deterministic, nothing is created.

The result does not depend on the order of the input rows. Import `app.core.calc.recurring`.
"""

from __future__ import annotations

import calendar
from collections import defaultdict
from collections.abc import Hashable, Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from functools import lru_cache
from typing import Literal

from app.core.calc.cashflow import add_months, month_start
from app.core.calc.forecast import (
    RECUR_MAX_PER_MONTH,
    RECUR_TOLERANCE,
    UNPLANNED_WINDOW,
    covering_categories,
    is_covered_category,
)
from app.core.calc.model import CategoryInfo, CountedRow, Direction, GroupKey, PlannedItemInfo
from app.core.calc.numeric import ZERO, in_calc_context
from app.core.types import Money

CENT = Decimal("0.01")
MONTHLY_MIN = 3  # months of the window that must count and be within the reference
QUARTERLY_MIN = 3  # charges of the last 12 months, three months apart


@dataclass(frozen=True)
class RecurringProposal:
    direction: Direction
    group: GroupKey
    recurrence: Literal["monthly", "quarterly", "yearly", "months"]
    months: frozenset[int]
    expected: Money
    amount_min: Money
    amount_max: Money
    fixed: bool
    first_due: date
    category_id: int | None
    movement_ids: tuple[int, ...]  # the movements that justify it
    # Currency of the amounts when every movement of the group has the same one (the item must
    # keep it to link with them, SPEC 5.8.4); None = mixed, the amounts are in the base currency.
    currency: str | None = None


def group_of(row: CountedRow) -> tuple[Direction, GroupKey] | None:
    """(direction by sign, counterparty key or else category); None if it has neither."""
    if row.amount == 0:
        return None
    direction: Direction = "income" if row.amount > 0 else "expense"
    if row.cp_key is not None:
        return direction, ("counterparty", row.cp_key)
    if row.category_id is not None:
        return direction, ("category", str(row.category_id))
    return None


def covered_groups(
    rows: Sequence[CountedRow],
    items: Sequence[PlannedItemInfo],
    linked: Mapping[int, int],
    categories: Mapping[int, CategoryInfo],
    today: date,
    horizon_months: int,
) -> frozenset[tuple[Direction, GroupKey]]:
    """Groups that an active planned item already covers (SPEC 5.8.3, «Exclusiones»)."""
    active = {p.id: p for p in items if p.active}
    out: set[tuple[Direction, GroupKey]] = set()
    by_direction = {
        d: covering_categories(
            (p for p in active.values() if p.direction == d),
            today,
            horizon_months,
            UNPLANNED_WINDOW,
        )
        for d in ("income", "expense")
    }
    for p in active.values():
        if p.counterparty_key is not None:
            out.add((p.direction, ("counterparty", p.counterparty_key)))
    for r in rows:
        if r.text_key is not None and r.amount != 0 and linked.get(r.movement_id) in active:
            out.add(("income" if r.amount > 0 else "expense", ("counterparty", r.text_key)))
        key = group_of(r)
        if key is None:
            continue
        direction, (kind, _) = key
        if linked.get(r.movement_id) in active or (
            kind == "category"
            and is_covered_category(r.category_id, by_direction[direction], categories)
        ):
            out.add(key)
    return frozenset(out)


Grouped = dict[tuple[Direction, GroupKey], dict[date, list[CountedRow]]]


def _grouped(rows: Iterable[CountedRow]) -> Grouped:
    out: Grouped = defaultdict(lambda: defaultdict(list))
    for r in rows:
        key = group_of(r)
        if key is not None:
            out[key][month_start(r.on)].append(r)
    return out


def _median(values: Sequence[Decimal]) -> Decimal:
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2


def _within(amount: Decimal, reference: Decimal) -> bool:
    return abs(amount - reference) <= RECUR_TOLERANCE * reference


def _single_currency(months: Mapping[date, list[CountedRow]]) -> str | None:
    found = {r.currency for rows in months.values() for r in rows}
    return next(iter(found)) if len(found) == 1 else None


def _amounts(
    months: Mapping[date, list[CountedRow]], *, original: bool = False
) -> dict[date, Decimal]:
    """A_g(m) of the months that count (1 ≤ N ≤ RECUR_MAX_PER_MONTH), in the base currency or,
    with `original`, in that of the movements."""
    return {
        m: sum((abs(r.amount if original else r.amount_base) for r in found), ZERO)
        for m, found in months.items()
        if 1 <= len(found) <= RECUR_MAX_PER_MONTH
    }


@lru_cache(maxsize=4096)
def _window(month: date, span: int) -> tuple[date, ...]:
    """The `span` months that end in `month`, oldest first (asked again for every group)."""
    return tuple(add_months(month, -k) for k in range(span - 1, -1, -1))


def _monthly(amounts: Mapping[date, Decimal], month: date) -> tuple[Decimal, list[date]] | None:
    """The monthly rule with W = {month − 3, …, month}: (a*, D) or None."""
    window = _window(month, 4)
    q = [m for m in window if m in amounts]
    if len(q) < MONTHLY_MIN:
        return None
    reference = _median([amounts[m] for m in q])
    d = [m for m in q if _within(amounts[m], reference)]
    return (reference, d) if len(d) >= MONTHLY_MIN else None


@in_calc_context
def monthly_recurrent_groups(
    rows: Sequence[CountedRow], month: date
) -> frozenset[tuple[Direction, GroupKey]]:
    """Groups that meet the monthly rule for `month` (SPEC 5.12)."""
    return MonthlyGroups(rows).at(month)


class MonthlyGroups:
    """The monthly rule for many months over the same rows, grouped once."""

    @in_calc_context
    def __init__(self, rows: Sequence[CountedRow]) -> None:
        self._amounts = {key: _amounts(months) for key, months in _grouped(rows).items()}

    @in_calc_context
    def at(
        self, month: date, among: AbstractSet[tuple[Direction, GroupKey]] | None = None
    ) -> frozenset[tuple[Direction, GroupKey]]:
        """The groups that meet the rule for `month`; with `among`, only those are looked at."""
        start = month_start(month)
        keys: Iterable[tuple[Direction, GroupKey]] = self._amounts if among is None else among
        return frozenset(k for k in keys if _monthly(self._amounts.get(k, {}), start) is not None)


def _next_due(after: date, day: int, months: AbstractSet[int]) -> date:
    """First date ≥ `after` with that day (clamped to the month end), in `months` if any."""
    first = month_start(after)
    for k in range(0, 26):
        m = add_months(first, k)
        if months and m.month not in months:
            continue
        due = m.replace(day=min(day, calendar.monthrange(m.year, m.month)[1]))
        if due >= after:
            return due
    raise ValueError("no due date")  # pragma: no cover - two years always contain one


def _quarterly(
    months: Mapping[date, object], amounts: Mapping[date, Decimal], ref: date
) -> tuple[Decimal, list[date]] | None:
    """(a*, D): every month with movements in the last 12 falls on the same quarter step, at
    least QUARTERLY_MIN of them count and are within the reference, and the last is recent."""
    year = _window(ref, 12)
    present = [m for m in year if m in months]
    if len(present) < QUARTERLY_MIN or len({(m.month - 1) % 3 for m in present}) != 1:
        return None
    counted = [m for m in present if m in amounts]
    if len(counted) < QUARTERLY_MIN or counted[-1] < add_months(ref, -2):
        return None
    reference = _median([amounts[m] for m in counted])
    passing = [m for m in counted if _within(amounts[m], reference)]
    return (reference, passing) if len(passing) >= QUARTERLY_MIN else None


def _propose(
    direction: Direction,
    group: GroupKey,
    months: Mapping[date, list[CountedRow]],
    ref: date,
    today: date,
) -> tuple[Decimal, RecurringProposal] | None:
    """The proposal of one group with its amount in the base currency (for the order)."""
    currency = _single_currency(months)
    amounts = _amounts(months, original=currency is not None)
    chosen: set[int] = set()
    due_months: set[int] = set()
    recurrence: Literal["monthly", "quarterly", "yearly", "months"]
    if (found := _monthly(amounts, ref)) is not None:
        reference, passing = found
        recurrence = "monthly"
        values = [amounts[m] for m in passing]
        used = list(passing)
    elif (found := _quarterly(months, amounts, ref)) is not None:
        reference, passing = found
        recurrence = "quarterly"
        values = [amounts[m] for m in passing]
        used = list(passing)
        due_months = {(passing[-1].month - 1 + 3 * k) % 12 + 1 for k in range(4)}
    else:
        year = {add_months(ref, -k) for k in range(12)}
        if len([m for m in months if m in year]) > 2:
            return None
        passing = []
        used = []
        values = []
        for m in sorted(year):
            before = add_months(m, -12)
            if m not in amounts or before not in amounts:
                continue
            pair = [amounts[m], amounts[before]]
            middle = _median(pair)
            if _within(pair[0], middle) and _within(pair[1], middle):
                passing.append(m)
                used += [m, before]
                values += pair
        chosen = {m.month for m in passing}
        due_months = chosen
        if len(chosen) == 1:
            recurrence = "yearly"
        elif len(chosen) == 2:
            recurrence = "months"
        else:
            return None
        reference = _median(values)
    last = max((r for r in months[max(passing)]), key=lambda r: (r.on, r.movement_id))
    justifying = sorted((r for m in used for r in months[m]), key=lambda r: (r.on, r.movement_id))
    if group[0] == "category":
        category: int | None = int(group[1])
    else:
        common = {r.category_id for r in justifying}
        category = next(iter(common)) if len(common) == 1 else None
    lowest = min(values).quantize(CENT, rounding=ROUND_HALF_EVEN)
    highest = max(values).quantize(CENT, rounding=ROUND_HALF_EVEN)
    # Proposals are ordered by their value in the base currency (exactly `expected` when
    # the group is already in it).
    in_base = sum((abs(r.amount_base) for r in justifying), ZERO)
    in_currency = sum((abs(r.amount if currency else r.amount_base) for r in justifying), ZERO)
    expected = reference.quantize(CENT, rounding=ROUND_HALF_EVEN)
    return (
        expected if in_base == in_currency else expected * in_base / in_currency,
        RecurringProposal(
            direction=direction,
            group=group,
            recurrence=recurrence,
            months=frozenset(chosen) if recurrence == "months" else frozenset(),
            expected=expected,
            amount_min=lowest,
            amount_max=highest,
            fixed=min(values) == max(values),
            first_due=_next_due(today + timedelta(days=1), last.on.day, due_months),
            category_id=category,
            movement_ids=tuple(r.movement_id for r in justifying),
            currency=currency,
        ),
    )


@in_calc_context
def detect_recurring(
    rows: Sequence[CountedRow],
    ref_month: date,
    today: date,
    *,
    excluded: AbstractSet[tuple[Direction, GroupKey]],
) -> list[RecurringProposal]:
    """Proposals over the 24 complete months that end in `ref_month` (SPEC 5.8.3).

    First the groups by counterparty key or category; then, among the movements none of those
    proposes or excludes, the groups of the same text without numbers (`text_key`)."""
    ref = month_start(ref_month)
    first = add_months(ref, -23)
    until = add_months(ref, 1)
    window = [r for r in rows if first <= r.on < until]
    out: list[tuple[Decimal, RecurringProposal]] = []
    taken = set(excluded)
    for key, months in _grouped(window).items():
        if key in excluded:
            continue
        found = _propose(key[0], key[1], months, ref, today)
        if found is not None:
            out.append(found)
            taken.add(key)
    texts: dict[tuple[Direction, str], list[CountedRow]] = defaultdict(list)
    for r in window:
        if r.text_key is not None and r.amount != 0:
            texts[("income" if r.amount > 0 else "expense", r.text_key)].append(r)
    for (direction, text), found_rows in texts.items():
        group: GroupKey = ("counterparty", text)
        if (direction, group) in excluded or any(group_of(r) in taken for r in found_rows):
            continue
        by_month: dict[date, list[CountedRow]] = defaultdict(list)
        for r in found_rows:
            by_month[month_start(r.on)].append(r)
        found = _propose(direction, group, by_month, ref, today)
        if found is not None:
            out.append(found)
    out.sort(key=lambda x: (x[1].direction != "income", -x[0], x[1].group))
    return [p for _, p in out]


Periodicity = Literal["monthly", "quarterly", "yearly"]


def _alike_amounts(
    found: list[tuple[Decimal, date, int]],
) -> Iterable[list[tuple[Decimal, date, int]]]:
    """`found` (amount, date, id) in runs whose amounts stay within the tolerance of the first."""
    found.sort()
    start = 0
    for i in range(1, len(found) + 1):
        if i == len(found) or found[i][0] > found[start][0] * (1 + RECUR_TOLERANCE):
            yield found[start:i]
            start = i


@in_calc_context
def recurring_movements(
    entries: Iterable[tuple[int, Hashable, date, Decimal]],
) -> dict[int, Periodicity]:
    """(movement id, group, date, amount) -> the periodicity of each movement that was part of a
    recurring series at any moment of the history (category suggestions, SPEC 5.10).

    The rules are those of the proposals, applied month by month. A group is first split by the
    size of the amount, so a fixed monthly charge is found among one-off ones of the same payee."""
    groups: dict[Hashable, list[tuple[Decimal, date, int]]] = defaultdict(list)
    for movement_id, group, on, amount in entries:
        if on.year > 1:  # the rules look up to a year back: an imported year 1 has none
            groups[group].append((abs(amount), on, movement_id))
    out: dict[int, Periodicity] = {}
    for found in groups.values():
        for run in _alike_amounts(found):
            if len(run) >= 2:
                out.update(_periodicity(run))
    return out


def _periodicity(run: list[tuple[Decimal, date, int]]) -> dict[int, Periodicity]:
    months: dict[date, list[tuple[Decimal, int]]] = defaultdict(list)
    for amount, on, movement_id in run:
        months[month_start(on)].append((amount, movement_id))
    amounts = {
        m: sum((a for a, _ in found), ZERO)
        for m, found in months.items()
        if len(found) <= RECUR_MAX_PER_MONTH
    }
    marked: dict[date, Periodicity] = {}
    for month in sorted(amounts):
        if (monthly := _monthly(amounts, month)) is not None:
            marked.update(dict.fromkeys(monthly[1], "monthly"))
    for month in sorted(amounts):
        if month in marked:
            continue
        if (quarterly := _quarterly(months, amounts, month)) is not None:
            for passing in quarterly[1]:
                marked.setdefault(passing, "quarterly")
        before = _window(month, 13)[0]
        if before in amounts and sum(x in months for x in _window(month, 12)) <= 2:
            middle = _median([amounts[month], amounts[before]])
            if _within(amounts[month], middle) and _within(amounts[before], middle):
                marked.setdefault(month, "yearly")
                marked.setdefault(before, "yearly")
    return {
        movement_id: marked[month]
        for month, found in months.items()
        if month in marked
        for _, movement_id in found
    }
