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
from typing import Final, Literal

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


# ---------------------------------------------------------------- what repeats (SPEC 16.3.3)

SeriesKey = tuple[Literal["group", "text"], str]  # a counterparty group or a text of its own

SERIES_MONTHS: Final = 25  # complete months read: two yearly charges and their margin
VARIABLE_MONTHS: Final = 6
VARIABLE_MIN: Final = 4
VARIABLE_DAYS: Final = 10
SHIFT_DAYS: Final = 10  # a charge this near its date belongs to the month of that date
YEARLY_DAYS: Final = 15
CHAIN_MONTHS: Final = 3  # after a rise or an extra pay, until the new amount comes three times
YEARLY_MAX_MONTHS: Final = 2  # with charges in more months of the year it is not a yearly one
POSSIBLE_MIN: Final = Decimal(50)
PERIOD_MONTHS: Final[Mapping[Periodicity, int]] = {"monthly": 1, "quarterly": 3, "yearly": 12}


@dataclass(frozen=True)
class Charge:
    movement_id: int
    on: date
    month: date  # the one it belongs to: a charge paid a few days early or late is of its date
    amount: Money  # without sign, in the currency of the series
    amount_base: Money
    account_id: int
    category_id: int | None


@dataclass(frozen=True)
class PriceChange:
    before: Money
    after: Money
    on: date  # the first charge at the new price


