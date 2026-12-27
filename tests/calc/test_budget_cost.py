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


def test_thousands_of_payers_and_every_planned_item_there_can_be() -> None:
    rows = [
        row(date(2025, 6 - k, 1 + n % 28), str(-20 - n % 400), LEISURE, f"payer {n}")
        for n in range(5000)
        for k in (1, 2, 3)
    ]
    items = [
        item(n, str(20 + n), f"2025-06-{1 + n % 28:02d}", "none" if n % 2 else "monthly")
        for n in range(500)
    ]
    assert _seconds(lambda: _all(book("2025-06-15", rows, items=items))) < 20 * SLACK
