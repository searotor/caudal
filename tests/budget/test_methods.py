"""The budget over the invented households of `demo/` (SPEC 16.3, criteria 3.b, 3.c, 3.e, 3.f).
`python -m tests.budget.methods` prints the whole table, with 300 of them."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest

from app.core.calc.budget import PaceInput, estimate, month_pace
from app.core.calc.cashflow import add_months, month_start
from tests.budget.methods import ANSWERED, CHOSEN, book, compare, households

VARIABLE = ("purchase", "special", "extraordinary")
ZERO = Decimal(0)


@pytest.fixture(scope="module")
def homes() -> list[Any]:
    return list(households().sample(50, 42))


@pytest.mark.parametrize("kinds", [VARIABLE, None], ids=["variable", "everything"])
def test_the_chosen_method_is_not_worse_than_the_plain_mean(
    homes: list[Any], kinds: tuple[str, ...] | None
) -> None:
    scores = compare(homes, kinds=kinds, months=6)
    mean = scores["mean of 12 months"]
    assert scores[CHOSEN].by_category <= mean.by_category
    assert scores[ANSWERED].by_category <= mean.by_category


def test_the_lines_add_up_to_the_total(homes: list[Any]) -> None:
    for home in homes:
        data = book(home).data
        plan = estimate(data)
        for month in plan.months:
            expense = [x.total for x in plan.lines if (x.month, x.direction) == (month, "expense")]
            assert round(sum(expense, plan.contingency) - plan.total(month, "expense"), 20) == 0
        day = data.today.replace(day=12)
        rows = [r for r in data.rows if r.on <= day]
        found = month_pace(PaceInput(replace(data, today=day), month_start(day), day))
        for total, side, extra in (
            (found.income, "income", ()),
            (found.expense, "expense", (found.contingency,)),
        ):
            lines = [*(x for x in found.lines if x.direction == side), *extra]
            for name in ("spent", "budget", "normal", "closing"):
                parts = sum((getattr(x, name) for x in lines), ZERO)
                assert round(parts - getattr(total, name), 20) == 0
        # every movement of the month is in one line, and in no other month
        assert max(Counter(x.movement_id for x in found.movements).values(), default=1) == 1
        assert found.expense.spent == sum(
            (x.value for x in found.movements if x.direction == "expense"), ZERO
        )
        own = {r.movement_id for r in rows if month_start(r.on) == month_start(day)}
        moved = own ^ {x.movement_id for x in found.movements}
        assert all(
            abs((r.on - month_start(day)).days) <= 10 for r in rows if r.movement_id in moved
        )


def test_an_estimated_year_spends_what_the_last_one_did() -> None:
    """With two whole years nothing is lost or counted twice: the receipts, the usual, the special
    months and the contingency of the next 12 months are what was spent in the last 12, but for
    the prices that changed and the special months, which are the mean of two years."""
    said = spent = ZERO
    for seed in range(40):
        home = households().household(seed, 30)
        data = book(home).data
        plan = estimate(data)
        assert not [x for x in plan.possible if x.group_key is None]
        said += sum((plan.total(x, "expense") for x in plan.months), ZERO)
        first = add_months(plan.months[0], -12)
        spent += sum(
            (r.value for r in data.rows if r.side == "expense" and first <= r.on < plan.months[0]),
            ZERO,
        )
    assert abs(said / spent - 1) < Decimal("0.01")


def test_an_account_that_was_not_loaded_never_lowers_the_closing() -> None:
    """The last ten days of the card are taken away. Knowing that they are missing, the closing is
    higher than taking the card as loaded, and by now less is usual."""
    seen = 0
    for seed in range(20):
        home = households().household(seed, 8, accounts=2, stale=False)
        data = book(home).data
        until = data.today - timedelta(days=10)
        rows = [r for r in data.rows if r.account_id == 1 or r.on <= until]
        missing = replace(data, rows=rows, data_until={1: data.today, 2: until})
        unaware = replace(missing, data_until={1: data.today, 2: data.today})
        month = month_start(data.today)
        known = month_pace(PaceInput(missing, month, data.today))
        naive = month_pace(PaceInput(unaware, month, data.today))
        assert known.expense.closing >= naive.expense.closing
        assert known.expense.normal <= naive.expense.normal
        seen += known.expense.closing > naive.expense.closing
    assert seen > 10
