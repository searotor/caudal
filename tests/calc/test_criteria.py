"""SPEC 13 row 8a, criteria 5 and 9: properties of s_est and of the reports (generated books)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal as D

from hypothesis import given, settings
from hypothesis import strategies as st

from app.core.calc import Calculator
from app.core.calc.cashflow import CashflowCalculator, add_months, month_end
from app.core.calc.forecast import (
    PlannedItemsSource,
    estimated_monthly_savings,
    unplanned_average,
)
from app.core.calc.model import CashflowRow, CountedRow, Direction
from app.core.calc.reports import ReportCalculator, value_by_group
from app.core.types import MovementType, Scope, ScopeKind
from tests.calc.helpers import LedgerBuilder
from tests.calc.test_forecast import item
from tests.calc.test_reports import CATS, GROCERIES, RENT, SALARY, C, T, filt

CATEGORY = st.sampled_from([None, SALARY, RENT, GROCERIES])
CENTS = st.integers(-500_000, 500_000).filter(bool).map(lambda n: D(n) / 100)
BOOK = st.lists(
    st.tuples(st.integers(0, 14), st.integers(1, 28), st.sampled_from([C, T]), CENTS, CATEGORY),
    min_size=1,
    max_size=30,
)
Book = list[tuple[int, int, int, D, int | None]]
START = date(2024, 1, 1)


def rows_of(data: Book) -> tuple[list[CountedRow], list[CashflowRow]]:
    counted, cashflow = [], []
    for n, (month, day, account, amount, category) in enumerate(data, 1):
        side: Direction
        if category is None:
            side = "income" if amount > 0 else "expense"
        else:
            side = "income" if CATS[category].kind == "income" else "expense"
        on = add_months(START, month).replace(day=day)
        value = amount if side == "income" else -amount
        counted.append(
            CountedRow(n, on, account, "EUR", amount, amount, category, side, value, None, None)
        )
        kind = MovementType.CONTRIBUTION if amount > 0 else MovementType.WITHDRAWAL
        cashflow.append(CashflowRow(on, account, kind, amount, category))
    return counted, cashflow


@settings(max_examples=1000, deadline=None)
@given(data=BOOK, window=st.sampled_from([3, 12]))
def test_without_active_items_s_est_is_the_average_saving_of_the_window(
    data: Book, window: int
) -> None:
    """Criterion 5: the figure of 0.1.0.dev2, so the projection of 5.10 does not change."""
    counted, cashflow = rows_of(data)
    today = date(2025, 4, 10)
    first = min(r.on for r in counted)
    average = unplanned_average(counted, frozenset(), today, first, window=window)
    inactive = item(1, "expense", "50", "2025-01-01", active=False)
    old = CashflowCalculator(cashflow, CATS, [], base_currency="EUR").rolling(
        date(2025, 3, 1),
        window,  # type: ignore[arg-type]
    )
    if average is None or average.months < window:
        assert old.avg_savings is None
        return
    estimate = estimated_monthly_savings([PlannedItemsSource([inactive])], average, today)
    assert estimate is not None
    assert old.avg_savings is not None
    assert round(estimate, 20) == round(old.avg_savings, 20)


@settings(max_examples=1000, deadline=None)
@given(data=BOOK, share=st.integers(0, 100), month=st.integers(0, 14))
def test_month_totals_are_those_of_cashflow_and_holders_add_up(
    data: Book, share: int, month: int
) -> None:
    counted, cashflow = rows_of(data)
    first = add_months(START, month)
    window = (first.isoformat(), month_end(first).isoformat())
    calc = ReportCalculator(counted, CATS, START)
    stats = CashflowCalculator(cashflow, CATS, [], base_currency="EUR").month(first)
    home = calc.breakdown(filt(*window))
    assert (home.income.total, home.expense.total) == (stats.income, stats.expense)
    part = D(share) / 100
    one = calc.breakdown(filt(*window, weights={C: part, T: 1 - part}))
    two = calc.breakdown(filt(*window, weights={C: 1 - part, T: part}))
    assert one.income.total + two.income.total == stats.income
    assert one.expense.total + two.expense.total == stats.expense
    flow = calc.flow(filt(*window))
    assert sum((n.value for n in flow.left), D(0)) == sum((n.value for n in flow.right), D(0))
    [fixed] = calc.fixed_variable(filt(*window), first, 1, linked_recurring=frozenset())
    assert fixed.fixed + fixed.variable == stats.expense
    # Moving a movement between two expense categories leaves the total expense as it was.
    moved = [replace(r, category_id=GROCERIES) if r.category_id == RENT else r for r in counted]
    assert ReportCalculator(moved, CATS, START).breakdown(filt(*window)).expense.total == (
        stats.expense
    )


@settings(max_examples=1000, deadline=None)
@given(
    cash=st.lists(st.tuples(st.integers(1, 28), st.sampled_from([1, 2]), CENTS), max_size=8),
    buys=st.lists(
        st.tuples(st.integers(1, 28), st.sampled_from([10, 11]), st.integers(1, 500)), max_size=6
    ),
    price=st.integers(1, 10_000),
    day=st.integers(1, 90),
)
def test_net_worth_groups_add_up_to_the_household(
    cash: list[tuple[int, int, D]],
    buys: list[tuple[int, int, int]],
    price: int,
    day: int,
) -> None:
    book = LedgerBuilder()
    book.account(1)
    book.account(2, type="credit_card")
    book.account(3, type="fund_account", cash=False)
    book.instrument(10)
    book.instrument(11, asset_class="fixed_income")
    for n, account, amount in cash:
        kind = MovementType.CONTRIBUTION if amount > 0 else MovementType.WITHDRAWAL
        book.move(account, kind, date(2025, 1, n), amount)
    for n, instrument, units in buys:
        book.move(
            3, MovementType.BUY, date(2025, 1, n), -units, instrument=instrument, units=str(units)
        )
    for instrument in (10, 11):
        book.price(instrument, "2025-01-01", str(D(price) / 100))
    calc = Calculator(book.build())
    on = date.fromordinal(date(2024, 12, 31).toordinal() + day)
    household = calc.value(Scope(ScopeKind.HOUSEHOLD), on)
    for group in ("kind", "asset_class"):
        total = sum(value_by_group(calc, on, group).values(), D(0))  # type: ignore[arg-type]
        assert round(total, 20) == round(household, 20)
