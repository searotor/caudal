"""Forecast of income and expenses (SPEC 5.8.1, 5.8.2, 8.4 ter): pure, no database, no network.

Three month-by-month scenarios from the liquidity (conservative, planned and estimated) and the
average of what was not planned, leaving out the movements that a planned item already covers.
Every amount is a `Decimal` in the base currency, computed with 34 digits and never quantized.

Not re-exported by `app.core.calc` (like `cashflow`): import `app.core.calc.forecast`.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Final, Protocol

from app.core.calc.cashflow import (
    RECURRENCE_MONTHS,
    add_months,
    month_end,
    month_start,
    pending_occurrences,
    planned_occurrences,
)
from app.core.calc.loans import Schedule, step_months
from app.core.calc.model import (
    CategoryInfo,
    CountedRow,
    Direction,
    FxMissing,
    FxSeries,
    OccurrenceSource,
    PlannedItemInfo,
)
from app.core.calc.numeric import ONE, ZERO, in_calc_context
from app.core.types import Money

UNPLANNED_WINDOW: Final = 12  # complete months of the average of what was not planned
UNPLANNED_MIN_MONTHS: Final = 3  # fewer months of data: no estimated scenario
RECUR_TOLERANCE: Final = Decimal("0.10")
RECUR_MAX_PER_MONTH: Final = 2
RECUR_SCAN_MAX: Final = 20_000
LINK_MAX_DAYS: Final = 7
LINK_FIXED_TOL: Final = Decimal("0.01")
LINK_VARIABLE_TOL: Final = Decimal("0.10")
LINK_SCAN_MAX: Final = 20_000
LINK_MAX_SPAN_DAYS: Final = 731
CALENDAR_DAYS: Final = 60

LOAN_PLANNED_DUPLICATE_TOL: Final = Decimal("0.01")  # SPEC 5.8.5, W_LOAN_PLANNED_DUPLICATE


@dataclass(frozen=True)
class Occurrence:
    source: OccurrenceSource
    ref: int  # planned_item.id, loan.id ("loan") or account.id ("deposit")
    due: date
    direction: Direction
    expected: Money
    low: Money
    high: Money  # already in the base currency


class ForecastSource(Protocol):
    def occurrences(self, start: date, end: date) -> Iterable[Occurrence]: ...


class PlannedItemsSource:
    """`ForecastSource` over planned items already converted to the base currency, without the
    dates already settled (`PlannedItemInfo.settled`)."""

    def __init__(self, items: Sequence[PlannedItemInfo]) -> None:
        self._items = tuple(items)

    def occurrences(self, start: date, end: date) -> Iterable[Occurrence]:
        for p in self._items:
            low = p.amount if p.amount_min is None else p.amount_min
            high = p.amount if p.amount_max is None else p.amount_max
            for due in pending_occurrences(p, start, end):
                yield Occurrence("planned", p.id, due, p.direction, p.amount, low, high)


class LoanSource:
    """`ForecastSource` of loan installments (SPEC 5.8.5): an expense occurrence per installment
    with d_k in [start, end] (the whole payment, it leaves the cash) and per prepayment with a
    date in [start, end] not before `today` (X + F). Converted to the base currency with the
    last rate on or before `today`, not quantized; a loan without a rate is left out and
    counted in `fx_missing` (W_PLANNED_FX_MISSING).

    The caller passes only loans not archived with `include_in_forecast = 1`. Installments after
    a future review keep the last known rate (the schedule already does, 5.13.3). `paid` are the
    (loan id, kind, seq) whose linked movement is already in the balance: paid before their date,
    they are not paid again (1.0.1).
    """

    def __init__(
        self,
        schedules: Sequence[Schedule],
        base_currency: str,
        fx: FxSeries,
        today: date,
        paid: AbstractSet[tuple[int, str, int]] = frozenset(),
    ) -> None:
        self._today = today
        self._paid = paid
        self._loans: list[tuple[Schedule, Decimal]] = []
        self.fx_missing = 0
        for schedule in schedules:
            currency = schedule.terms.currency
            if currency == base_currency:
                self._loans.append((schedule, ONE))
                continue
            try:
                _, rate = fx.to_base(currency, today)
            except FxMissing:
                self.fx_missing += 1
                continue
            self._loans.append((schedule, rate))

    def occurrences(self, start: date, end: date) -> Iterable[Occurrence]:
        for schedule, rate in self._loans:
            ref = schedule.terms.id
            for x in schedule.installments:
                if start <= x.due <= end and (ref, "installment", x.seq) not in self._paid:
                    v = x.payment * rate
                    yield Occurrence("loan", ref, x.due, "expense", v, v, v)
            for e in schedule.events:
                if (
                    e.kind == "prepayment"
                    and start <= e.on <= end
                    and e.on >= self._today
                    and (ref, "prepayment", e.after_seq) not in self._paid
                ):
                    v = (e.principal + e.fee) * rate
                    yield Occurrence("loan", ref, e.on, "expense", v, v, v)


class DepositSource:
    """`ForecastSource` of term deposit maturities (SPEC 5.8.5): an income occurrence on
    `maturity_on` for the current value V_a(t) in base. `deposits` are (account id, maturity,
    value in base) of the term deposits not archived with a maturity in [t, add_months(t, H)].
    """

    def __init__(self, deposits: Sequence[tuple[int, date, Money]]) -> None:
        self._deposits = tuple(deposits)

    def occurrences(self, start: date, end: date) -> Iterable[Occurrence]:
        for account_id, maturity, value in self._deposits:
            if start <= maturity <= end:
                yield Occurrence("deposit", account_id, maturity, "income", value, value, value)


def loan_planned_duplicates(
    schedule: Schedule,
    charge_account_id: int | None,
    items: Sequence[PlannedItemInfo],
    today: date,
) -> list[int]:
    """Ids of the active planned expenses that look like the loan installment (SPEC 5.8.5,
    `W_LOAN_PLANNED_DUPLICATE`): monthly recurrence (or that of the loan step), no account or the
    charge account, same currency and |amount − installment| ≤ 1 % of the installment, with the
    next installment on or after `today` (the last one if the loan has ended)."""
    if not schedule.installments:
        return []
    upcoming = next((x for x in schedule.installments if x.due >= today), None)
    payment = (upcoming or schedule.installments[-1]).payment
    step = step_months(schedule.terms.frequency)
    out: list[int] = []
    for p in items:
        if not p.active or p.direction != "expense" or p.currency != schedule.terms.currency:
            continue
        months = RECURRENCE_MONTHS.get(p.recurrence)
        if months not in (1, step):
            continue
        if p.account_id is not None and p.account_id != charge_account_id:
            continue
        if abs(p.amount - payment) <= LOAN_PLANNED_DUPLICATE_TOL * payment:
            out.append(p.id)
    return out


@dataclass(frozen=True)
class UnplannedAverage:
    months: int
    income: Money
    expense: Money  # monthly means, not quantized


def covered_categories(items: Iterable[PlannedItemInfo]) -> frozenset[int]:
    return frozenset(p.category_id for p in items if p.active and p.category_id is not None)


def covering_categories(
    items: Iterable[PlannedItemInfo], today: date, horizon_months: int, window: int
) -> frozenset[int]:
    """Categories whose whole history a planned item replaces (SPEC 5.8.2): those of the active
    items that recur (and did not end before the `window`) or have an occurrence between the
    start of the window and the horizon. A past one-off or an ended item only covers the
    movements linked to it."""
    start = add_months(month_start(today), -window)
    end = add_months(today, horizon_months)
    return covered_categories(
        p
        for p in items
        if (p.recurrence != "none" and (p.until is None or p.until >= start))
        or planned_occurrences(p, start, end)
    )


def is_covered_category(
    category_id: int | None,
    covered: AbstractSet[int],
    categories: Mapping[int, CategoryInfo],
) -> bool:
    """`category_id` is one of `covered` or a child of one."""
    if category_id is None:
        return False
    if category_id in covered:
        return True
    info = categories.get(category_id)
    return info is not None and info.parent_id in covered


def covered_movements(
    rows: Sequence[CountedRow],
    items: Sequence[PlannedItemInfo],
    linked: Mapping[int, int],  # movement_id -> item_id (applied links)
    categories: Mapping[int, CategoryInfo],
    today: date,
    *,
    horizon_months: int,
    window: int = UNPLANNED_WINDOW,
    loan_linked: AbstractSet[int] = frozenset(),
) -> frozenset[int]:
    """Movements that a planned item already counts (SPEC 5.8.2, «no contar dos veces»), and
    those with an applied `loan_payment_link` (`loan_linked`, SPEC 5.8.5): the loan source
    forecasts their installments."""
    active = {p.id for p in items if p.active}
    by_category = covering_categories(items, today, horizon_months, window)
    return frozenset(
        r.movement_id
        for r in rows
        if r.movement_id in loan_linked
        or linked.get(r.movement_id) in active
        or is_covered_category(r.category_id, by_category, categories)
    )


def _month_index(d: date) -> int:
    return d.year * 12 + d.month - 1


@in_calc_context
def unplanned_average(
    rows: Sequence[CountedRow],
    covered: AbstractSet[int],
    today: date,
    first_month: date | None,
    *,
    window: int = UNPLANNED_WINDOW,
) -> UnplannedAverage | None:
    """Monthly means of the movements not covered, over the `n` complete months that end before
    `today`'s month, n = min(window, months since `first_month`). None when n < 3."""
    if first_month is None:
        return None
    n = min(window, _month_index(today) - _month_index(first_month))
    if n < UNPLANNED_MIN_MONTHS:
        return None
    end = month_start(today)
    start = add_months(end, -n)
    income = expense = ZERO
    for r in rows:
        if r.movement_id in covered or not start <= r.on < end:
            continue
        if r.side == "income":
            income += r.value
        else:
            expense += r.value
    return UnplannedAverage(n, income / Decimal(n), expense / Decimal(n))


