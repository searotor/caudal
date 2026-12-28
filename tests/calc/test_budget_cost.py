"""Cost of the budget with the files that would hurt it most (THREAT_MODEL SUB-D9): it is worked out
in the web process, when a screen is opened."""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal as D
from typing import Any

import pytest

from app.core.calc.budget import PaceInput, estimate, month_pace, recurring_series
from app.core.calc.observations import ObservationInput, Spend, observe
from tests.calc.test_budget import FOOD, LEISURE, book, item, row

pytestmark = pytest.mark.slow
SLACK = float(os.environ.get("CAUDAL_PERF_SLACK", "1"))


def _seconds(work: Callable[[], Any]) -> float:
    start = time.process_time()
    work()
    return time.process_time() - start


def _all(data: Any) -> None:
    estimate(data)
    recurring_series(data)
    month_pace(PaceInput(data, date(2025, 6, 1), data.today))


def test_a_hundred_thousand_charges_of_one_text_in_two_months() -> None:
    days = [date(2024, 5, 1), date(2025, 5, 1)]
    rows = [row(days[n % 2] + timedelta(days=n % 28), "-5", FOOD, "same") for n in range(100_000)]
    assert _seconds(lambda: _all(book("2025-06-15", rows))) < 20 * SLACK


def test_a_hundred_thousand_equal_charges_of_a_payee_in_a_month() -> None:
    def spend(ident: int, on: date) -> Spend:
        return Spend(
            movement_id=ident, on=on, month=on.replace(day=1), amount=D(5), value=D(5),
            category_id=FOOD, payee="same", currency="EUR",
        )  # fmt: skip

    spends = [spend(k, date(2025, k, 3)) for k in range(1, 6)]
    spends += [spend(n + 10, date(2025, 6, 1 + n % 28)) for n in range(100_000)]
    data = ObservationInput(date(2025, 6, 1), spends)
    assert _seconds(lambda: observe(data)) < 5 * SLACK


@pytest.mark.parametrize("alike", [False, True])
def test_thousands_of_payers_and_every_planned_item_there_can_be(alike: bool) -> None:
    amounts = 1 if alike else 400
    rows = [
        row(date(2025, 6 - k, 1 + n % 28), str(-20 - n % amounts), LEISURE, f"payer {n}")
        for n in range(5000)
        for k in (1, 2, 3)
    ]
    items = [
        item(
            n,
            "20" if alike else str(20 + n),
            f"2025-06-{1 + n % 28:02d}",
            "none" if n % 2 else "monthly",
        )
        for n in range(500)
    ]
    assert _seconds(lambda: _all(book("2025-06-15", rows, items=items))) < 20 * SLACK


@pytest.mark.parametrize("first", ["2025-06-15", "2025-09-15"])
def test_every_planned_item_with_payers_of_many_charges(first: str) -> None:
    """500 items of one payer with 50,000 charges in the month; and of 5,000 shops, later."""
    later = first > "2025-07"
    rows = [
        row(date(2025, 5 if later else 6, 1 + n % 14), "-20", FOOD, f"p{n % 5000 if later else 0}")
        for n in range(50_000)
    ]
    items = [
        item(n, str(20 + n), first, category_id=FOOD, counterparty_key=f"p{n if later else 0}")
        for n in range(500)
    ]
    data = book("2025-06-15", rows, items=items)
    assert _seconds(lambda: _all(data)) < 15 * SLACK
    found = month_pace(PaceInput(data, date(2025, 6, 1), data.today))
    assert later or found.truncated


def test_items_that_say_what_they_replace_do_not_look_at_every_payer() -> None:
    rows = [
        row(date(2025, 6 - k, 1 + n % 28), "-20", LEISURE, f"payer {n}")
        for n in range(5000)
        for k in (1, 2, 3)
    ]
    items = [item(n, "20", "2025-06-15", any_payer=True) for n in range(500)]
    data = book("2025-06-15", rows, items=items)
    assert _seconds(lambda: _all(data)) < 15 * SLACK
    assert month_pace(PaceInput(data, date(2025, 6, 1), data.today)).truncated


def test_it_says_that_there_was_too_much_alike() -> None:
    """Three items of 50 and 70,000 charges of 50: they are not all looked at, and it says so."""
    items = [item(k, "50", f"2025-06-0{k}", "none") for k in (1, 2, 3)]
    for n, truncated in ((1000, False), (70_000, True)):
        rows = [row(date(2025, 6, 1 + k % 5), "-50", FOOD) for k in range(n)]
        data = book("2025-06-15", rows, items=items)
        assert month_pace(PaceInput(data, date(2025, 6, 1), data.today)).truncated is truncated
