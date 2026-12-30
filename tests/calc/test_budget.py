"""The estimate of 12 months and the pace of a month (SPEC 16.3.2 to 16.3.4) by hand. Every name
and amount is invented."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import date
from decimal import Decimal as D
from itertools import count
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.core.calc.budget import (
    AcceptedAmount,
    Estimate,
    EstimateInput,
    LoanCharge,
    LoanPaid,
    MonthPace,
    OneOff,
    PaceInput,
    PaceLine,
    SpecialAnswer,
    estimate,
    month_pace,
    recurring_series,
)
from app.core.calc.cashflow import add_months, month_end, month_start
from app.core.calc.model import CategoryInfo, CountedRow, Direction, PlannedItemInfo

SALARY, HOUSING, RENT, FOOD, INSURANCE, LEISURE, INTEREST, FEES = 1, 2, 3, 4, 5, 6, 7, 8
CATEGORIES = {
    SALARY: CategoryInfo(SALARY, None, "income"),
    HOUSING: CategoryInfo(HOUSING, None, "expense"),
    RENT: CategoryInfo(RENT, HOUSING, "expense"),
    **{i: CategoryInfo(i, None, "expense") for i in (FOOD, INSURANCE, LEISURE, INTEREST, FEES)},
}
CARD = 2
_ids = count(1)


def row(
    on: str | date,
    amount: str,
    category: int | None,
    text: str | None = None,
    *,
    account: int = 1,
    extraordinary: bool = False,
) -> CountedRow:
    """A movement with its sign: a positive amount in a category of expenses is a refund."""
    value = D(amount)
    side: Direction = "income" if category == SALARY else "expense"
    return CountedRow(
        movement_id=next(_ids),
        on=date.fromisoformat(on) if isinstance(on, str) else on,
        account_id=account,
        currency="EUR",
        amount=value,
        amount_base=value,
        category_id=category,
        side=side,
        value=value if side == "income" else -value,
        cp_key=None if text is None else f"cp {text}",
        desc_key=None,
        text_key=text,
        extraordinary=extraordinary,
    )


def every_month(
    first: str,
    months: int,
    day: int,
    amount: str,
    category: int | None,
    text: str | None = None,
    **kw: Any,
) -> list[CountedRow]:
    start = date.fromisoformat(first)
    return [
        row(m.replace(day=min(day, month_end(m).day)), amount, category, text, **kw)
        for m in (add_months(start, k) for k in range(months))
    ]


def book(today: str, rows: Sequence[CountedRow], **kw: Any) -> EstimateInput:
    return EstimateInput(
        today=date.fromisoformat(today),
        rows=rows,
        first_month=min((r.on for r in rows), default=None),
        categories=CATEGORIES,
        yearly_categories=frozenset({INSURANCE}),
        interest_category=INTEREST,
        fees_category=FEES,
        **kw,
    )


def pace(today: str, rows: Sequence[CountedRow], **kw: Any) -> MonthPace:
    data = book(today, rows, **kw)
    return month_pace(PaceInput(data, month_start(data.today), data.today))


def line_of(found: Estimate, month: str, category: int | None, side: Direction = "expense") -> Any:
    [x] = [
        x
        for x in found.lines
        if (x.month, x.category_id, x.direction) == (date.fromisoformat(month), category, side)
    ]
    return x


def parts(found: Estimate, month: str, category: int, side: Direction = "expense") -> list[D]:
    x = line_of(found, month, category, side)
    return [x.receipts, x.usual, x.special]


def pace_line(found: MonthPace, category: int | None, side: Direction = "expense") -> PaceLine:
    [x] = [x for x in found.lines if (x.category_id, x.direction) == (category, side)]
    return x


def item(
    ident: int, amount: str, first: str, recurrence: Any = "monthly", **kw: Any
) -> PlannedItemInfo:
    values: dict[str, Any] = {
        "direction": "expense", "amount_min": None, "amount_max": None, "fixed": True,
        "currency": "EUR", "months": frozenset(), "until": None, "tracked_from": date(2025, 1, 1),
        "category_id": None, "account_id": None, "counterparty_key": None, "active": True, **kw,
    }  # fmt: skip
    return PlannedItemInfo(
        id=ident,
        amount=D(amount),
        first_due=date.fromisoformat(first),
        recurrence=recurrence,
        **values,
    )


# ---------------------------------------------------------------- the example of 16.3.4


def household() -> list[CountedRow]:
    """February to May: a rent of 800 on the 1st, 60 of electricity on the 20th and 300 of food."""
    return [
        *every_month("2025-02-01", 4, 1, "-800", RENT, "rent"),
        *every_month("2025-02-01", 4, 20, "-60", HOUSING, "light"),
        *every_month("2025-02-01", 4, 10, "-300", FOOD),
    ]


JUNE = [("2025-06-01", "-800", RENT, "rent"), ("2025-06-05", "-170", FOOD, None)]


def test_example_of_the_specification() -> None:
    """Day 15 of 30, four months of history, so the usual 300 are spread evenly.

    budget 800 + 60 + 300 = 1160; by now 800 + 300 x 15/30 = 950; spent 800 + 170 = 970;
    closing 970 + 60 + 300 x 15/30 = 1180."""
    found = pace("2025-06-15", [*household(), *(row(*x) for x in JUNE)])
    assert found.expense.budget == D(1160)
    assert found.expense.normal == D(950)
    assert found.expense.spent == D(970)
    assert found.expense.closing == D(1180)
    assert found.provisional
    assert [(x.due.day, x.amount) for x in found.pending] == [(20, D(60))]
    # by first level: the rent (a child) and the electricity are both in housing
    housing, food = pace_line(found, HOUSING), pace_line(found, FOOD)
    assert (housing.spent, housing.budget, housing.normal, housing.closing) == (800, 860, 800, 860)
    assert (food.spent, food.budget, food.normal, food.closing) == (170, 300, 150, 320)
    # the line of the chart: 800 + 300 x 1/30 the first day, 860 + 300 the last one
    whole = [sum(x) for x in zip(*(x.normal_by_day for x in found.lines), strict=True)]
    assert (whole[0], whole[14], whole[-1]) == (810, 950, 1160)


def test_a_receipt_is_not_expected_twice_though_its_amount_changes() -> None:
    """The electricity came the 12th with 75 instead of 60: 800 + 75 + 170 + 300 x 15/30 = 1195,
    and the budget is still what was expected, 1160. From July on it is the last charge, 75."""
    rows = [*household(), *(row(*x) for x in JUNE), row("2025-06-12", "-75", HOUSING, "light")]
    found = pace("2025-06-15", rows)
    assert (found.expense.closing, found.expense.budget) == (1195, 1160)
    assert not found.pending
    later = estimate(book("2025-06-15", rows))
    assert parts(later, "2025-06-01", HOUSING) == [860, 0, 0]
    assert parts(later, "2025-07-01", HOUSING) == [875, 0, 0]


# ---------------------------------------------------------------- how much history there is


@pytest.mark.parametrize(
    ("months", "usual", "provisional"), [(2, 0, True), (4, 300, True), (8, 300, False)]
)
def test_with_two_four_and_eight_months(months: int, usual: int, provisional: bool) -> None:
    """300 of food a month: with two months nothing is proposed for it, with four it is
    provisional and with eight it is not."""
    first = add_months(date(2025, 6, 1), -months)
    rows = every_month(first.isoformat(), months, 10, "-300", FOOD)
    # the charge of a yearly planned item is known however short the history is
    found = estimate(book("2025-06-15", rows, items=[item(1, "90", "2025-08-03", "yearly")]))
    assert (found.history_months, found.provisional) == (months, provisional)
    assert found.total(date(2025, 7, 1), "expense") == usual
    assert found.total(date(2025, 8, 1), "expense") == usual + 90


def test_the_curve_of_eight_months() -> None:
    """Every month 200 on the 5th and 100 on the 25th. On the 15th two thirds are done: by now
    200, and with 180 spent the closing is 180 + 100. Evenly it would have been 180 + 150."""
    rows = [
        *every_month("2024-10-01", 8, 5, "-200", FOOD),
        *every_month("2024-10-01", 8, 25, "-100", FOOD),
        row("2025-06-04", "-180", FOOD),
    ]
    found = pace_line(pace("2025-06-15", rows), FOOD)
    assert round(found.normal, 20) == 200
    assert round(found.closing, 20) == 280


def test_a_refund_never_takes_the_curve_down() -> None:
    """Every month 300 on the 5th and 100 back on the 20th: the usual is 200. On the 10th the
    part done is 300/200, which counts as 1, and it stays there after the refund: by now 200.
    The refund of this month comes off its category: 300 - 100 = 200."""
    rows = [
        *every_month("2024-10-01", 8, 5, "-300", FOOD),
        *every_month("2024-10-01", 8, 20, "100", FOOD),
        row("2025-06-05", "-300", FOOD),
    ]
    before = pace_line(pace("2025-06-10", rows), FOOD)
    assert (before.budget, before.normal, before.spent, before.closing) == (200, 200, 300, 300)
    assert list(before.normal_by_day) == sorted(before.normal_by_day)
    after = pace_line(pace("2025-06-25", [*rows, row("2025-06-20", "100", FOOD)]), FOOD)
    assert (after.normal, after.spent, after.closing) == (200, 200, 200)


def test_leap_february() -> None:
    """2024 has 29 days: with 290 of food a month and no curve yet, on the 14th the usual is
    290 x 14/29 = 140 and, with 100 spent, the closing is 100 + 150. A charge of the 31st is due
    on the 29th."""
    rows = [
        *every_month("2023-10-01", 4, 10, "-290", FOOD),
        *every_month("2023-10-01", 4, 31, "-50", HOUSING, "gym"),
        row("2024-02-05", "-100", FOOD),
    ]
    found = pace("2024-02-14", rows)
    food = pace_line(found, FOOD)
    assert (round(food.normal, 20), round(food.closing, 20)) == (140, 250)
    assert [x.due for x in found.pending] == [date(2024, 2, 29)]


# ---------------------------------------------------------------- income


def salary(
    first: str, months: int, *, together: bool, extra_months: Sequence[int] = (6, 12)
) -> list[CountedRow]:
    """2000 on the 26th and, in June and December, 1500 more: in it or apart, on the 20th."""
    out: list[CountedRow] = []
    for k in range(months):
        m = add_months(date.fromisoformat(first), k)
        extra = m.month in (6, 12)
        out.append(row(m.replace(day=26), "3500" if extra and together else "2000", SALARY, "job"))
        if extra and not together:
            out.append(row(m.replace(day=20), "1500", SALARY, "job"))
    return out


@pytest.mark.parametrize("together", [True, False])
def test_extra_pay_seen_two_years(together: bool) -> None:
    """Two years of history: June and December have 1500 more than the 2000 of every month,
    whether they come in the same payment or in another one."""
    found = estimate(book("2025-05-10", salary("2023-05-01", 24, together=together)))
    assert not found.possible
    assert parts(found, "2025-05-01", SALARY, "income") == [2000, 0, 0]
    assert parts(found, "2025-06-01", SALARY, "income") == [2000, 0, 1500]
    assert parts(found, "2025-12-01", SALARY, "income") == [2000, 0, 1500]
    assert sum(found.total(m, "income") for m in found.months) == 14 * 2000 - 1000


@pytest.mark.parametrize("together", [True, False])
def test_extra_pay_seen_once_is_a_question(together: bool) -> None:
    """Twelve months: the two extra pays are possible and add nothing until the user says so."""
    data = book("2025-05-10", salary("2024-05-01", 12, together=together))
    found = estimate(data)
    assert [(x.month_of_year, x.amount, x.group_key) for x in found.possible] == [
        (6, 1500, "job"),
        (12, 1500, "job"),
    ]
    assert found.total(date(2025, 6, 1), "income") == 2000
    yes = SpecialAnswer(None, "job", "income", 6, D(1500), True, date(2025, 5, 1))
    no = replace(yes, month_of_year=12, accepted=False)
    answered = estimate(replace(data, specials=[yes, no]))
    assert not answered.possible
    assert parts(answered, "2025-06-01", SALARY, "income") == [2000, 0, 1500]
    assert parts(answered, "2025-12-01", SALARY, "income") == [2000, 0, 0]


def test_a_rise_counts_once_it_has_come_twice() -> None:
    """2000 a month and then 2100: after one month of it 2000 are expected, after two, 2100."""
    rows = every_month("2024-06-01", 11, 26, "2000", SALARY, "job")
    once = [*rows, row("2025-05-26", "2100", SALARY, "job")]
    twice = [*once, row("2025-06-26", "2100", SALARY, "job")]
    assert parts(estimate(book("2025-06-10", once)), "2025-07-01", SALARY, "income")[0] == 2000
    assert parts(estimate(book("2025-07-10", twice)), "2025-08-01", SALARY, "income")[0] == 2100


def test_a_salary_paid_early_counts_in_its_month() -> None:
    """A salary of the 1st; that of March came on 27 February. February had one (the 1st) and
    March has one, already received."""
    rows = [
        *every_month("2024-09-01", 6, 1, "2000", SALARY, "job"),
        row("2025-02-27", "2000", SALARY, "job"),
    ]
    february = pace("2025-02-28", rows)
    assert (february.income.spent, february.income.closing) == (2000, 2000)
    march = pace("2025-03-05", rows)
    assert (march.income.spent, march.income.closing, march.income.budget) == (2000, 2000, 2000)
    assert [x.on for x in march.movements] == [date(2025, 2, 27)]
    # the month the user chooses always wins
    chosen = {rows[-1].movement_id: date(2025, 2, 1)}
    assert pace("2025-03-05", rows, months_chosen=chosen).income.spent == 0


def test_a_pay_that_does_not_come_stops_adding_after_ten_days() -> None:
    """Due on the 5th and with data up to today: on the 15th it is still expected, on the 16th
    it is missing. If the account has nothing loaded since the 6th it is still expected."""
    rows = every_month("2024-09-01", 6, 5, "2000", SALARY, "job")
    still, gone = (pace(f"2025-03-{d}", rows, data_until={1: date(2025, 3, d)}) for d in (15, 16))
    assert (still.income.closing, still.missing) == (2000, ())
    assert gone.income.closing == 0
    assert [x.due for x in gone.missing] == [date(2025, 3, 5)]
    unloaded = pace("2025-03-28", rows, data_until={1: date(2025, 3, 6)})
    assert unloaded.income.closing == 2000


# ---------------------------------------------------------------- special months and one-offs


def test_yearly_insurance_counts_in_its_month_and_not_in_the_usual() -> None:
    """310 on 14 March of two years: March has 310 and no other month anything. The second one
    does not raise the usual either, though it is inside the 12 months."""
    rows = [
        *every_month("2023-03-01", 26, 10, "-100", FOOD),
        row("2024-03-14", "-300", INSURANCE, "cover"),
        row("2025-03-12", "-310", INSURANCE, "cover"),
    ]
    found = estimate(book("2025-05-10", rows))
    insurance = [x.total for x in found.lines if x.category_id == INSURANCE]
    assert insurance == [310 if m.month == 3 else 0 for m in found.months]
    assert (found.contingency, found.possible) == (0, ())


def test_yearly_insurance_seen_once_is_a_question() -> None:
    """The only charge, of 310, is neither usual nor a contingency. One of 49.99 is not a
    possible yearly charge."""
    rows = [
        *every_month("2024-05-01", 12, 10, "-100", FOOD),
        row("2025-03-12", "-310", INSURANCE, "cover"),
    ]
    data = book("2025-05-10", rows)
    found = estimate(data)
    assert [(x.month_of_year, x.day, x.amount) for x in found.possible] == [(3, 12, 310)]
    assert sum(found.total(m, "expense") for m in found.months) == 12 * 100
    yes = SpecialAnswer(None, "cover", "expense", 3, D(310), True, date(2025, 5, 1))
    assert parts(estimate(replace(data, specials=[yes])), "2026-03-01", INSURANCE) == [0, 0, 310]
    small = [*rows[:-1], row("2025-03-12", "-49.99", INSURANCE, "cover")]
    assert not [x for x in estimate(book("2025-05-10", small)).possible if x.group_key]


def test_special_august_two_years() -> None:
    """100 of leisure a month and, in August, 900 more in one payment one year and 700 the next
    one. The other months average 100, so August adds (900 + 700) / 2 = 800. What comes back is
    not a contingency."""
    rows = [
        *every_month("2023-06-01", 24, 10, "-100", LEISURE),
        row("2023-08-12", "-900", LEISURE),
        row("2024-08-12", "-700", LEISURE),
    ]
    found = estimate(book("2025-06-10", rows))
    assert parts(found, "2025-08-01", LEISURE) == [0, 100, 800]
    assert parts(found, "2025-09-01", LEISURE) == [0, 100, 0]
    assert (found.contingency, found.possible) == (0, ())


def test_special_august_seen_once_adds_nothing_until_confirmed() -> None:
    """One year: 100 a month and 280 in August, in small purchases. The other eleven average 100,
    180 more is over 30 % and over 150: a question. The usual is (1380 - 180) / 12 = 100."""
    rows = [
        *every_month("2024-06-01", 12, 10, "-100", LEISURE),
        *(row(f"2024-08-{d}", "-60", LEISURE) for d in (12, 13, 14)),
    ]
    data = book("2025-06-10", rows)
    found = estimate(data)
    assert [(x.category_id, x.month_of_year, x.amount) for x in found.possible] == [
        (LEISURE, 8, 180)
    ]
    assert parts(found, "2025-08-01", LEISURE) == [0, 100, 0]
    yes = SpecialAnswer(LEISURE, None, "expense", 8, D(180), True, date(2025, 6, 1))
    assert parts(estimate(replace(data, specials=[yes])), "2025-08-01", LEISURE) == [0, 100, 180]


@pytest.mark.parametrize(
    ("more", "usual", "asked"), [("50.00", "112.5", []), ("50.01", "100", [D("150.01")])]
)
def test_a_special_month_of_a_category_is_worth_more_than_150(
    more: str, usual: str, asked: list[D]
) -> None:
    """100 a month and, in August, 100 more and another 50.00 or 50.01. Exactly 150 over the
    other months is not asked and stays in the usual, (1200 + 150) / 12 = 112.50; a cent more is
    a question, and the usual is 100. With two years, 150 each time is not set apart either:
    (2400 + 300 - 1200 - 150) / 12 = 112.50 in the last twelve months."""
    august = [("12", "-100"), ("13", f"-{more}")]
    rows = [
        *every_month("2024-06-01", 12, 10, "-100", LEISURE),
        *(row(f"2024-08-{d}", amount, LEISURE) for d, amount in august),
    ]
    found = estimate(book("2025-06-10", rows))
    assert [x.amount for x in found.possible] == asked
    assert parts(found, "2025-08-01", LEISURE) == [0, D(usual), 0]
    before = [
        *every_month("2023-06-01", 12, 10, "-100", LEISURE),
        *(row(f"2023-08-{d}", amount, LEISURE) for d, amount in august),
    ]
    twice = estimate(book("2025-06-10", [*before, *rows]))
    assert parts(twice, "2025-08-01", LEISURE) == [0, D(usual), sum(asked, D(0))]
    assert not twice.possible


# ---------------------------------------------------------------- the last month not loaded


def loaded(until: str, *, small: int = 0) -> Estimate:
    """On 5 June, with the bank loaded to the 4th and the card up to `until`. Each month from
    April 2024, 100 of food from the bank on the 10th and, with the card, 100 on the 5th and 100
    on the 25th; of a repair, 240 in May 2024 and 600 in May 2025. `small` payments with a third
    account, not loaded since January."""
    rows = [
        *every_month("2024-04-01", 14, 10, "-100", FOOD),
        *every_month("2024-04-01", 14, 5, "-100", FOOD, account=CARD),
        *every_month("2024-04-01", 14, 25, "-100", FOOD, account=CARD),
        row("2024-05-14", "-240", HOUSING, extraordinary=True),
        row("2025-05-14", "-600", HOUSING, extraordinary=True),
        *(row(date(2025, 1, d + 1), "-12", LEISURE, account=3) for d in range(small)),
    ]
    end = date.fromisoformat(until)
    rows = [r for r in rows if r.account_id != CARD or r.on <= end]
    data_until = {1: date(2025, 6, 4), CARD: end}
    if small:
        data_until[3] = date(2025, 1, 31)
    return estimate(book("2025-06-05", rows, data_until=data_until))


def test_a_last_month_not_loaded_does_not_count() -> None:
    """The card has nothing from 10 May to the 31st, 21 days, and never went more than 20 without
    a payment (from the 5th to the 25th): May lacks its end. The window goes from May 2024 to
    April 2025: 300 of food a month, and 240 / 12 = 20 of contingency."""
    found = loaded("2025-05-10")
    assert parts(found, "2025-07-01", FOOD) == [0, 300, 0]
    assert (found.contingency, found.history_months) == (20, 12)


def test_a_usual_time_without_movements_is_not_a_month_not_loaded() -> None:
    """Loaded to 11 May there are 20 days left, no more than usual: May counts, with the 200 it
    has. (11 x 300 + 200) / 12 of food, and 600 / 12 = 50 of contingency."""
    found = loaded("2025-05-11")
    assert round(parts(found, "2025-07-01", FOOD)[1], 20) == round(D(3500) / 12, 20)
    assert (found.contingency, found.unloaded_months) == (50, 0)


def test_one_charge_a_month_is_not_a_month_not_loaded() -> None:
    """A second account with a single charge on the 10th. On 5 June its last one is that of May,
    21 days before the end, and there are up to 31 between two: May counts."""
    rows = [
        *every_month("2024-06-01", 12, 28, "-100", FOOD),
        *every_month("2024-06-01", 12, 10, "-20", LEISURE, account=CARD),
    ]
    until = {1: date(2025, 6, 4), CARD: date(2025, 5, 10)}
    assert estimate(book("2025-06-05", rows, data_until=until)).unloaded_months == 0


def test_an_account_up_to_date_makes_its_last_month_count() -> None:
    """The card is said to be loaded to 31 May: its month is whole. June 2024 to May 2025, with
    300 of food a month, and 600 / 12 = 50 of contingency."""
    found = loaded("2025-05-31")
    assert parts(found, "2025-07-01", FOOD) == [0, 300, 0]
    assert found.contingency == 50


def test_an_abandoned_account_takes_the_window_back_two_months_and_no_more() -> None:
    """The card ends on 20 January: May and April are left out, February and March are not. From
    April 2024 to March 2025 there are 12 x 100 of the bank and, of the card, 9 x 200 up to
    December and the 100 of 5 January: 3100 / 12. The repair of May 2024 is inside."""
    found = loaded("2025-01-20")
    assert round(parts(found, "2025-07-01", FOOD)[1], 20) == round(D(3100) / 12, 20)
    assert found.contingency == 20


@pytest.mark.parametrize(("payments", "contingency"), [(11, 50), (12, 20)])
def test_an_account_with_less_than_a_payment_a_month_does_not_stop_the_window(
    payments: int, contingency: int
) -> None:
    """Another account, last loaded in January. With 11 payments in the 12 months it does not
    count for the rule, and May does: 600 / 12 = 50. With 12 it takes the window two months back,
    to April 2024 to March 2025, where the repair is that of 240."""
    assert loaded("2025-05-31", small=payments).contingency == contingency


def test_the_months_not_loaded_never_leave_less_than_three() -> None:
    """Three months of history and the last one without its end: going back would leave two and
    no estimate at all, so it still counts: (300 + 300 + 100) / 3."""
    rows = [
        *every_month("2025-03-01", 3, 5, "-100", FOOD),
        *every_month("2025-03-01", 2, 25, "-200", FOOD),
    ]
    found = estimate(book("2025-06-05", rows, data_until={1: date(2025, 5, 5)}))
    assert round(parts(found, "2025-07-01", FOOD)[1], 20) == round(D(700) / 3, 20)


def test_a_repair_goes_to_the_contingency() -> None:
    """600 once in a category of 100 a month: 600 / 12 = 50 of contingency each month and 100
    usual. If the user says it is ordinary, (1200 + 600) / 12 = 150 and no contingency."""
    repair = row("2025-02-12", "-600", HOUSING)
    rows = [*every_month("2023-06-01", 24, 10, "-100", HOUSING), repair]
    found = estimate(book("2025-06-10", rows))
    assert (found.contingency, parts(found, "2025-07-01", HOUSING)) == (50, [0, 100, 0])
    assert found.total(date(2025, 7, 1), "expense") == 150
    ordinary = estimate(book("2025-06-10", rows, ordinary=frozenset({repair.movement_id})))
    assert (ordinary.contingency, parts(ordinary, "2025-07-01", HOUSING)[1]) == (0, 150)


def test_a_repair_of_this_month_uses_the_contingency() -> None:
    """The same household on 15 June, with 400 of another repair and the usual 100 paid. The
    repair is apart: the category ends at 100, and the contingency at 400 + 50 x 15/30."""
    rows = [
        *every_month("2023-06-01", 24, 10, "-100", HOUSING),
        row("2025-02-12", "-600", HOUSING),
        row("2025-06-10", "-100", HOUSING),
        row("2025-06-12", "-400", HOUSING),
    ]
    found = pace("2025-06-15", rows)
    assert (pace_line(found, HOUSING).spent, pace_line(found, HOUSING).closing) == (100, 100)
    assert (found.contingency.spent, found.contingency.closing) == (400, 425)
    assert found.expense.closing == 525


def test_what_a_special_month_has_used_is_not_expected_again() -> None:
    """August adds 800 to the usual 100 (all of it on the 10th). On day 5 all is to come: 900.
    Paid 700 of the trip on the 7th, on the 9th there are 200 left of 900. At the end, nothing."""
    rows = [
        *every_month("2023-08-01", 24, 10, "-100", LEISURE),
        row("2023-08-10", "-800", LEISURE),
        row("2024-08-10", "-800", LEISURE),
    ]
    trip = row("2025-08-07", "-700", LEISURE)
    assert pace("2025-08-05", rows).expense.closing == 900
    assert pace("2025-08-09", [*rows, trip]).expense.closing == 900
    assert pace("2025-08-31", [*rows, trip]).expense.closing == 700


# ---------------------------------------------------------------- accounts


def two_accounts() -> list[CountedRow]:
    """300 of food a month: 200 with the current account and 100 with the card."""
    return [
        *every_month("2025-02-01", 4, 10, "-200", FOOD),
        *every_month("2025-02-01", 4, 12, "-100", FOOD, account=CARD),
    ]


def test_an_account_without_its_statement_is_not_a_saving() -> None:
    """30 days, on the 20th, evenly. The current account has 150 up to the 20th; the card, 40 up
    to the 5th. By now 200 x 20/30 + 100 x 5/30 = 150. Closing 190 + 200 x 10/30 + 100 x 25/30
    = 340. If the card were up to date (it says there is nothing more), 190 + 300 x 10/30 = 290."""
    rows = [
        *two_accounts(),
        row("2025-06-18", "-150", FOOD),
        row("2025-06-05", "-40", FOOD, account=CARD),
    ]
    late = pace("2025-06-20", rows, data_until={1: date(2025, 6, 20), CARD: date(2025, 6, 5)})
    assert round(late.expense.normal, 20) == 150
    assert round(late.expense.closing, 20) == 340
    done = pace("2025-06-20", rows, data_until={1: date(2025, 6, 20), CARD: date(2025, 6, 20)})
    assert round(done.expense.normal, 20) == 200
    assert round(done.expense.closing, 20) == 290


def test_unloaded_movements_do_not_lower_the_closing() -> None:
    """Taking away the last movements of the card, as if its statement had not been loaded, with
    a household that spends what is usual: the closing stays at 300."""
    ideal = [
        *two_accounts(),
        *(row(f"2025-06-{d:02}", "-20", FOOD) for d in range(3, 22, 3)),
        *(row(f"2025-06-{d:02}", "-10", FOOD, account=CARD) for d in range(3, 22, 3)),
    ]
    until = date(2025, 6, 9)
    loaded = [r for r in ideal if r.account_id == 1 or r.on <= until]
    both = pace("2025-06-21", ideal, data_until={1: date(2025, 6, 21), CARD: date(2025, 6, 21)})
    one = pace("2025-06-21", loaded, data_until={1: date(2025, 6, 21), CARD: until})
    assert round(both.expense.closing, 20) == round(one.expense.closing, 20) == 300


# ---------------------------------------------------------------- nothing counts twice


def test_a_planned_item_replaces_the_series_it_names() -> None:
    """The rent is planned with 820: by its counterparty, by a link, by its category or because
    the forecast would propose to link it. It is never 800 + 820."""
    rows = household()
    rent = [r for r in rows if r.text_key == "rent"]
    for planned, links in (
        (item(1, "820", "2025-06-01", counterparty_key="rent"), {}),
        (item(1, "820", "2025-06-01", counterparty_key="cp rent"), {}),
        (item(1, "820", "2025-06-01"), {rent[-1].movement_id: (1, date(2025, 5, 1))}),
        (item(1, "820", "2025-06-01", category_id=RENT), {}),
        (item(1, "820", "2025-06-01", fixed=False), {}),
    ):
        found = estimate(book("2025-05-31", rows[:], items=[planned], item_links=links))
        assert (
            parts(found, "2025-07-01", HOUSING)[0]
            + (line_of(found, "2025-07-01", None).receipts if planned.category_id is None else 0)
            == 820 + 60
        )


def test_a_planned_item_known_by_its_category_replaces_its_history() -> None:
    """300 of food planned by hand: 300, not 600."""
    planned = item(1, "300", "2025-06-05", category_id=FOOD)
    found = estimate(book("2025-06-02", household(), items=[planned]))
    assert parts(found, "2025-07-01", FOOD) == [300, 0, 0]


def test_a_planned_charge_paid_with_its_link_is_not_expected_again() -> None:
    """The item of 820 was paid with 815 on the 3rd, linked: 815 and nothing more of it."""
    paid = row("2025-06-03", "-815", RENT, "another text")
    found = pace(
        "2025-06-15",
        [*household(), paid],
        items=[item(1, "820", "2025-06-01", counterparty_key="rent", category_id=RENT)],
        item_links={paid.movement_id: (1, date(2025, 6, 1))},
    )
    assert pace_line(found, HOUSING).closing == 815 + 60


def loans(months: int = 14, fee: str = "0") -> list[LoanCharge]:
    return [
        LoanCharge(
            (9, "installment", k), add_months(date(2025, 5, 10), k), D(400), D(100), D(fee), 1
        )
        for k in range(months)
    ]


def test_a_loan_counts_its_interest_and_its_principal_apart() -> None:
    """Payments of 500, 400 of them principal: the budget has 100 of expense and 400 apart, and
    the linked payment of this month is not expected again."""
    history = every_month("2025-02-01", 4, 5, "-300", FOOD)
    interest = row("2025-06-10", "-100", INTEREST, "bank")
    link = LoanPaid((9, "installment", 1), date(2025, 6, 10), date(2025, 6, 10), D(400))
    paid = {interest.movement_id: link}
    data = book("2025-06-15", [*history, interest], loans=loans(), loans_paid=paid)
    found = estimate(data)
    assert parts(found, "2025-07-01", INTEREST) == [100, 0, 0]
    assert found.principal(date(2025, 7, 1)) == 400
    assert found.total(date(2025, 7, 1), "expense") == 400
    now = month_pace(PaceInput(data, date(2025, 6, 1), data.today))
    assert (now.expense.spent, now.expense.closing) == (100, 100 + 150)
    assert (now.principal.spent, now.principal.budget, now.principal.closing) == (400, 400, 400)
    before = pace("2025-06-05", history, loans=loans())
    assert (before.principal.spent, before.principal.closing) == (0, 400)
    assert before.expense.closing == 100 + 300 * D(25) / 30


def test_the_payments_of_a_loan_not_linked_are_not_another_receipt() -> None:
    """Four charges of 500 with a text of their own, of the same account and day of the month:
    only the loan is expected. The one of June, not linked either, pays it."""
    charges = every_month("2025-02-01", 5, 10, "-500", HOUSING, "bank payment")
    found = estimate(book("2025-06-15", charges, loans=loans()))
    assert found.total(date(2025, 7, 1), "expense") == 100
    assert found.principal(date(2025, 7, 1)) == 400
    now = pace("2025-06-15", charges, loans=loans())
    assert (now.expense.spent, now.expense.closing) == (100, 100)
    assert (now.principal.spent, now.principal.closing) == (400, 400)
    assert now.assumed_loans == (charges[-1].movement_id,)
    assert not now.pending


def test_the_payment_of_the_month_counts_once_before_it_is_linked() -> None:
    """Every earlier payment is linked, so its text is not a series. The one of June, two days
    late and a few cents dearer, is interest and principal, as when it is linked."""
    past = row("2025-05-10", "-100", INTEREST, "bank")
    link = LoanPaid((9, "installment", 0), past.on, past.on, D(400))
    paid = {past.movement_id: link}
    new = row("2025-06-12", "-500.03", None, "bank")
    now = pace("2025-06-15", [past, new], loans=loans(), loans_paid=paid)
    assert (now.expense.spent, now.expense.closing) == (D("100.03"), D("100.03"))
    assert (now.principal.spent, now.principal.budget) == (400, 400)
    assert now.assumed_loans == (new.movement_id,)
    # another amount, another account or another date is not the payment
    for other in (
        row("2025-06-12", "-520", None, "bank"),
        row("2025-06-12", "-500", None, "bank", account=2),
        row("2025-06-25", "-500", None, "bank"),
    ):
        now = pace("2025-06-28", [past, other], loans=loans(), loans_paid=paid)
        assert not now.assumed_loans
        assert now.principal.spent == 0


def test_the_fee_of_a_loan_has_its_own_category() -> None:
    found = estimate(book("2025-06-15", [], loans=loans(fee="5")))
    assert parts(found, "2025-07-01", FEES) == [5, 0, 0]
    assert parts(found, "2025-07-01", INTEREST) == [100, 0, 0]


def test_what_does_not_come_back_is_spending_like_any_other() -> None:
    """The user answers that the August of 180 more does not repeat: 1380 / 12 = 115 usual. And
    that the insurance of 310 does not either: it is then a contingency, 310 / 12 a month."""
    rows = [
        *every_month("2024-06-01", 12, 10, "-100", LEISURE),
        *(row(f"2024-08-{d}", "-60", LEISURE) for d in (12, 13, 14)),
        row("2025-03-12", "-310", INSURANCE, "cover"),
    ]
    no = [
        SpecialAnswer(LEISURE, None, "expense", 8, D(180), False, date(2025, 6, 1)),
        SpecialAnswer(None, "cover", "expense", 3, D(310), False, date(2025, 6, 1)),
    ]
    found = estimate(book("2025-06-10", rows, specials=no))
    assert not found.possible
    assert parts(found, "2025-08-01", LEISURE) == [0, 115, 0]
    assert round(found.contingency, 20) == round(D(310) / 12, 20)


def test_what_the_user_says_is_not_recurring_is_usual_spending() -> None:
    data = book("2025-06-02", household())
    without = replace(data, not_recurring=frozenset({("expense", ("text", "light"), "EUR")}))
    assert parts(estimate(without), "2025-07-01", HOUSING) == [800, 60, 0]
    assert {s.key[1] for s in recurring_series(without)} == {"rent"}


# ---------------------------------------------------------------- accepted, and the total


def test_accepted_amounts_replace_the_proposed_ones_from_their_month() -> None:
    """250 for food from July and 280 from September; a contingency of 40 from July."""
    accepted = [
        AcceptedAmount("usual", FOOD, "expense", D(280), date(2025, 9, 1)),
        AcceptedAmount("usual", FOOD, "expense", D(250), date(2025, 7, 1)),
        AcceptedAmount("contingency", None, "expense", D(40), date(2025, 7, 1)),
    ]
    found = estimate(book("2025-06-02", household(), accepted=accepted))
    food = [line_of(found, f"2025-{m:02}-01", FOOD) for m in range(6, 10)]
    assert [(x.usual, x.accepted) for x in food] == [
        (300, False), (250, True), (250, True), (280, True),
    ]  # fmt: skip
    assert {x.usual_proposed for x in food} == {D(300)}
    assert [found.total(m, "expense") for m in found.months[:2]] == [1160, 800 + 60 + 250 + 40]


def test_old_movements_follow_the_category_they_are_under_today() -> None:
    """Food becomes a subcategory of leisure: its history is of leisure."""
    moved = {**CATEGORIES, FOOD: CategoryInfo(FOOD, LEISURE, "expense")}
    found = estimate(replace(book("2025-06-02", household()), categories=moved))
    assert parts(found, "2025-07-01", LEISURE) == [0, 300, 0]
    assert not [x for x in found.lines if x.category_id == FOOD]


def test_movements_without_a_category_have_their_line() -> None:
    rows = [*household(), *every_month("2025-02-01", 4, 7, "-40", None)]
    found = pace("2025-06-15", [*rows, row("2025-06-07", "-25", None)])
    line = pace_line(found, None)
    assert (line.budget, line.spent, line.closing) == (40, 25, 45)


# ---------------------------------------------------------------- the whole amount (16.3.14)


def decided(kind: Any, category: int, amount: str, since: str) -> AcceptedAmount:
    return AcceptedAmount(kind, category, "expense", D(amount), date.fromisoformat(since))


def insured() -> list[CountedRow]:
    """The household and an insurance of 240 each September, seen twice."""
    return [
        *household(),
        row("2023-09-12", "-240", INSURANCE, "insurer"),
        row("2024-09-12", "-240", INSURANCE, "insurer"),
    ]


def test_the_amount_of_a_category_has_its_bills_inside() -> None:
    """900 for the home from June, with 860 of rent and light: 40 are left for the rest."""
    found = estimate(
        book("2025-06-02", household(), accepted=[decided("total", HOUSING, "900", "2025-06-01")])
    )
    line = line_of(found, "2025-06-01", HOUSING)
    assert (line.receipts, line.monthly, line.usual) == (860, 860, 40)
    assert (line.budget, line.normal, line.total, line.extra) == (900, 900, 900, 0)
    assert (line.normal_proposed, line.accepted) == (860, True)


def test_an_amount_below_the_bills_does_not_make_them_cheaper() -> None:
    """500 for a home with 860 of bills: the budget is what the user wants, what is expected is
    what will be charged."""
    found = estimate(
        book("2025-06-02", household(), accepted=[decided("total", HOUSING, "500", "2025-06-01")])
    )
    line = line_of(found, "2025-06-01", HOUSING)
    assert (line.budget, line.total, line.usual) == (500, 860, 0)
    assert found.total(date(2025, 6, 1), "expense") == 860 + 300


def test_what_comes_once_a_year_is_on_top_of_the_normal_amount() -> None:
    found = estimate(
        book("2025-06-02", insured(), accepted=[decided("total", INSURANCE, "10", "2025-06-01")])
    )
    assert [line_of(found, f"2025-{m:02}-01", INSURANCE).budget for m in (8, 9, 10)] == [
        10, 250, 10,
    ]  # fmt: skip
    september = line_of(found, "2025-09-01", INSURANCE)
    assert (september.normal, september.extra, september.monthly) == (10, 240, 0)


def test_the_amount_of_one_month_changes_no_other() -> None:
    accepted = [
        decided("total", FOOD, "310", "2025-06-01"),
        decided("month", FOOD, "450", "2025-08-01"),
        decided("month", INSURANCE, "200", "2025-09-01"),  # less than the 240 that will come
    ]
    found = estimate(book("2025-06-02", insured(), accepted=accepted))
    assert [line_of(found, f"2025-{m:02}-01", FOOD).budget for m in (7, 8, 9)] == [310, 450, 310]
    assert [line_of(found, f"2025-{m:02}-01", FOOD).normal for m in (7, 8, 9)] == [310] * 3
    september = line_of(found, "2025-09-01", INSURANCE)
    assert (september.budget, september.total) == (200, 240)


@given(
    amount=st.decimals("0", "3000", places=2),
    alone=st.none() | st.decimals("0", "3000", places=2),
    category=st.sampled_from([FOOD, HOUSING, INSURANCE]),
)
@settings(max_examples=40, deadline=None)
def test_what_is_expected_is_never_less_than_what_has_a_date(
    amount: D, alone: D | None, category: int
) -> None:
    accepted = [AcceptedAmount("total", category, "expense", amount, date(2025, 6, 1))]
    if alone is not None:
        accepted.append(AcceptedAmount("month", category, "expense", alone, date(2025, 9, 1)))
    found = estimate(book("2025-06-02", insured(), accepted=accepted))
    for line in (x for x in found.lines if x.category_id == category):
        only = alone if line.month == date(2025, 9, 1) else None
        assert line.budget == (amount + line.extra if only is None else only)
        assert line.total == max(line.budget, line.receipts + line.special)


def test_a_trip_leaves_the_category_of_its_movements() -> None:
    """600 for a trip in June. Its tickets, bought in May, and a dinner of 90 are its own: food
    has only the other 170, and May does not have the tickets."""
    tickets = row("2025-05-12", "-310", FOOD)
    dinner = row("2025-06-07", "-90", FOOD)
    rows = [*household(), *(row(*x) for x in JUNE), tickets, dinner]
    trip = OneOff(1, date(2025, 6, 1), D(600), frozenset({tickets.movement_id, dinner.movement_id}))
    found = pace("2025-06-15", rows, one_offs=[trip])
    [seen] = found.one_offs
    assert (seen.spent, seen.closing, seen.amount) == (400, 600, 600)
    assert set(seen.movements) == trip.movements
    assert pace_line(found, FOOD).spent == 170
    assert found.expense.spent == 800 + 170 + 400
    without = estimate(book("2025-06-15", [r for r in rows if r not in (tickets, dinner)]))
    plan = estimate(book("2025-06-15", rows, one_offs=[trip]))
    assert plan.total(date(2025, 7, 1), "expense") == without.total(date(2025, 7, 1), "expense")
    assert plan.total(date(2025, 6, 1), "expense") == (
        without.total(date(2025, 6, 1), "expense") + 600
    )
    # what is spent beyond its amount is expected too, and once the month ends only what was
    more = pace("2025-06-15", rows, one_offs=[replace(trip, amount=D(350))])
    assert more.one_offs[0].closing == 400
    data = book("2025-06-15", rows, one_offs=[trip])
    ended = month_pace(PaceInput(data, date(2025, 6, 1), date(2025, 7, 3)))
    assert ended.one_offs[0].closing == 400


# ---------------------------------------------------------------- extraordinary income (1.1.2)


def test_marked_income_is_in_no_figure_of_the_month() -> None:
    """A salary of 2000 on the 28th and 5000 of an inheritance on 5 June, of the same payer or
    not. June still expects 2000: before the mark, 7000."""
    past = every_month("2025-01-01", 5, 28, "2000", SALARY, "job")
    for payer in ("job", "heir"):
        plain = row("2025-06-05", "5000", SALARY, payer)
        marked = replace(plain, extraordinary=True)
        found = pace("2025-06-10", [*past, marked])
        assert (found.income.spent, found.income.closing, found.income.budget) == (0, 2000, 2000)
        assert found.extra_income == 5000
        assert [x.movement_id for x in found.movements if x.extraordinary] == [marked.movement_id]
        assert [r.amount for r in found.pending] == [2000]  # it did not pay the salary
        # nor is it in any of the months to come
        year = estimate(book("2025-06-10", [*past, marked]))
        assert {year.total(x, "income") for x in year.months} == {D(2000)}
        later = estimate(book("2025-07-10", [*past, marked]))
        assert later.total(date(2025, 8, 1), "income") == 2000
    assert pace("2025-06-10", [*past, plain]).income.closing == 7000


def test_marked_income_that_was_planned_is_in_the_plan() -> None:
    past = every_month("2025-01-01", 5, 28, "2000", SALARY, "job")
    marked = row("2025-06-05", "5000", SALARY, "heir", extraordinary=True)
    planned = item(1, "5000", "2025-06-05", "none", direction="income", category_id=SALARY)
    found = pace(
        "2025-06-10", [*past, marked], items=[planned],
        item_links={marked.movement_id: (1, date(2025, 6, 5))},
    )  # fmt: skip
    assert (found.income.spent, found.income.closing, found.extra_income) == (5000, 7000, 0)


def test_a_salary_that_varies_is_not_its_highest_month_for_ever() -> None:
    """1500, 1900, 1600, 1850, none in November and 3400 with the extra pay of December: the
    middle one is 1850. With the last charge, 3400 every month."""
    amounts = {7: "1500", 8: "1900", 9: "1600", 10: "1850", 12: "3400"}
    rows = [row(date(2025, n, 28), amount, SALARY, "job") for n, amount in amounts.items()]
    found = estimate(book("2026-01-10", rows))
    assert {found.total(x, "income") for x in found.months} == {D(1850)}
