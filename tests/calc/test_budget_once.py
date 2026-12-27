"""Nothing is lost and nothing counts twice between the planned items, the loans, what was
answered and what has already been charged (SPEC 16.3.2). Every amount is invented."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal as D
from typing import Any

import pytest

from app.core.calc.budget import (
    LoanCharge,
    PaceInput,
    SpecialAnswer,
    estimate,
    month_pace,
)
from app.core.calc.cashflow import add_months
from app.core.calc.model import CountedRow
from tests.calc.test_budget import (
    FEES,
    FOOD,
    HOUSING,
    INSURANCE,
    INTEREST,
    LEISURE,
    RENT,
    SALARY,
    book,
    every_month,
    household,
    item,
    line_of,
    loans,
    pace,
    pace_line,
    parts,
    row,
)

JULY = "2025-07-01"


def year(*more: CountedRow) -> list[CountedRow]:
    """June to May: 2000 of salary on the 28th, 800 of rent on the 1st and 300 of food."""
    return [
        *every_month("2024-06-01", 12, 28, "2000", SALARY, "employer"),
        *every_month("2024-06-01", 12, 1, "-800", RENT, "rent"),
        *every_month("2024-06-01", 12, 10, "-300", FOOD),
        *more,
    ]


# ---------------------------------------------------------------- planned items and categories


def test_a_yearly_item_leaves_the_monthly_payments_of_its_category() -> None:
    """An extra pay of 2000 planned in Salary and a tax of 300 planned in Housing, neither with a
    payer: the salary and the rent go on, and each comes on top in its month."""
    items = [
        item(1, "2000", "2025-12-15", "yearly", direction="income", category_id=SALARY),
        item(2, "300", "2025-10-15", "yearly", category_id=HOUSING),
    ]
    found = estimate(book("2025-06-02", year(), items=items))
    assert {m.month: found.total(m, "income") for m in found.months} == {
        **dict.fromkeys(range(1, 13), D(2000)),
        12: D(4000),
    }
    assert {m.month: found.total(m, "expense") for m in found.months} == {
        **dict.fromkeys(range(1, 13), D(1100)),
        10: D(1400),
    }


def test_a_monthly_item_that_no_charge_explains_was_in_the_usual_spending() -> None:
    """200 a month of leisure in small payments and a gym of 60 planned in Leisure: 60 + 140, not
    60 alone and not 260. One dearer than all there is leaves nothing usual, never less."""
    rows = [
        r
        for day, amount in ((5, "-90"), (15, "-45"), (25, "-65"))
        for r in every_month("2024-06-01", 12, day, amount, LEISURE)
    ]
    for amount, usual in (("60", 140), ("250", 0)):
        planned = item(1, amount, "2025-06-10", category_id=LEISURE)
        found = estimate(book("2025-06-02", rows, items=[planned]))
        assert parts(found, JULY, LEISURE) == [D(amount), usual, 0]
    # one that begins in three months takes nothing yet
    later = item(1, "60", "2025-09-10", category_id=LEISURE)
    found = estimate(book("2025-06-02", rows, items=[later]))
    assert parts(found, JULY, LEISURE) == [0, 200, 0]


def test_two_items_of_a_category_do_not_take_the_same_spending() -> None:
    rows = every_month("2024-06-01", 12, 20, "-100", LEISURE)
    items = [item(k, "70", "2025-06-10", category_id=LEISURE) for k in (1, 2)]
    found = estimate(book("2025-06-02", rows, items=items))
    assert parts(found, JULY, LEISURE) == [140, 0, 0]


def test_an_item_stands_for_the_nearest_payment_of_its_category_and_no_other() -> None:
    """Two subscriptions of 10 and 40 a month: an item of 42 without a payer is the second."""
    rows = [
        *every_month("2024-06-01", 12, 3, "-10", LEISURE, "one"),
        *every_month("2024-06-01", 12, 8, "-40", LEISURE, "two"),
    ]
    found = estimate(
        book("2025-06-02", rows, items=[item(1, "42", "2025-06-08", category_id=LEISURE)])
    )
    assert parts(found, JULY, LEISURE) == [10 + 42, 0, 0]


def test_what_an_item_paid_before_it_was_linked_is_not_usual_spending() -> None:
    """A gym of 60 paid in April and May, only May linked: 60 a month and nothing usual."""
    april, may = every_month("2025-04-01", 2, 10, "-60", LEISURE, "gym")
    base = every_month("2024-12-01", 6, 20, "-300", FOOD)
    planned = item(1, "60", "2025-05-10", category_id=LEISURE)
    found = estimate(
        book(
            "2025-06-02",
            [*base, april, may],
            items=[planned],
            item_links={may.movement_id: (1, may.on)},
        )
    )
    assert parts(found, JULY, LEISURE) == [60, 0, 0]


# ---------------------------------------------------------------- charged and not linked


@pytest.mark.parametrize("recurrence", ["none", "monthly"])
def test_a_planned_charge_that_came_is_not_expected_though_not_linked(recurrence: Any) -> None:
    planned = item(1, "400", "2025-06-10", recurrence, category_id=INSURANCE)
    rows = household()
    before = pace("2025-06-15", rows, items=[planned])
    assert [x.source for x in before.pending if x.amount == 400] == ["planned"]
    charge = row("2025-06-12", "-400", INSURANCE, "cover")
    now = pace("2025-06-15", [*rows, charge], items=[planned])
    assert not [x for x in now.pending if x.source == "planned"]
    assert pace_line(now, INSURANCE).closing == 400
    # another amount or another category is something else
    for other in (
        row("2025-06-12", "-300", INSURANCE, "cover"),
        row("2025-06-12", "-400", FOOD, "cover"),
    ):
        now = pace("2025-06-15", [*rows, other], items=[planned])
        assert [x.amount for x in now.pending if x.source == "planned"] == [400]


def test_one_charge_pays_only_one_of_two_equal_items() -> None:
    items = [item(k, "50", "2025-06-10", "none", category_id=LEISURE) for k in (1, 2)]
    now = pace("2025-06-15", [row("2025-06-10", "-50", LEISURE, "a")], items=items)
    assert len(now.pending) == 1
    assert pace_line(now, LEISURE).closing == 100


# ---------------------------------------------------------------- loans


def test_a_loan_repeated_by_an_item_with_its_charges_linked_to_the_item() -> None:
    """The item says the same as the loan and its charges are linked to it: the loan counts."""
    charges = every_month("2025-05-01", 2, 10, "-500", HOUSING, "bank")
    kw: dict[str, Any] = {
        "items": [item(1, "500", "2025-05-10", category_id=HOUSING)],
        "item_links": {r.movement_id: (1, r.on) for r in charges},
        "repeated_items": frozenset({1}),
        "loans": loans(),
    }
    now = pace("2025-06-15", charges, **kw)
    assert (now.expense.spent, now.expense.closing) == (100, 100)
    assert (now.principal.spent, now.principal.closing) == (400, 400)
    assert not now.pending


def quarterly() -> list[LoanCharge]:
    return [
        LoanCharge((9, "installment", k), date(2024 + k // 4, 1 + 3 * (k % 4), 10),
                   D(1000), D(200), D(0), 1)
        for k in range(12)
    ]  # fmt: skip


def test_old_payments_of_a_loan_not_linked_are_not_usual_spending() -> None:
    """A loan every three months, nothing linked: 200 of interest when it is due and the rest
    of the months only the food."""
    rows = [
        *every_month("2024-06-01", 12, 20, "-300", FOOD),
        *(row(x.due.isoformat(), "-1200", None, "bank") for x in quarterly()[2:6]),
    ]
    found = estimate(book("2025-06-02", rows, loans=quarterly()))
    assert [found.total(m, "expense") for m in found.months[:4]] == [300, 500, 300, 300]
    assert found.principal(date(2025, 7, 1)) == 1000
    assert not found.possible
    assert found.contingency == 0


REPAID = LoanCharge((9, "prepayment", 1), date(2025, 6, 12), D(2000), D(50), D(20), 1)


@pytest.mark.parametrize(
    ("charges", "interest", "fees"),
    [
        (("-2070",), 70, 0),
        (("-2000", "-50", "-20"), 50, 20),
        (("-2050", "-20"), 50, 20),
        (("-2020", "-50"), 50, 20),
        (("-2000", "-70"), 70, 0),
        (("-2000", "-20"), 0, 20),  # the interest has not come
    ],
)
def test_an_early_repayment_in_several_charges(
    charges: tuple[str, ...], interest: int, fees: int
) -> None:
    rows = [row("2025-06-12", x, None, f"bank {x}") for x in charges]
    now = pace("2025-06-15", rows, loans=[REPAID])
    assert len(now.assumed_loans) == len(charges)
    assert (now.principal.spent, now.principal.closing) == (2000, 2000)
    spent = {x.category_id: x.spent for x in now.lines}
    assert (spent.get(INTEREST, 0), spent.get(FEES, 0)) == (interest, fees)
    assert now.expense.closing == interest + fees


def test_a_fee_alone_does_not_pay_an_early_repayment() -> None:
    now = pace("2025-06-15", [row("2025-06-12", "-20", None, "bank")], loans=[REPAID])
    assert not now.assumed_loans
    assert now.principal.closing == 2000


def test_the_principal_goes_to_the_month_the_user_chose() -> None:
    charge = row("2025-06-10", "-500", HOUSING, "bank")
    data = book("2025-06-15", [charge], loans=loans(),
                months_chosen={charge.movement_id: date(2025, 7, 1)})  # fmt: skip
    june, july = (
        month_pace(PaceInput(data, date(2025, m, 1), data.today)).principal for m in (6, 7)
    )
    assert (june.spent, july.spent) == (0, 400)


# ---------------------------------------------------------------- answered months


def test_an_accepted_month_is_not_added_to_the_item_for_it() -> None:
    """An extra pay accepted and then planned by hand is there once; an item of another payer or
    that was there before, of another amount, does not touch it."""
    accepted = [SpecialAnswer(None, "employer", "income", 12, D(2000), True, date(2025, 6, 1))]
    december = date(2025, 12, 1)
    planned = {"direction": "income", "category_id": SALARY}
    for items, total in (
        ([], 4000),
        ([item(1, "2000", "2025-12-15", "yearly", **planned)], 4000),
        ([item(1, "1500", "2025-12-15", "yearly", tracked_from=date(2025, 6, 9), **planned)], 4000),
        ([item(1, "1500", "2025-12-15", "yearly", **planned)], 5500),
        ([item(1, "2000", "2025-12-15", "yearly", counterparty_key="z", **planned)], 6000),
    ):
        found = estimate(book("2025-06-02", year(), items=items, specials=accepted))
        assert found.total(december, "income") == total


def test_an_accepted_month_is_not_added_to_the_charge_that_came_again() -> None:
    """900 in September, accepted; a year later it is known by itself."""
    rows = [
        *every_month("2024-06-01", 18, 10, "-300", FOOD),
        row("2024-09-15", "-900", LEISURE, "school"),
        row("2025-09-15", "-900", LEISURE, "school"),
    ]
    accepted = [SpecialAnswer(LEISURE, None, "expense", 9, D(900), True, date(2025, 6, 1))]
    found = estimate(book("2025-12-02", rows, specials=accepted))
    assert line_of(found, "2026-09-01", LEISURE).total == 900


def test_a_payer_of_both_sides_keeps_the_category_of_each() -> None:
    """The same name pays and is paid: an accepted answer of its income is an income."""
    rows = [
        *year(),
        *every_month("2024-06-01", 12, 5, "-30", LEISURE, "employer"),
    ]
    accepted = [SpecialAnswer(None, "employer", "income", 12, D(500), True, date(2025, 6, 1))]
    found = estimate(book("2025-06-02", rows, specials=accepted))
    assert parts(found, "2025-12-01", SALARY, "income")[2] == 500


# ---------------------------------------------------------------- what an item stands for


def by_month(found: Any, side: Any) -> list[int]:
    """From June on."""
    return [round(found.total(m, side)) for m in found.months]


EXTRA: dict[str, Any] = {"direction": "income", "category_id": SALARY}


@pytest.mark.parametrize("day", [12, 22, 28])
@pytest.mark.parametrize("how", ["category", "payer", "linked"])
def test_a_yearly_extra_pay_is_never_the_salary(day: int, how: str) -> None:
    """Of the same amount as the salary, whatever its day, with the payer or without, and linked
    to the one of last December: 2000 every month and 4000 in December."""
    december = row(f"2024-12-{day}", "2000", SALARY, "employer")
    extra = item(1, "2000", f"2025-12-{day}", "yearly", **EXTRA)
    links = {}
    if how == "payer":
        extra = replace(extra, counterparty_key="employer")
    elif how == "linked":
        links = {december.movement_id: (1, december.on)}
    data = book("2025-06-15", year(december), items=[extra], item_links=links)
    assert by_month(estimate(data), "income") == [2000] * 6 + [4000] + [2000] * 5


@pytest.mark.parametrize(
    ("amount", "payer", "day"), [("2100", None, 28), ("2000", None, 28), ("2100", "employer", 5)]
)
def test_what_an_item_replaces_goes_on_until_its_first_date(
    amount: str, payer: str | None, day: int
) -> None:
    """A new salary from September: June, July and August are still those of the old one."""
    new = item(1, amount, f"2025-09-{day:02}", counterparty_key=payer, **EXTRA)
    found = estimate(book("2025-06-15", year(), items=[new]))
    assert by_month(found, "income") == [2000] * 3 + [int(amount)] * 9


def test_what_an_item_takes_from_the_usual_spending_begins_with_it() -> None:
    rows = every_month("2024-06-01", 12, 20, "-200", LEISURE)
    gym = item(1, "60", "2025-09-10", category_id=LEISURE)
    found = estimate(book("2025-06-02", rows, items=[gym]))
    assert [parts(found, f"2025-{m:02}-01", LEISURE)[:2] for m in (8, 9)] == [[0, 200], [60, 140]]


def test_a_second_salary_of_the_category_is_another_one() -> None:
    """1800 planned next to a salary of 2000, more than a tenth away: 3800."""
    second = item(1, "1800", "2025-06-30", **EXTRA)
    found = estimate(book("2025-06-15", year(), items=[second]))
    assert by_month(found, "income") == [3800] * 12


@pytest.mark.parametrize("day", [20, 25, 28])
def test_a_one_off_pay_near_the_salary_is_added(day: int) -> None:
    once = item(1, "2000", f"2025-06-{day}", "none", **EXTRA)
    found = estimate(book("2025-06-15", year(), items=[once]))
    assert by_month(found, "income") == [4000] + [2000] * 11


def test_a_one_off_item_linked_to_the_salary_is_that_salary() -> None:
    """Planned by hand and paid: the salary of June is there once."""
    paid = row("2025-06-27", "2000", SALARY, "employer")
    once = item(1, "2000", "2025-06-28", "none", **EXTRA)
    links = {paid.movement_id: (1, once.first_due)}
    now = pace("2025-06-29", year(paid), items=[once], item_links=links)
    assert (now.income.spent, now.income.budget, now.income.closing) == (2000, 2000, 2000)


def test_a_yearly_item_of_a_shop_leaves_the_other_purchases_in_it() -> None:
    """50 a year to a shop where 100 are spent every month in two purchases."""
    rows = [
        r
        for day, amount in ((5, "-70"), (18, "-30"))
        for r in every_month("2024-06-01", 12, day, amount, LEISURE, f"shop{day}")
    ]
    rows = [replace(r, text_key="shop", cp_key="cp shop") for r in rows]
    yearly = item(1, "50", "2025-06-10", "yearly", counterparty_key="shop", category_id=LEISURE)
    found = estimate(book("2025-06-02", rows, items=[yearly]))
    assert by_month(found, "expense") == [150] + [100] * 11
    bought = replace(row("2025-06-09", "-20", LEISURE, "shop"), cp_key="cp shop")
    now = pace("2025-06-10", [*rows, bought], items=[yearly])
    assert [x.amount for x in now.pending if x.source == "planned"] == [50]


def test_two_different_charges_a_month_are_expected_in_full() -> None:
    rows = [
        replace(r, text_key="cover", cp_key="cp cover")
        for day, amount in ((5, "-70"), (18, "-30"))
        for r in every_month("2024-06-01", 12, day, amount, INSURANCE, "cover")
    ]
    assert by_month(estimate(book("2025-06-02", rows)), "expense") == [100] * 12


def test_a_yearly_charge_paid_some_weeks_before() -> None:
    """300 expected on the 25th and 280 charged on the 2nd: it has come."""
    planned = item(1, "300", "2025-06-25", "yearly", category_id=INSURANCE)
    now = pace("2025-06-15", [*household(), row("2025-06-02", "-280", INSURANCE, "cover")],
               items=[planned])  # fmt: skip
    assert not [x for x in now.pending if x.source == "planned"]
    assert pace_line(now, INSURANCE).closing == 280


def test_the_payments_of_a_loan_kept_apart_repeat_with_their_interest() -> None:
    """Out of the forecast, five payments linked and the last one not: 100 a month."""
    rows = [
        *(replace(row(f"2025-{m:02}-10", "-100", INTEREST, "bank"), part="interest")
          for m in range(1, 6)),
        row("2025-06-10", "-500", None, "bank"),
    ]  # fmt: skip
    apart = [replace(x, due=date(2025, 6, 10)) for x in loans(1)]
    found = estimate(book("2025-06-15", rows, loans_apart=apart))
    assert by_month(found, "expense") == [100] * 12


@pytest.mark.parametrize(("old", "new"), [("800", "850"), ("800", "1000")])
def test_a_rent_that_ends_and_the_next_one(old: str, new: str) -> None:
    """The repairs of the same category, 40 a month, stay whatever the new rent is."""
    rows = [
        *every_month("2024-06-01", 13, 1, f"-{old}", LEISURE, "landlord"),
        *(row(f"{add_months(date(2024, 6, 1), k):%Y-%m}-{5 + k:02}", "-40", LEISURE, f"repair{k}")
          for k in range(12)),
    ]  # fmt: skip
    items = [
        item(1, old, "2025-01-01", category_id=LEISURE, until=date(2025, 8, 31)),
        item(2, new, "2025-09-01", category_id=LEISURE),
    ]
    found = estimate(book("2025-06-15", rows, items=items))
    assert by_month(found, "expense") == [int(old) + 40] * 3 + [int(new) + 40] * 9


def test_what_an_item_takes_from_the_usual_spending_ends_with_it() -> None:
    """60 of the 200 of leisure until August, 70 from September: 200, then 210; and after an item
    that nothing follows, 200 again."""
    rows = every_month("2024-06-01", 12, 20, "-200", LEISURE)
    first = item(1, "60", "2025-06-10", category_id=LEISURE, until=date(2025, 8, 31))
    second = item(2, "70", "2025-09-10", category_id=LEISURE)
    found = estimate(book("2025-06-02", rows, items=[first]))
    assert by_month(found, "expense") == [200] * 12
    found = estimate(book("2025-06-02", rows, items=[first, second]))
    assert by_month(found, "expense") == [200] * 3 + [210] * 9


def test_a_payer_without_pattern_is_usual_until_its_item_begins() -> None:
    """25 a month in a shop, on any day; 40 planned there from September."""
    amounts = (24, 26, 25, 12, 38, 15, 35, 25, 28, 22, 18, 32)
    rows = [
        row(f"{add_months(date(2024, 6, 1), k):%Y-%m}-{1 + 7 * k % 27:02}", f"-{x}", LEISURE, "sh")
        for k, x in enumerate(amounts)
    ]  # fmt: skip
    planned = item(1, "40", "2025-09-10", counterparty_key="sh", category_id=LEISURE)
    found = estimate(book("2025-06-02", rows, items=[planned]))
    assert by_month(found, "expense") == [25] * 3 + [40] * 9


def test_a_yearly_item_paid_at_a_higher_price_and_a_usual_purchase() -> None:
    """300 planned: 390 of its payer pay it; 300 of a shop of every month, without a payer, do
    not."""
    planned = item(
        1, "300", "2025-06-10", "yearly", category_id=INSURANCE, counterparty_key="cover"
    )
    now = pace("2025-06-15", [*household(), row("2025-06-10", "-390", INSURANCE, "cover")],
               items=[planned])  # fmt: skip
    assert pace_line(now, INSURANCE).closing == 390
    rows = every_month("2024-06-01", 13, 10, "-300", LEISURE, "market")
    planned = item(1, "300", "2025-06-20", "yearly", category_id=LEISURE)
    now = pace("2025-06-15", rows, items=[planned])
    assert [x.amount for x in now.pending if x.source == "planned"] == [300]


def test_an_item_of_one_of_two_charges_a_month_does_not_replace_both() -> None:
    rows = [
        replace(r, text_key="cover", cp_key="cp cover")
        for day, amount in ((5, "-70"), (18, "-30"))
        for r in every_month("2024-06-01", 12, day, amount, INSURANCE, "cover")
    ]
    both = estimate(
        book("2025-06-02", rows, items=[item(1, "105", "2025-06-05", category_id=INSURANCE)])
    )
    assert by_month(both, "expense") == [105] * 12
    one = estimate(
        book("2025-06-02", rows, items=[item(1, "30", "2025-06-18", category_id=INSURANCE)])
    )
    assert by_month(one, "expense") == [130] * 12


def changed(amount: str, first: str, category: int) -> Any:
    """An item of the form, with what it replaces."""
    made = item(
        1, amount, first, direction="income", counterparty_key="employer", category_id=category
    )
    return replace(made, any_payer=True)


def test_what_an_item_replaces_may_come_from_another_payer() -> None:
    """2300 from September in another job, instead of 2000: before, the month of the first one and
    when it already repeats."""
    new = changed("2300", "2025-09-28", SALARY)
    assert by_month(estimate(book("2025-06-15", year(), items=[new])), "income") == (
        [2000] * 3 + [2300] * 9
    )
    rows = year(
        *(row(f"2025-{m:02}-28", "2000", SALARY, "employer") for m in (6, 7, 8)),
        row("2025-09-28", "2300", SALARY, "another"),
    )
    now = pace("2025-09-30", rows, items=[new])
    assert (now.income.spent, now.income.closing) == (2300, 2300)
    less = [*rows[:-1], row("2025-09-27", "2250", SALARY, "another")]
    assert pace("2025-09-30", less, items=[new]).income.closing == 2250
    rows += [row(f"2025-{m}-28", "2300", SALARY, "another") for m in (10, 11)]
    found = estimate(book("2025-12-05", rows, items=[new]))
    assert by_month(found, "income") == [2300] * 12


@pytest.mark.parametrize(
    ("other", "day", "new"), [("2250", 28, "2300"), ("2300", 28, "2300"), ("2100", 5, "2200")]
)
def test_what_an_item_replaces_is_not_the_other_salary(other: str, day: int, new: str) -> None:
    """The other person of the household earns much the same: only the chosen one ends."""
    rows = year(*every_month("2024-06-01", 12, day, other, SALARY, "partner"))
    found = estimate(book("2025-06-15", rows, items=[changed(new, "2025-09-28", SALARY)]))
    assert by_month(found, "income") == [2000 + int(other)] * 3 + [int(new) + int(other)] * 9


@pytest.mark.parametrize(("missing", "expected"), [(1, 3800), (2, 2000), (5, 2000)])
def test_a_second_salary_of_a_payer_that_ends(missing: int, expected: int) -> None:
    """It may be late one month; then it is no longer expected."""
    second = every_month("2024-06-01", 12, 12, "1800", SALARY, "employer")
    rows = [
        *every_month("2024-06-01", 12, 28, "2000", SALARY, "employer"),
        *second[: 12 - missing],
    ]
    assert by_month(estimate(book("2025-06-15", rows)), "income") == [expected] * 12


def test_two_salaries_of_a_payer_around_the_end_of_the_month() -> None:
    """2000 on the 28th and 1800 on the 5th, with the same text: 3800, not 2000."""
    rows = [
        *every_month("2024-06-01", 12, 28, "2000", SALARY, "employer"),
        *every_month("2024-06-01", 13, 5, "1800", SALARY, "employer"),
    ]
    assert by_month(estimate(book("2025-06-15", rows)), "income") == [3800] * 12


def test_an_item_that_begins_the_day_the_other_ends() -> None:
    """The last month of the first one is September."""
    rows = [
        *every_month("2024-06-01", 13, 1, "-800", LEISURE, "landlord"),
        *every_month("2024-06-01", 12, 20, "-40", LEISURE),
    ]
    items = [
        item(1, "800", "2025-01-01", category_id=LEISURE, until=date(2025, 9, 1)),
        item(2, "1000", "2025-09-01", category_id=LEISURE),
    ]
    found = estimate(book("2025-06-15", rows, items=items))
    assert by_month(found, "expense") == [840] * 3 + [1840] + [1040] * 8


def test_what_ends_before_its_day_takes_nothing_that_month() -> None:
    rows = every_month("2024-06-01", 12, 20, "-200", LEISURE)
    gym = item(1, "60", "2025-06-10", category_id=LEISURE, until=date(2025, 10, 5))
    assert by_month(estimate(book("2025-06-02", rows, items=[gym])), "expense") == [200] * 12
