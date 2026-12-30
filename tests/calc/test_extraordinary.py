"""SPEC 16.2.6, cases worked out by hand. Invented figures. Each expense is compared with the twelve
complete months before its own."""

from __future__ import annotations

from dataclasses import replace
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
    # A year of 200 a month and, in the last one, another of 900: its own month does not count.
    rows = [*every_month("200"), row(1, date(2025, 3, 20), "900", REPAIRS)]
    assert suggest_extraordinary(rows, CATEGORIES) == {1: D(200)}


def test_it_has_to_exceed_150_and_the_usual_month() -> None:
    base = every_month("100")
    at = [*base, row(1, date(2025, 3, 20), "150")]
    over = [*base, row(1, date(2025, 3, 20), "150.01")]
    assert suggest_extraordinary(at, CATEGORIES) == {}
    assert suggest_extraordinary(over, CATEGORIES) == {1: D(100)}
    # 400 a month is usual: a 300 movement is not out of the ordinary
    assert suggest_extraordinary([*every_month("400"), row(1, TODAY, "300")], CATEGORIES) == {}


def test_less_than_three_months_of_data_suggest_nothing() -> None:
    two = [row(2, date(2025, 2, 1), "10"), row(1, date(2025, 3, 20), "900")]
    assert suggest_extraordinary(two, CATEGORIES) == {}
    # December, January and February: 10, 0 and 10, median 10
    three = [row(3, date(2024, 12, 1), "10"), *two]
    assert suggest_extraordinary(three, CATEGORIES) == {1: D(10)}
    assert suggest_extraordinary([], CATEGORIES) == {}


def test_months_without_spending_count_as_zero() -> None:
    # One 600 charge after five months of history without spending
    rows = [
        row(9, date(2024, 4, 1), "1000", SALARY, side="income"),
        row(1, date(2024, 9, 1), "600"),
    ]
    assert suggest_extraordinary(rows, CATEGORIES) == {1: D(0)}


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
    found = suggest_extraordinary(rows, CATEGORIES)
    assert found[1] == D(200)
    assert 2 not in found


def test_an_old_expense_is_compared_with_the_life_of_that_time() -> None:
    # 650 of rent for 18 months, then 50 a month: the rents were the usual thing back then
    rent = [row(k, m, "650") for k, m in enumerate(months(date(2023, 1, 5), 18))]
    later = every_month("50", date(2024, 7, 5), 17)
    one = row(90, date(2025, 11, 20), "650")
    assert suggest_extraordinary([*rent, *later, one], CATEGORIES) == {90: D(50)}


def test_a_bill_that_repeats_is_not_proposed_when_its_price_goes_up() -> None:
    # A rent of 650 that goes up 15 every January
    rent = [
        row(k, m, str(650 + 15 * (m.year - 2023)))
        for k, m in enumerate(months(date(2023, 1, 5), 36))
    ]
    assert suggest_extraordinary(rent, CATEGORIES) == {}
    # The same category, one repair of twice the rent: that one is
    repair = row(90, date(2025, 3, 20), "1360")
    assert suggest_extraordinary([*rent, repair], CATEGORIES) == {90: D(665)}


def test_a_new_monthly_bill_is_not_proposed_once_it_has_repeated() -> None:
    before = [row(500, date(2023, 1, 1), "1000", SALARY, side="income")]
    new = [row(k, m, "650") for k, m in enumerate(months(date(2024, 4, 5), 4))]
    # three times are not yet enough to know: each has only two others
    assert set(suggest_extraordinary([*before, *new[:3]], CATEGORIES)) == {0, 1, 2}
    assert suggest_extraordinary([*before, *new], CATEGORIES) == {}
    # within a tenth: 585 counts as the same bill, 584 does not
    others = [row(10 + k, m, "585") for k, m in enumerate(months(date(2024, 5, 5), 3))]
    assert 0 not in suggest_extraordinary([*before, new[0], *others], CATEGORIES)
    others = [row(10 + k, m, "584") for k, m in enumerate(months(date(2024, 5, 5), 3))]
    assert 0 in suggest_extraordinary([*before, new[0], *others], CATEGORIES)


def test_what_is_never_proposed() -> None:
    rows = [
        *every_month("10"),
        row(1, date(2025, 3, 2), "900", marked=True),  # already set apart
        row(2, date(2025, 3, 3), "900", None),  # no category, no usual month
        row(3, date(2025, 3, 4), "900", SALARY, side="income"),
        row(4, date(2025, 3, 5), "-900"),  # a refund
    ]
    assert suggest_extraordinary(rows, CATEGORIES) == {}


# ---------------------------------------------------------------- income (1.1.2)


def paid(ident: int, month: date, value: str, who: str | None = None) -> CountedRow:
    return replace(row(ident, month, value, SALARY, side="income"), text_key=who)


def salary(count: int = 12, value: str = "2000") -> list[CountedRow]:
    return [paid(100 + k, m, value, "job") for k, m in enumerate(months(date(2024, 4, 28), count))]


def income(rows: list[CountedRow]) -> dict[int, Decimal]:
    assert suggest_extraordinary(rows, CATEGORIES) == {}  # the budget only asks for expenses
    return suggest_extraordinary(rows, CATEGORIES, side="income")


def test_income_out_of_the_ordinary() -> None:
    """A salary of 2000 and one entry of 5000 of someone who never paid before."""
    assert income([*salary(), paid(1, date(2025, 3, 20), "5000", "heir")]) == {1: D(2000)}
    assert income([*salary(), paid(1, date(2025, 3, 20), "2000", "heir")]) == {}
    assert income([*salary(), paid(1, date(2025, 3, 20), "5000")]) == {1: D(2000)}


def test_an_extra_pay_is_not_out_of_the_ordinary() -> None:
    # of the usual payer, whatever it pays
    assert income([*salary(), paid(1, date(2025, 3, 20), "5000", "job")]) == {}
    # or of another text, with one alike six months or a year before
    for before in (date(2024, 9, 20), date(2024, 4, 2)):
        found = income([*salary(), paid(1, date(2025, 3, 20), "2500"), paid(2, before, "2400")])
        assert found == {}
    # four months before says nothing
    found = income(
        [*salary(), paid(1, date(2025, 3, 20), "2500"), paid(2, date(2024, 11, 20), "2400")]
    )
    assert 1 in found
