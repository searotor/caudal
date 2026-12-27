"""Observations on spending (SPEC 16.3.7): six fixed rules. Pure, no database, no clock.

Every observation has one figure in the base currency (`figure`): the list is ordered by it, and a
dismissed one comes back only when it is more than 10 % worse. It is, by kind: what a growth or a
price rise costs more a year, the excess of an overrun, the amount of a double charge, what the
small purchases add up to and what the bank has charged in the year.

Import `app.core.calc.observations`.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from itertools import pairwise
from typing import Final, Literal

from app.core.calc.cashflow import add_months, month_start
from app.core.calc.numeric import ZERO, in_calc_context
from app.core.types import Money

Kind = Literal["growth", "overrun", "price_rise", "double_charge", "small_purchases", "bank_fees"]

MAX_SHOWN: Final = 5
WORSE: Final = Decimal("1.1")
GROWTH_RECENT: Final = 3
GROWTH_BEFORE: Final = 9
GROWTH_PCT: Final = Decimal("1.15")
GROWTH_MIN: Final = Decimal(20)  # a month, in the base currency
OVERRUN_MONTHS: Final = 12  # read at most
OVERRUN_MIN_MONTHS: Final = 10
OVERRUN_SHARE: Final = Decimal("0.8")
DOUBLE_DAYS: Final = 3
SINGLE_MONTHS: Final = 12  # where the habit of a payee is looked at
SINGLE_MIN_MONTHS: Final = 2
SINGLE_SHARE: Final = Decimal("0.8")  # of those months with one charge only
SMALL_UNDER: Final = Decimal(10)
SMALL_SHARE: Final = Decimal("0.05")


@dataclass(frozen=True)
class Spend:
    """A counted movement of the expenses."""

    movement_id: int
    on: date
    month: date  # the one it counts in: that of the budget
    category_id: int | None  # of the first level
    value: Money  # base currency; a refund is negative
    amount: Money  # without sign, in `currency`
    currency: str
    payee: str | None  # key of its counterparty group or of its text
    extraordinary: bool = False
    fee: bool = False  # of the bank


@dataclass(frozen=True)
class Rise:
    """A charge of a fixed amount that costs more than before."""

    subject: str
    before: Money  # in `currency`
    after: Money
    since: date
    per_year: int
    currency: str
    rate: Decimal  # base currency per unit of `currency`
    payee: str | None = None


@dataclass(frozen=True)
class Closing:
    """How a category of the month is going to end."""

    category_id: int
    closing: Money
    budget: Money


@dataclass(frozen=True)
class Observation:
    kind: Kind
    subject: str  # digits or a key: what a dismissal remembers
    month: date
    figure: Money  # base currency
    category_id: int | None = None
    payee: str | None = None
    # the amounts of the sentence; those of a price rise or a double charge, in `currency`
    before: Money | None = None
    after: Money | None = None
    total: Money | None = None
    count: int = 0
    days: int = 0
    since: date | None = None
    currency: str | None = None  # None: the base currency


@dataclass(frozen=True)
class ObservationInput:
    month: date
    spends: Sequence[Spend]
    first_month: date | None = None  # of the oldest counted movement
    closings: Sequence[Closing] = ()  # only of the current month
    rises: Sequence[Rise] = ()


def _totals(spends: Iterable[Spend]) -> dict[tuple[int, date], Decimal]:
    """(category, month) -> what was spent, without the extraordinary."""
    out: dict[tuple[int, date], Decimal] = defaultdict(lambda: ZERO)
    for x in spends:
        if x.category_id is not None and not x.extraordinary:
            out[(x.category_id, x.month)] += x.value
    return out


def _growth(
    data: ObservationInput, totals: Mapping[tuple[int, date], Decimal]
) -> list[Observation]:
    months = [add_months(data.month, -k) for k in range(1, GROWTH_RECENT + GROWTH_BEFORE + 1)]
    if data.first_month is None or data.first_month > months[-1]:
        return []
    out: list[Observation] = []
    for category in sorted({c for c, _ in totals}):
        recent = sum((totals.get((category, m), ZERO) for m in months[:GROWTH_RECENT]), ZERO)
        older = sum((totals.get((category, m), ZERO) for m in months[GROWTH_RECENT:]), ZERO)
        after = recent / GROWTH_RECENT
        before = older / GROWTH_BEFORE
        if after - before <= GROWTH_MIN or after <= before * GROWTH_PCT:
            continue
        out.append(
            Observation(
                "growth",
                str(category),
                data.month,
                (after - before) * 12,
                category_id=category,
                before=before,
                after=after,
            )
        )
    return out


def _overrun(
    data: ObservationInput, totals: Mapping[tuple[int, date], Decimal]
) -> list[Observation]:
    """The excess expected is over that of 8 in 10 of the months before, each measured against
    the budget of this month."""
    if data.first_month is None:
        return []
    months = [add_months(data.month, -k) for k in range(1, OVERRUN_MONTHS + 1)]
    months = [m for m in months if m >= data.first_month]
    if len(months) < OVERRUN_MIN_MONTHS:
        return []
    out: list[Observation] = []
    for x in data.closings:
        excess = x.closing - x.budget
        if x.budget <= 0 or excess <= 0:
            continue
        lower = sum(totals.get((x.category_id, m), ZERO) - x.budget < excess for m in months)
        if lower < OVERRUN_SHARE * len(months):
            continue
        out.append(
            Observation(
                "overrun",
                # the category and the month: it is another question the next month
                f"{x.category_id}{data.month:%Y%m}",
                data.month,
                excess,
                category_id=x.category_id,
                total=x.closing,
            )
        )
    return out


def _price_rises(data: ObservationInput) -> list[Observation]:
    return [
        Observation(
            "price_rise",
            x.subject,
            data.month,
            (x.after - x.before) * x.per_year * x.rate,
            payee=x.payee,
            before=x.before,
            after=x.after,
            total=(x.after - x.before) * x.per_year,
            since=x.since,
            currency=x.currency,
        )
        for x in data.rises
        if x.after > x.before
    ]


def _usually_single(charges: Mapping[date, int], before: date) -> bool:
    """In the months before, this payee charged once a month, or nearly always. `charges` is how
    many there are in each month."""
    first = add_months(before, -SINGLE_MONTHS)
    counts = {month: n for month, n in charges.items() if first <= month < before}
    if len(counts) < SINGLE_MIN_MONTHS:
        return False
    return sum(n == 1 for n in counts.values()) >= SINGLE_SHARE * len(counts)


def _double_charges(data: ObservationInput) -> list[Observation]:
    payees: dict[tuple[str, str], list[Spend]] = defaultdict(list)
    for x in data.spends:
        if x.payee is not None and x.value > 0:
            payees[(x.payee, x.currency)].append(x)
    out: list[Observation] = []
    for (payee, currency), found in sorted(payees.items()):
        found.sort(key=lambda x: (x.amount, x.on, x.movement_id))
        charges = Counter(month_start(x.on) for x in found)
        pairs: dict[Decimal, tuple[Spend, Spend]] = {}  # the last of each amount
        for first, second in pairwise(found):
            if (
                first.amount == second.amount
                and (second.on - first.on).days <= DOUBLE_DAYS
                and second.month == data.month
                and _usually_single(charges, month_start(first.on))
            ):
                pairs[second.amount] = (first, second)
        for first, second in pairs.values():
            out.append(
                Observation(
                    "double_charge",
                    str(second.movement_id),
                    data.month,
                    second.value,
                    payee=payee,
                    after=second.amount,
                    days=(second.on - first.on).days,
                    since=first.on,
                    currency=currency,
                )
            )
    return out


def _small_purchases(data: ObservationInput) -> list[Observation]:
    month = [x for x in data.spends if x.month == data.month]
    spent = sum((x.value for x in month), ZERO)
    # a fee of the bank is not a purchase, and has its own observation
    small = [x.value for x in month if ZERO < x.value < SMALL_UNDER and not x.fee]
    added = sum(small, ZERO)
    if spent <= 0 or added <= spent * SMALL_SHARE:
        return []
    return [
        Observation("small_purchases", f"{data.month:%Y%m}", data.month, added, count=len(small))
    ]


def _bank_fees(data: ObservationInput) -> list[Observation]:
    fees = [x for x in data.spends if x.fee]
    if not any(x.month == data.month and x.value > 0 for x in fees):
        return []
    year = sum(
        (x.value for x in fees if x.month.year == data.month.year and x.month <= data.month), ZERO
    )
    if year <= 0:
        return []
    # the year: dismissed, it comes back when its total is clearly higher
    return [Observation("bank_fees", str(data.month.year), data.month, year)]


@in_calc_context
def observe(data: ObservationInput) -> list[Observation]:
    """Every observation of `data.month`, the one with the largest figure first."""
    totals = _totals(data.spends)
    found = [
        *_growth(data, totals),
        *_overrun(data, totals),
        *_price_rises(data),
        *_double_charges(data),
        *_small_purchases(data),
        *_bank_fees(data),
    ]
    return sorted(found, key=lambda x: (-x.figure, x.kind, x.subject))


@in_calc_context
def shown(
    found: Sequence[Observation],
    dismissed: Mapping[tuple[str, str], Money],
    limit: int = MAX_SHOWN,
) -> list[Observation]:
    """The first `limit` that are not dismissed, or are clearly worse than when they were."""
    return [
        x
        for x in found
        if (x.kind, x.subject) not in dismissed or x.figure > dismissed[(x.kind, x.subject)] * WORSE
    ][:limit]