@dataclass(frozen=True)
class ScenarioPoint:
    month: date
    income: Money
    expense: Money
    income_low: Money
    income_high: Money
    expense_low: Money
    expense_high: Money
    conservative: Money
    planned: Money
    estimated: Money | None
    estimated_low: Money | None
    estimated_high: Money | None
    deposits: Money = ZERO  # maturities of the month (SPEC 5.8.5); also inside `income`


@in_calc_context
def project_scenarios(
    liquidity: Money,
    sources: Sequence[ForecastSource],
    avg: UnplannedAverage | None,
    today: date,
    horizon_months: int,
    *,
    liquidity_cash: Money | None = None,
) -> list[ScenarioPoint]:
    """The three scenarios at the end of each month k = 0 … horizon − 1 (SPEC 5.8.2, 5.8.5).

    With `liquidity_cash` (L_caja, the liquidity without the term deposits of `DepositSource`)
    the scenarios start from it and each maturity ("deposit" occurrence) enters all three, the
    conservative one too: C_k = L_caja − Σ_{j≤k} E_j + Σ_{j≤k} Dep_j. Without it they start from
    `liquidity` (the behaviour before 0.1.0.dev6).
    """
    out: list[ScenarioPoint] = []
    start_value = liquidity if liquidity_cash is None else liquidity_cash
    conservative = planned = low = high = start_value
    unplanned = ZERO
    for k in range(horizon_months):
        first = add_months(month_start(today), k)
        last = month_end(first)
        start = max(first, today)
        income = expense = income_low = income_high = expense_low = expense_high = ZERO
        deposits = ZERO
        for source in sources:
            for o in source.occurrences(start, last):
                if o.source == "deposit":
                    deposits += o.expected
                if o.direction == "income":
                    income += o.expected
                    income_low += o.low
                    income_high += o.high
                else:
                    expense += o.expected
                    expense_low += o.low
                    expense_high += o.high
        conservative += deposits - expense
        planned += income - expense
        low += income_low - expense_high
        high += income_high - expense_low
        estimated = estimated_low = estimated_high = None
        if avg is not None:
            left = Decimal((last - start).days + 1) / Decimal(last.day)
            unplanned += left * (avg.income - avg.expense)
            estimated = planned + unplanned
            estimated_low = low + unplanned
            estimated_high = high + unplanned
        out.append(
            ScenarioPoint(
                first,
                income,
                expense,
                income_low,
                income_high,
                expense_low,
                expense_high,
                conservative,
                planned,
                estimated,
                estimated_low,
                estimated_high,
                deposits,
            )
        )
    return out


@in_calc_context
def estimated_monthly_savings(
    sources: Sequence[ForecastSource], avg: UnplannedAverage | None, today: date
) -> Money | None:
    """s_est: mean planned income minus expense of the next 12 complete months, plus the mean of
    what is not planned (SPEC 5.8.2). None without `avg`. Deposit maturities are own money, not
    income (5.8.5), so they are left out; loan installments count as expenses."""
    if avg is None:
        return None
    start = add_months(month_start(today), 1)
    end = month_end(add_months(start, 11))
    net = ZERO
    for source in sources:
        for o in source.occurrences(start, end):
            if o.source == "deposit":
                continue
            net += o.expected if o.direction == "income" else -o.expected
    return net / Decimal(12) + (avg.income - avg.expense)
