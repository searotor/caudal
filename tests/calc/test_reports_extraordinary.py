"""SPEC 16.2.6 and 16.2.7 in the report and cash-flow calculators, with invented movements
worked out by hand."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal

from app.core.calc.cashflow import CashflowCalculator
from app.core.calc.model import CashflowRow, CategoryInfo, CountedRow, Direction
from app.core.calc.reports import (
    RatePoint,
    ReportCalculator,
    ReportFilter,
    heaviest_month,
)
from app.core.types import MovementType

D = Decimal
MONTH = date(2025, 3, 1)
CATEGORIES = {1: CategoryInfo(1, None, "expense"), 2: CategoryInfo(2, None, "income")}
FILTER = ReportFilter(MONTH, date(2025, 3, 31), {1: D(1), 2: D("0.5")}, None, True)


def row(
    ident: int,
    value: str,
    *,
    category: int | None = 1,
    side: Direction = "expense",
    account: int = 1,
    marked: bool = False,
    cp: str | None = None,
    desc: str | None = None,
    text: str | None = None,
) -> CountedRow:
    amount = -D(value) if side == "expense" else D(value)
    return CountedRow(
        ident, date(2025, 3, ident % 28 + 1), account, "EUR", amount, amount, category, side,
        D(value), cp, desc, text_key=text, extraordinary=marked,
    )  # fmt: skip


def test_what_is_set_aside_plus_what_is_shown_is_the_total() -> None:
    rows = [
        row(1, "200"),
        row(2, "900", marked=True),
        row(3, "100", account=2, marked=True),  # half of it is the holder's
        row(4, "2000", category=2, side="income"),
        row(5, "500", category=None, side="income", marked=True),
    ]
    calc = ReportCalculator(rows, CATEGORIES, MONTH)
    whole = calc.breakdown(FILTER)
    without = replace(FILTER, without_extraordinary=True)
    shown = calc.breakdown(without)
    aside = calc.set_aside(without, FILTER.start, FILTER.end)
    assert shown.expense.total == D(200)
    assert aside["expense"].value == D(950)
    assert aside["expense"].movement_ids == {2, 3}
    assert aside["income"].value == D(500)
    assert aside["income"].category_ids == {None}
    assert shown.expense.total + aside["expense"].value == whole.expense.total
    assert shown.income.total + aside["income"].value == whole.income.total
    series = calc.category_series(without, 1)
    assert series.points[-1].value == D(200)
    points = calc.savings_rate(without, MONTH, 1)
    assert (points[0].income, points[0].expense) == (D(2000), D(200))
    fixed = calc.fixed_variable(without, MONTH, 1, linked_recurring=frozenset({1, 2}))
    assert (fixed[0].fixed, fixed[0].variable) == (D(200), D(0))


def test_cashflow_statistics_without_the_extraordinary() -> None:
    def flow(ident: int, amount: str, category: int) -> CashflowRow:
        return CashflowRow(
            date(2025, 3, 2), 1, MovementType.WITHDRAWAL, D(amount), category, movement_id=ident
        )

    rows = [flow(1, "-200", 1), flow(2, "-900", 1), flow(3, "1000", 2)]
    calc = CashflowCalculator(rows, CATEGORIES, [], without=frozenset({2}))
    stats = calc.month(MONTH)
    assert (stats.income, stats.expense, stats.savings) == (D(1000), D(200), D(800))
    assert calc.set_aside(MONTH) == [("expense", D(900), 2, 1)]
    assert calc.first_month() == MONTH


KA, KB, KC, KD = "a" * 64, "b" * 64, "c" * 64, "d" * 64
TEXT = "e" * 64
OTHER = "f" * 64


def test_counterparties_join_texts_and_groups_but_exact_stays() -> None:
    rows = [
        row(1, "10", cp=KA, text=TEXT),  # «SHOP 111»
        row(2, "20", cp=KB, text=TEXT),  # «SHOP 222»
        row(3, "5", cp=KC, text=OTHER),
        row(4, "7", desc=KD),  # only numbers: empty without them, never joined
    ]
    calc = ReportCalculator(rows, CATEGORIES, MONTH)
    exact = calc.counterparties(FILTER, "expense")
    assert [r.key for r in exact.rows] == [KB, KA, KD, KC]
    assert all(r.text_key is None and r.group_id is None for r in exact.rows)
    auto = calc.counterparties(FILTER, "expense", groups={})
    assert [(r.key, r.value, r.text_key) for r in auto.rows] == [
        (f"text:{TEXT}", D(30), TEXT),
        (KD, D(7), None),
        (KC, D(5), None),  # one exact text: the same row as before
    ]
    assert auto.total == exact.total
    grouped = calc.counterparties(FILTER, "expense", groups={TEXT: 4, OTHER: 4})
    assert [(r.value, r.group_id) for r in grouped.rows] == [(D(35), 4), (D(7), None)]


def test_the_month_that_weighs_most() -> None:
    def point(month: int, income: str, expense: str) -> RatePoint:
        saved = D(income) - D(expense)
        rate = saved / D(income) if D(income) else None
        return RatePoint(date(2025, month, 1), D(income), D(expense), saved, rate, None)

    # Three months earn 1000 and spend 500; April earns 100 and spends 400 (-300 %).
    points = [point(m, "1000", "500") for m in (1, 2, 3)] + [point(4, "100", "400")]
    found = heaviest_month(points)
    assert found is not None
    assert found.month == date(2025, 4, 1)
    assert heaviest_month([point(1, "0", "0")]) is None
    assert heaviest_month([]) is None