@dataclass(frozen=True)
class RecurringSeries:
    """Something that is charged or received again and again."""

    direction: Direction
    key: SeriesKey
    currency: str
    periodicity: Periodicity
    variable: bool  # monthly with a different amount each time
    possible: bool  # yearly seen only once: a question, not a receipt
    day: int  # of the month, of the monthly and quarterly ones
    anchors: tuple[date, ...]  # quarterly: a month of its step; yearly: a date per yearly charge
    per_period: int  # charges in each month (1 or 2); 1 if it is not monthly
    charges: tuple[Charge, ...]  # by (date, id)
    data_until: date  # how far there is data of the account of the last charge

    @property
    def category_id(self) -> int | None:
        return self.charges[-1].category_id

    @property
    def account_id(self) -> int:
        return self.charges[-1].account_id

    @property
    def last_amount(self) -> Money:
        """The amount of the last real charge, not the median."""
        return self.charges[-1].amount

    @property
    def per_year(self) -> int:
        if self.periodicity == "monthly":
            return 12 * self.per_period
        return 4 if self.periodicity == "quarterly" else len(self.anchors)

    @property
    def price_change(self) -> PriceChange | None:
        """The last amount is not the one before, which had come at least twice."""
        if self.variable or self.per_period > 1 or len(self.charges) < 3:
            return None
        first, before, last = self.charges[-3:]
        if first.amount != before.amount or before.amount == last.amount:
            return None
        return PriceChange(before.amount, last.amount, last.on)

    def alive(self, on: date) -> bool:
        """Less than a period and a half since the last charge up to `on`, or up to where there
        is data: a statement that was not loaded does not end anything."""
        seen = min(on, self.data_until)
        last = self.charges[-1].on
        if self.periodicity == "yearly":
            return seen < add_months(last, 18)
        step = PERIOD_MONTHS[self.periodicity]
        return seen < add_months(last, step + step // 2) + timedelta(days=15)

    def dues(self, start: date, end: date) -> list[date]:
        """Its dates within [start, end], both included; one per charge of the period."""
        out: list[date] = []
        month = month_start(start)
        while month <= end:
            if self.periodicity == "monthly":
                found = [_on_day(month, self.day)] * self.per_period
            elif self.periodicity == "quarterly":
                step = month.month - self.anchors[0].month
                found = [_on_day(month, self.day)] if step % 3 == 0 else []
            else:
                found = [_on_day(month, a.day) for a in self.anchors if a.month == month.month]
            out += [due for due in found if start <= due <= end]
            month = add_months(month, 1)
        return out

    def next_due(self, today: date) -> date | None:
        """The first date that the last charge has not paid, also one that is a few days late."""
        paid = self.charges[-1].on
        start = max(today - timedelta(days=SHIFT_DAYS), paid + timedelta(days=SHIFT_DAYS + 1))
        found = self.dues(start, add_months(start, 13))
        return found[0] if found else None


def _on_day(month: date, day: int) -> date:
    return month.replace(day=min(day, calendar.monthrange(month.year, month.month)[1]))


def day_gap(a: int, b: int) -> int:
    """Days between two days of the month: the 30th and the 1st are neighbours."""
    gap = abs(a - b)
    return min(gap, 31 - gap)


def usual_day(days: Sequence[int]) -> int:
    """The day that is nearest to all the others."""
    return min(sorted(set(days)), key=lambda d: sum(day_gap(d, x) for x in days))


def month_of(on: date, day: int) -> date:
    """The month of the date nearest to `on` for something that is due every `day`, if it is
    within `SHIFT_DAYS`; else its own."""
    own = month_start(on)
    best, gap = own, SHIFT_DAYS + 1
    for month in (own, add_months(own, -1), add_months(own, 1)):
        found = abs((on - _on_day(month, day)).days)
        if found < gap:
            best, gap = month, found
    return best


def _consecutive(counts: Mapping[date, int], amounts: Mapping[date, Decimal]) -> bool:
    """Three months in a row with one or two charges of much the same amount, and since then a
    month like that every month up to the last one."""
    last = max(counts)
    for k in range(CHAIN_MONTHS + 1):
        window = _window(add_months(last, -k), MONTHLY_MIN)
        if all(m in amounts for m in window):
            reference = _median([amounts[m] for m in window])
            if all(_within(amounts[m], reference) for m in window):
                return True
        if add_months(last, -k) not in amounts:
            return False
    return False


def _by_month(
    rows: Iterable[CountedRow], month: Mapping[int, date]
) -> tuple[dict[date, int], dict[date, Decimal]]:
    """(charges, amount) of each month; the amount, only where there are one or two."""
    counts: dict[date, int] = defaultdict(int)
    totals: dict[date, Decimal] = defaultdict(lambda: ZERO)
    for r in rows:
        counts[month[r.movement_id]] += 1
        totals[month[r.movement_id]] += abs(r.amount)
    return counts, {m: totals[m] for m, n in counts.items() if n <= RECUR_MAX_PER_MONTH}


def _yearly_anchors(rows: Sequence[CountedRow]) -> tuple[date, ...]:
    """The dates that come back a year later, each one the older of its last two charges."""
    dates = sorted({r.on for r in rows})  # by day: a day may have thousands of charges
    last = month_start(dates[-1])
    recent = [on for on in dates if month_start(on) > add_months(last, -12)]
    if len({month_start(on) for on in recent}) > YEARLY_MAX_MONTHS:
        return ()
    out: list[date] = []
    for on in recent:
        year_ago = add_months(on, -12)
        older = [x for x in dates if abs((x - year_ago).days) <= YEARLY_DAYS]
        if older:
            out.append(min(older, key=lambda x: (abs((x - year_ago).days), x)))
    return tuple(sorted(set(out)))


def _near_anchor(on: date, anchors: Iterable[date]) -> bool:
    return any(
        abs((on - add_months(a, 12 * k)).days) <= YEARLY_DAYS for a in anchors for k in range(-1, 4)
    )


@in_calc_context
def detect_series(
    rows: Sequence[CountedRow],
    month: date,
    *,
    groups: Mapping[str, str] | None = None,
    data_until: Mapping[int, date] | None = None,
    yearly_categories: AbstractSet[int] = frozenset(),
    months: Mapping[int, date] | None = None,
) -> list[RecurringSeries]:
    """Everything that repeats, also what stopped (`RecurringSeries.alive`), by the rules of SPEC
    16.3.3 over the complete months before `month`. What came in `month` itself never makes or
    breaks a series, it only is its last charge: the plan of a month does not change inside it.

    `groups` is `text_key` -> key of its counterparty group; `months`, the month the user chose
    for a movement. A refund is not a series. The order of `rows` does not matter."""
    first = add_months(month_start(month), -SERIES_MONTHS)
    found: dict[tuple[Direction, SeriesKey, str], list[CountedRow]] = defaultdict(list)
    for r in rows:
        if r.text_key is None or r.value <= 0 or r.on < first:
            continue
        group = (groups or {}).get(r.text_key)
        key: SeriesKey = ("text", r.text_key) if group is None else ("group", group)
        found[(r.side, key, r.currency)].append(r)
    out: list[RecurringSeries] = []
    for (direction, key, currency), mine in found.items():
        mine.sort(key=lambda r: (r.on, r.movement_id))
        before = [r for r in mine if r.on < month_start(month)]
        if not before:
            continue
        day = usual_day([r.on.day for r in before])
        chosen = {
            r.movement_id: (months or {}).get(r.movement_id) or month_of(r.on, day) for r in mine
        }
        counts, amounts = _by_month(before, chosen)
        if not _consecutive(counts, amounts):
            # paid on days so different that one is nearer to the date of another month
            own = {
                r.movement_id: (months or {}).get(r.movement_id) or month_start(r.on) for r in mine
            }
            found_counts, found_amounts = _by_month(before, own)
            if max(found_counts.values()) == 1 and _consecutive(found_counts, found_amounts):
                chosen, counts, amounts = own, found_counts, found_amounts
        last = max(counts)
        single = [
            r
            for r in before
            if counts[chosen[r.movement_id]] == 1
            and chosen[r.movement_id] > add_months(last, -VARIABLE_MONTHS)
        ]
        year = [m for m in counts if m > add_months(last, -12)]
        periodicity: Periodicity
        anchors: tuple[date, ...] = ()
        variable = possible = False
        per_period = 1
        if _consecutive(counts, amounts):
            periodicity = "monthly"
            typical = _median([Decimal(counts[m]) for m in year])
            per_period = 2 if typical == RECUR_MAX_PER_MONTH else 1
        elif (
            len(single) >= VARIABLE_MIN
            and max(day_gap(a.on.day, b.on.day) for a in single for b in single) <= VARIABLE_DAYS
        ):
            periodicity, variable = "monthly", True
        elif (
            len(year) >= QUARTERLY_MIN
            and all(m in amounts for m in year)
            and len({m.month % 3 for m in year}) == 1
        ):
            periodicity, anchors = "quarterly", (last,)
        elif anchors := _yearly_anchors(before):
            periodicity = "yearly"
            near = {on for on in {r.on for r in mine} if _near_anchor(on, anchors)}
            mine = [r for r in mine if r.on in near]
        elif (
            len(mine) == 1  # not even again in the current month
            and direction == "expense"
            and before[0].category_id in yearly_categories
            and before[0].value >= POSSIBLE_MIN
        ):
            periodicity, possible, anchors = "yearly", True, (before[0].on,)
        else:
            continue
        charges = tuple(
            Charge(
                r.movement_id,
                r.on,
                chosen[r.movement_id],
                abs(r.amount),
                abs(r.amount_base),
                r.account_id,
                r.category_id,
            )
            for r in mine
        )
        until = (data_until or {}).get(charges[-1].account_id, date.max)
        out.append(
            RecurringSeries(
                direction,
                key,
                currency,
                periodicity,
                variable,
                possible,
                day,
                anchors,
                per_period,
                charges,
                until,
            )
        )
    out.sort(key=lambda s: (s.direction, s.key, s.currency))
    return out
