"""The six observations (SPEC 16.3.7): for each, a case that shows it and one just below that
does not (criterion 3.i). The month looked at is April 2025 and every amount is invented."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal as D
from itertools import count

import pytest

from app.core.calc.cashflow import add_months
from app.core.calc.observations import (
    Closing,
    Observation,
    ObservationInput,
    Rise,
    Spend,
    observe,
    shown,
)

APRIL = date(2025, 4, 1)
FIRST = date(2024, 4, 1)  # twelve complete months before April
_ids = count(1)


def spend(
    on: date,
    value: str,
    *,
    category: int | None = 1,
    payee: str | None = None,
    extraordinary: bool = False,
    fee: bool = False,
    month: date | None = None,
) -> Spend:
    return Spend(
        next(_ids), on, month or on.replace(day=1), category, D(value), abs(D(value)), "EUR",
        payee, extraordinary, fee,
    )  # fmt: skip


def back(k: int, day: int = 5) -> date:
    """That day, `k` months before April."""
    return add_months(APRIL, -k).replace(day=day)


def found(
    spends: Sequence[Spend],
    kind: str,
    *,
    first: date | None = FIRST,
    closings: Sequence[Closing] = (),
    rises: Sequence[Rise] = (),
) -> list[Observation]:
    data = ObservationInput(APRIL, spends, first, closings, rises)
    return [x for x in observe(data) if x.kind == kind]


# --------------------------------------------------------------------- a category that grows


def growth(before: str, after: str) -> list[Spend]:
    """`before` in each of the nine older months and `after` in each of the last three."""
    return [spend(back(k), after if k <= 3 else before) for k in range(1, 13)]


def test_a_category_grows() -> None:
    """160 before and 215 now: 55 a month, 34 %, 660 more a year."""
    [x] = found(growth("160", "215"), "growth")
    assert (x.category_id, x.before, x.after, x.figure) == (1, D(160), D(215), D(660))


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("100", "120"),  # more than 15 % but exactly 20 a month
        ("200", "230"),  # 30 a month but exactly 15 %
    ],
)
def test_a_growth_just_below(before: str, after: str) -> None:
    assert found(growth(before, after), "growth") == []


def test_just_above_both_limits() -> None:
    assert found(growth("100", "120.01"), "growth")
    assert found(growth("200", "230.01"), "growth")


def test_growth_needs_twelve_months_and_leaves_the_extraordinary_out() -> None:
    assert found(growth("160", "215"), "growth", first=date(2024, 5, 1)) == []
    repair = [spend(back(1, 9), "900", extraordinary=True)]
    assert found(growth("160", "160") + repair, "growth") == []


# --------------------------------------------------------------------- a month that will overrun


def months_of(totals: Sequence[str]) -> list[Spend]:
    return [spend(back(k), value) for k, value in enumerate(totals, start=1)]


def test_a_month_that_will_go_over() -> None:
    """Budget 640, it would end at 691: more than 8 of the 10 months before (two ended higher)."""
    history = months_of(["700", "695"] + ["600"] * 8)
    [x] = found(history, "overrun", closings=[Closing(1, D(691), D(640))])
    assert (x.category_id, x.total, x.figure, x.subject) == (1, D(691), D(51), "1202504")


@pytest.mark.parametrize(
    ("totals", "closing"),
    [
        (["700", "695", "692"] + ["600"] * 7, "691"),  # only 7 of 10 ended lower
        (["600"] * 9, "691"),  # nine months are not enough
        (["600"] * 10, "640"),  # exactly the budget
    ],
)
def test_an_overrun_just_below(totals: list[str], closing: str) -> None:
    first = add_months(APRIL, -len(totals))
    closings = [Closing(1, D(closing), D(640))]
    assert found(months_of(totals), "overrun", first=first, closings=closings) == []


# --------------------------------------------------------------------- a dearer subscription


def rise(before: str, after: str) -> Rise:
    return Rise("a" * 64, D(before), D(after), date(2025, 1, 3), 12, "EUR", D(1), "music")


def test_a_subscription_is_dearer() -> None:
    [x] = found([], "price_rise", rises=[rise("9.99", "10.99")])
    assert (x.before, x.after, x.total, x.figure) == (D("9.99"), D("10.99"), D(12), D(12))


@pytest.mark.parametrize("after", ["9.99", "8.99"])
def test_the_same_price_or_a_lower_one_is_no_rise(after: str) -> None:
    assert found([], "price_rise", rises=[rise("9.99", after)]) == []


def test_a_rise_in_another_currency_is_ordered_in_the_base_one() -> None:
    other = Rise("b" * 64, D(10), D(11), date(2025, 1, 3), 12, "USD", D("0.5"))
    [x] = found([], "price_rise", rises=[other])
    assert (x.total, x.figure, x.currency) == (D(12), D(6), "USD")


# --------------------------------------------------------------------- a possible double charge


def gym(*days: int) -> list[Spend]:
    monthly = [spend(back(k), "35", payee="gym") for k in range(1, 7)]
    return monthly + [spend(date(2025, 4, d), "35", payee="gym") for d in days]


def test_two_equal_charges_two_days_apart() -> None:
    [x] = found(gym(3, 5), "double_charge")
    assert (x.after, x.days, x.since, x.figure) == (D(35), 2, date(2025, 4, 3), D(35))
    assert found(gym(3, 6), "double_charge")  # three days
    assert found(gym(3, 3), "double_charge")[0].days == 0


def test_four_days_apart_or_another_amount_is_not_double() -> None:
    assert found(gym(3, 7), "double_charge") == []
    other = [*gym(3), spend(date(2025, 4, 4), "35.01", payee="gym")]
    assert found(other, "double_charge") == []


def test_not_where_one_buys_often() -> None:
    """Two equal purchases in a shop with several charges a month."""
    shop = [
        spend(back(k, day), value, payee="shop")
        for k in range(1, 7)
        for day, value in ((5, "21"), (19, "43"))
    ]
    twice = [spend(date(2025, 4, d), "12", payee="shop") for d in (3, 4)]
    assert found(shop + twice, "double_charge") == []


def test_the_habit_is_eight_months_in_ten_with_one_charge() -> None:
    def history(doubled: int) -> list[Spend]:
        out = [spend(back(k), "35", payee="gym") for k in range(1, 11)]
        return out + [spend(back(k, 20), "50", payee="gym") for k in range(1, doubled + 1)]

    pair = [spend(date(2025, 4, d), "35", payee="gym") for d in (3, 4)]
    assert found(history(2) + pair, "double_charge")
    assert found(history(3) + pair, "double_charge") == []


def test_without_a_habit_nothing_is_said() -> None:
    once = [spend(back(1), "35", payee="gym")]
    pair = [spend(date(2025, 4, d), "35", payee="gym") for d in (3, 4)]
    assert found(once + pair, "double_charge") == []


# --------------------------------------------------------------------- small purchases


def small(*values: str, rest: str) -> list[Spend]:
    return [spend(date(2025, 4, 2), v) for v in values] + [spend(date(2025, 4, 3), rest)]


def test_small_purchases_over_five_percent() -> None:
    """3 x 2 = 6 of 106: 5.7 %."""
    [x] = found(small("2", "2", "2", rest="100"), "small_purchases")
    assert (x.count, x.figure) == (3, D(6))


def test_small_purchases_just_below() -> None:
    assert found(small("5", rest="95"), "small_purchases") == []  # exactly 5 %
    assert found(small("10", "10", rest="100"), "small_purchases") == []  # 10 is not under 10
    assert found(small("5.01", rest="95"), "small_purchases")


def test_a_fee_of_the_bank_is_not_a_purchase() -> None:
    fee = spend(date(2025, 4, 2), "6", fee=True)
    assert found([fee, spend(date(2025, 4, 3), "100")], "small_purchases") == []


# --------------------------------------------------------------------- bank fees


def test_one_fee_in_the_month_says_the_total_of_the_year() -> None:
    fees = [
        spend(date(2024, 12, 1), "90", fee=True),
        spend(date(2025, 1, 2), "20", fee=True),
        spend(date(2025, 2, 2), "20", fee=True),
        spend(date(2025, 4, 2), "6", fee=True),
    ]
    [x] = found(fees, "bank_fees")
    assert (x.figure, x.subject) == (D(46), "2025")
    assert found(fees[:-1], "bank_fees") == []


def test_a_refunded_fee_alone_is_nothing() -> None:
    assert found([spend(date(2025, 4, 2), "-6", fee=True)], "bank_fees") == []


# --------------------------------------------------------------------- order and dismissals


def test_the_five_with_more_money_and_what_was_dismissed() -> None:
    rises = [
        Rise(str(n) * 64, D(10), D(10 + n), date(2025, 1, 3), 1, "EUR", D(1)) for n in range(1, 7)
    ]
    data = observe(ObservationInput(APRIL, [], FIRST, rises=rises))
    assert [x.figure for x in shown(data, {})] == [D(n) for n in (6, 5, 4, 3, 2)]
    six = ("price_rise", "6" * 64)
    assert [x.figure for x in shown(data, {six: D(6)}, limit=2)] == [D(5), D(4)]
    # it comes back only when it is more than 10 % worse: 6 > 5.45 x 1.1 = 5.995
    assert shown(data, {six: D("5.45")})[0].figure == D(6)
    assert shown(data, {six: D("5.46")})[0].figure == D(5)
