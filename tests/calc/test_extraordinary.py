"""SPEC 16.2.6, cases worked out by hand. Invented figures; today is 2025-04-10, so the window is
the twelve complete months 2024-04 to 2025-03."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.core.calc.cashflow import add_months
from app.core.calc.extraordinary import suggest_extraordinary
from app.core.calc.model import CategoryInfo, CountedRow, Direction

TODAY = date(2025, 4, 10)
D = Decimal
HOME, REPAIRS, SALARY = 1, 2, 3
CATEGORIES = {
    HOME: CategoryInfo(HOME, None, "expense"),
    REPAIRS: CategoryInfo(REPAIRS, HOME, "expense"),
    SALARY: CategoryInfo(SALARY, None, "income"),
}


def row(
    ident: int,
    month: date,
    value: str,
    category: int | None = HOME,
    *,
    side: Direction = "expense",
    marked: bool = False,
) -> CountedRow:
    amount = -D(value) if side == "expense" else D(value)
    return CountedRow(
        ident, month, 1, "EUR", amount, amount, category, side, D(value), None, None,
        extraordinary=marked,
    )  # fmt: skip


def months(first: date, count: int) -> list[date]:
    return [add_months(first, k) for k in range(count)]


def every_month(value: str, first: date = date(2024, 4, 5), count: int = 12) -> list[CountedRow]:
    return [row(100 + k, m, value) for k, m in enumerate(months(first, count))]


def test_the_median_of_the_month_leaves_the_movement_out() -> None:
    # Eleven months of 200 and, in March, 200 in other expenses and one of 900. Without the 900
    # every month is 200, so the usual month is 200.
    rows = [*every_month("200"), row(1, date(2025, 3, 20), "900", REPAIRS)]
    assert suggest_extraordinary(rows, CATEGORIES, TODAY) == {1: D(200)}


def test_it_has_to_exceed_150_and_the_usual_month() -> None:
    base = every_month("100")
    at = [*base, row(1, date(2025, 3, 20), "150")]
    over = [*base, row(1, date(2025, 3, 20), "150.01")]
    assert suggest_extraordinary(at, CATEGORIES, TODAY) == {}
    assert suggest_extraordinary(over, CATEGORIES, TODAY) == {1: D(100)}
    # 400 a month is usual: a 300 movement is not out of the ordinary
    assert (
        suggest_extraordinary([*every_month("400"), row(1, TODAY, "300")], CATEGORIES, TODAY) == {}
    )


def test_less_than_three_months_of_data_suggest_nothing() -> None:
    two = [row(2, date(2025, 2, 1), "10"), row(1, date(2025, 3, 20), "900")]
    assert suggest_extraordinary(two, CATEGORIES, TODAY) == {}
    # January, February and March: totals without it are 10, 10 and 0, median 10
    three = [row(3, date(2025, 1, 1), "10"), *two]
    assert suggest_extraordinary(three, CATEGORIES, TODAY) == {1: D(10)}
    assert suggest_extraordinary([], CATEGORIES, TODAY) == {}


def test_months_without_spending_count_as_zero() -> None:
    # One 600 charge in a year of history: the other eleven months are 0
    rows = [
        row(9, date(2024, 4, 1), "1000", SALARY, side="income"),
        row(1, date(2024, 9, 1), "600"),
    ]
    assert suggest_extraordinary(rows, CATEGORIES, TODAY) == {1: D(0)}


def test_the_window_is_twelve_months_and_an_even_median_is_the_mean() -> None:
    # Six months of 100 and six of 300 in the window: median (100 + 300) / 2 = 200. The 5000 of
    # the month before the window does not count.
    rows = [
        *every_month("100", date(2024, 4, 1), 6),
        *[row(200 + k, m, "300") for k, m in enumerate(months(date(2024, 10, 1), 6))],
        row(8, date(2024, 3, 31), "5000"),
        row(1, date(2025, 4, 2), "201"),  # this month is not in the window: nothing is taken out
        row(2, date(2025, 4, 3), "200"),
    ]
    found = suggest_extraordinary(rows, CATEGORIES, TODAY)
    assert found[1] == D(200)
    assert 2 not in found


def test_what_is_never_proposed() -> None:
    rows = [
        *every_month("10"),
        row(1, date(2025, 3, 2), "900", marked=True),  # already set apart
        row(2, date(2025, 3, 3), "900", None),  # no category, no usual month
        row(3, date(2025, 3, 4), "900", SALARY, side="income"),
        row(4, date(2025, 3, 5), "-900"),  # a refund
    ]
    assert suggest_extraordinary(rows, CATEGORIES, TODAY) == {}
