"""Planned against real (SPEC 5.8.4): proposals of links between an occurrence of a planned item
and a movement, with mutual uniqueness, a fixed pair budget and the mean deviation. Pure.

Import `app.core.calc.planned_links`.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Final, Literal

from app.core.calc.cashflow import add_months, month_start
from app.core.calc.forecast import LINK_FIXED_TOL, LINK_MAX_DAYS, LINK_VARIABLE_TOL
from app.core.calc.model import CategoryInfo, CountedRow, Direction, PlannedItemInfo
from app.core.calc.numeric import ZERO, in_calc_context
from app.core.types import Money

# The same values as app/imports/matching.py (a test compares them): the core cannot import it.
MATCH_PAIR_BUDGET: Final = 200_000
AMBIGUOUS_SHOWN: Final = 5
FORECAST_ERROR_MONTHS: Final = 12
FORECAST_ERROR_MIN_MONTHS: Final = 3


@dataclass(frozen=True)
class OccurrenceRef:
    item_id: int
    due: date


@dataclass(frozen=True)
class LinkProposal:
    occurrence: OccurrenceRef
    movement_id: int
    days: int


@dataclass(frozen=True)
class AmbiguousOccurrence:
    occurrence: OccurrenceRef
    candidates: Sequence[LinkProposal]  # at most AMBIGUOUS_SHOWN


@dataclass(frozen=True)
class LinkResult:
    proposals: Sequence[LinkProposal]
    ambiguous: Sequence[AmbiguousOccurrence]
    truncated: bool


def link_relation(
    item: PlannedItemInfo,
    due: date,
    row: CountedRow,
    categories: Mapping[int, CategoryInfo],
) -> LinkProposal | None:
    """Conditions 1 to 5 of SPEC 5.8.4; `item` in its own currency (not converted)."""
    if due < item.tracked_from:
        return None
    sign_ok = row.amount > 0 if item.direction == "income" else row.amount < 0
    if not sign_ok or row.currency != item.currency:
        return None
    if item.account_id is not None and row.account_id != item.account_id:
        return None
    days = abs((row.on - due).days)
    if days > LINK_MAX_DAYS:
        return None
    amount = abs(row.amount)
    if item.fixed:
        if abs(amount - item.amount) > LINK_FIXED_TOL * item.amount:
            return None
    elif item.amount_min is not None or item.amount_max is not None:
        if item.amount_min is not None and amount < item.amount_min:
            return None
        if item.amount_max is not None and amount > item.amount_max:
            return None
    elif abs(amount - item.amount) > LINK_VARIABLE_TOL * item.amount:
        return None
    if item.category_id is not None and row.category_id is not None:
        info = categories.get(row.category_id)
        parent = None if info is None else info.parent_id
        if item.category_id not in (row.category_id, parent):
            return None
    if (
        item.counterparty_key is not None
        and not item.any_payer
        and row.cp_key is not None
        and item.counterparty_key not in (row.cp_key, row.text_key)
    ):
        return None
    return LinkProposal(OccurrenceRef(item.id, due), row.movement_id, days)


@in_calc_context
def find_planned_links(
    items: Sequence[PlannedItemInfo],
    occurrences: Sequence[OccurrenceRef],
    rows: Sequence[CountedRow],
    categories: Mapping[int, CategoryInfo],
    *,
    dismissed: AbstractSet[tuple[OccurrenceRef, int]] = frozenset(),
    linked_occurrences: AbstractSet[OccurrenceRef] = frozenset(),
    linked_movements: AbstractSet[int] = frozenset(),
    pair_budget: int = MATCH_PAIR_BUDGET,
) -> LinkResult:
    """Unambiguous proposals and ambiguous occurrences. Sorted dates and a window per
    occurrence; more than `pair_budget` evaluated pairs propose nothing (`truncated`)."""
    by_id = {p.id: p for p in items if p.active}
    buckets: dict[tuple[str, str], list[CountedRow]] = defaultdict(list)
    for r in rows:
        if r.movement_id not in linked_movements and r.amount != 0:
            direction = "income" if r.amount > 0 else "expense"
            buckets[(direction, r.currency)].append(r)
    dates: dict[tuple[str, str], list[date]] = {}
    for key, found in buckets.items():
        found.sort(key=lambda r: (r.on, r.movement_id))
        dates[key] = [r.on for r in found]
    window = timedelta(days=LINK_MAX_DAYS)
    evaluated = 0
    candidates: dict[OccurrenceRef, list[tuple[int, Decimal, int]]] = {}
    for occurrence in sorted(set(occurrences), key=lambda o: (o.due, o.item_id)):
        item = by_id.get(occurrence.item_id)
        if item is None or occurrence in linked_occurrences:
            continue
        key = (item.direction, item.currency)
        on = dates.get(key, [])
        low = bisect_left(on, occurrence.due - window)
        high = bisect_right(on, occurrence.due + window)
        evaluated += high - low
        if evaluated > pair_budget:
            return LinkResult((), (), True)
        for row in buckets.get(key, [])[low:high]:
            if (occurrence, row.movement_id) in dismissed:
                continue
            relation = link_relation(item, occurrence.due, row, categories)
            if relation is not None:
                candidates.setdefault(occurrence, []).append(
                    (relation.days, abs(abs(row.amount) - item.amount), row.movement_id)
                )
    taken = Counter(c[2] for found in candidates.values() for c in found)
    proposals: list[LinkProposal] = []
    ambiguous: list[AmbiguousOccurrence] = []
    for occurrence, ranked in candidates.items():
        ranked.sort()
        if len(ranked) == 1 and taken[ranked[0][2]] == 1:
            proposals.append(LinkProposal(occurrence, ranked[0][2], ranked[0][0]))
        else:
            ambiguous.append(
                AmbiguousOccurrence(
                    occurrence,
                    tuple(
                        LinkProposal(occurrence, mid, days)
                        for days, _, mid in ranked[:AMBIGUOUS_SHOWN]
                    ),
                )
            )
    return LinkResult(tuple(proposals), tuple(ambiguous), False)


@dataclass(frozen=True)
class ActualLine:
    occurrence: OccurrenceRef
    direction: Direction
    planned: Money
    actual: Money
    status: Literal["linked", "pending", "overdue"]


def occurrence_status(
    due: date, today: date, linked: bool
) -> Literal["linked", "pending", "overdue"]:
    if linked:
        return "linked"
    return "pending" if due >= today - timedelta(days=LINK_MAX_DAYS) else "overdue"


@in_calc_context
def forecast_error(lines: Sequence[ActualLine], today: date) -> Decimal | None:
    """WAPE (a fraction) over the 12 complete months before today's; None if the occurrences
    fall in fewer than 3 different months or nothing was planned."""
    end = month_start(today)
    start = add_months(end, -FORECAST_ERROR_MONTHS)
    limit = today - timedelta(days=LINK_MAX_DAYS)
    used = [x for x in lines if start <= x.occurrence.due < end and x.occurrence.due < limit]
    if len({month_start(x.occurrence.due) for x in used}) < FORECAST_ERROR_MIN_MONTHS:
        return None
    total = sum((x.planned for x in used), ZERO)
    if total == 0:
        return None
    return sum((abs(x.actual - x.planned) for x in used), ZERO) / total
