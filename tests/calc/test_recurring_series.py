"""What repeats (SPEC 16.3.3), each rule with a case that meets it and another, just short, that
does not. Invented data."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal as D
from random import Random
from typing import Any

import pytest

from app.core.calc.model import CountedRow
from app.core.calc.recurring import RecurringSeries, detect_series
from tests.calc.test_budget import INSURANCE, LEISURE, every_month, row

JUNE = date(2025, 6, 1)


def charges(*found: tuple[str, str], text: str = "x", category: int = LEISURE) -> list[CountedRow]:
    return [row(on, f"-{amount}", category, text) for on, amount in found]


def detect(rows: Sequence[CountedRow], month: date = JUNE, **kw: Any) -> list[RecurringSeries]:
    return detect_series(rows, month, yearly_categories=frozenset({INSURANCE}), **kw)


def one(rows: Sequence[CountedRow], month: date = JUNE, **kw: Any) -> RecurringSeries:
    [found] = detect(rows, month, **kw)
    return found


def test_monthly_needs_three_months_in_a_row_within_a_tenth() -> None:
    """The median of 100, 100 and 110 is 100 and 10 is within 10 %; 110.01 is not."""
    good = charges(("2025-03-05", "100"), ("2025-04-05", "100"), ("2025-05-05", "110"))
    found = one(good)
    assert (found.periodicity, found.variable, found.day, found.last_amount) == (
        "monthly", False, 5, 110,
    )  # fmt: skip
    assert not detect([*good[:2], *charges(("2025-05-05", "110.01"))])
    assert not detect(charges(("2025-02-05", "100"), ("2025-04-05", "100"), ("2025-05-05", "100")))


def test_a_shop_is_not_a_series() -> None:
    """Three purchases a month do not count, however alike they are."""
    days = ("03", "13", "23")
    assert not detect(charges(*((f"2025-0{m}-{d}", "20") for m in (3, 4, 5) for d in days)))


def test_two_charges_a_month_are_two_receipts() -> None:
    rows = charges(*((f"2025-0{m}-{d}", "35") for m in (3, 4, 5) for d in ("04", "05")))
    found = one(rows)
    assert (found.per_period, found.per_year) == (2, 24)
    assert len(found.dues(JUNE, date(2025, 6, 30))) == 2


def test_variable_needs_four_of_six_months_within_ten_days() -> None:
    """60, 90, 40 and 75 on days 5 to 15: a bill. On day 16 the margin is 11; with only three
    months, there is no rule."""
    good = [("2024-12-05", "60"), ("2025-01-08", "90"), ("2025-03-15", "40"), ("2025-05-10", "75")]
    found = one(charges(*good))
    assert (found.periodicity, found.variable, found.last_amount) == ("monthly", True, 75)
    assert not detect(charges(*good[:2], ("2025-03-16", "40"), good[3]))
    assert not detect(charges(*good[1:]))


def test_quarterly_needs_three_charges_three_months_apart() -> None:
    good = [("2024-11-20", "80"), ("2025-02-20", "95"), ("2025-05-20", "80")]
    found = one(charges(*good))
    assert (found.periodicity, found.per_year) == ("quarterly", 4)
    assert found.dues(JUNE, date(2026, 5, 31)) == [
        date(2025, 8, 20), date(2025, 11, 20), date(2026, 2, 20), date(2026, 5, 20),
    ]  # fmt: skip
    assert not detect(charges(*good[1:]))
    assert not detect(charges(good[0], ("2025-03-20", "95"), good[2]))


def test_yearly_needs_two_charges_twelve_months_apart_within_fifteen_days() -> None:
    """From 10 March to 25 March of the next year there are 15 days of margin; to the 26th, 16."""
    found = one(charges(("2024-03-10", "300"), ("2025-03-25", "320")))
    assert (found.periodicity, found.per_year, found.last_amount) == ("yearly", 1, 320)
    assert not detect(charges(("2024-03-10", "300"), ("2025-03-26", "320")))
    # the same payee in more than two months of the year is a shop
    busy = [(f"2024-{m:02}-03", "15") for m in (7, 9, 12)]
    assert not detect(charges(("2024-03-10", "300"), *busy, ("2025-03-12", "300")))


def test_a_single_charge_is_only_a_possible_yearly_one() -> None:
    [found] = detect(charges(("2025-03-10", "50"), category=INSURANCE))
    assert (found.periodicity, found.possible) == ("yearly", True)
    assert not detect(charges(("2025-03-10", "49.99"), category=INSURANCE))
    assert not detect(charges(("2025-03-10", "300"), category=LEISURE))


@pytest.mark.parametrize(
    ("rows", "last", "first"),
    [
        (every_month("2025-01-01", 3, 5, "-30", LEISURE, "x"), "2025-04-19", "2025-04-20"),
        (
            charges(("2024-09-05", "30"), ("2024-12-05", "30"), ("2025-03-05", "30")),
            "2025-07-19",
            "2025-07-20",
        ),
        (charges(("2024-03-05", "30"), ("2025-03-05", "30")), "2026-09-04", "2026-09-05"),
    ],
    ids=["monthly", "quarterly", "yearly"],
)
def test_alive_for_a_period_and_a_half(rows: list[CountedRow], last: str, first: str) -> None:
    found = one(rows, date(2025, 4, 1))
    assert found.alive(date.fromisoformat(last))
    assert not found.alive(date.fromisoformat(first))
    # if its account has nothing loaded since the last charge, nothing says that it ended
    old = one(rows, date(2025, 4, 1), data_until={1: rows[-1].on})
    assert old.alive(date(2027, 1, 1))


def test_price_change_needs_the_price_before_twice() -> None:
    """9.99 three times and 10.99: from 9.99 to 10.99 in May. After 9.99, 10.49 and 10.99 there is
    no price to compare with. A rise of more than 10 % is still the same series."""
    rows = [
        *every_month("2025-02-01", 3, 5, "-9.99", LEISURE, "x"),
        *charges(("2025-05-05", "10.99")),
    ]
    change = one(rows).price_change
    assert change is not None
    assert (change.before, change.after, change.on) == (D("9.99"), D("10.99"), date(2025, 5, 5))
    moving = charges(("2025-03-05", "9.99"), ("2025-04-05", "10.49"), ("2025-05-05", "10.99"))
    assert one(moving).price_change is None
    jump = [*every_month("2025-01-01", 4, 5, "-10", LEISURE, "x"), *charges(("2025-05-05", "14"))]
    change = one(jump).price_change
    assert change is not None
    assert (change.before, change.after) == (10, 14)


def test_charges_near_the_end_of_the_month_belong_to_their_date() -> None:
    """Due on the 1st; that of March came on 28 February. February has one and March has one."""
    on = ("2025-01-01", "2025-02-01", "2025-02-28", "2025-04-01", "2025-05-02")
    found = one(charges(*((x, "700") for x in on)))
    assert [c.month.month for c in found.charges] == [1, 2, 3, 4, 5]


def test_the_current_month_only_gives_the_last_charge() -> None:
    """Two months and a third one of June: not yet a series in June, it is in July. With three
    before, the charge of June is the last one."""
    rows = every_month("2025-04-01", 3, 5, "-30", LEISURE, "x")
    assert not detect(rows)
    assert detect(rows, date(2025, 7, 1))
    more = [*every_month("2025-03-01", 3, 5, "-30", LEISURE, "x"), *charges(("2025-06-05", "33"))]
    assert one(more).last_amount == 33


def test_texts_of_a_group_are_one_series_in_each_currency_and_a_refund_is_none() -> None:
    rows = [
        *charges(("2025-03-05", "30"), ("2025-05-05", "30")),
        *charges(("2025-04-05", "30"), text="y"),
        row("2025-05-09", "30", LEISURE, "x"),
    ]
    assert not detect(rows)
    found = one(rows, groups={"x": "both", "y": "both"})
    assert found.key == ("group", "both")
    assert len(found.charges) == 3


def test_next_date_is_after_what_the_last_charge_paid() -> None:
    """The charge of June came three days early, on the 2nd: the next one is that of July."""
    rows = [*every_month("2025-03-01", 3, 5, "-30", LEISURE, "x"), *charges(("2025-06-02", "30"))]
    assert one(rows).next_due(date(2025, 6, 3)) == date(2025, 7, 5)
    assert one(rows[:3]).next_due(date(2025, 6, 3)) == date(2025, 6, 5)
    # a few days late it is still the next one, and after ten it is not expected any more
    assert one(rows[:3]).next_due(date(2025, 6, 12)) == date(2025, 6, 5)
    assert one(rows[:3]).next_due(date(2025, 6, 18)) == date(2025, 7, 5)


def test_the_order_of_the_rows_does_not_matter() -> None:
    rows = [
        *every_month("2024-06-01", 12, 5, "-30", LEISURE, "a"),
        *every_month("2024-06-01", 12, 31, "-45", LEISURE, "b"),
        *charges(("2024-03-10", "300"), ("2025-03-12", "310"), category=INSURANCE),
    ]
    shuffled = list(rows)
    Random(1).shuffle(shuffled)
    assert detect(rows) == detect(shuffled)
