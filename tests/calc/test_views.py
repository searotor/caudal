"""SPEC 5.12 hand examples and the conditions and properties of 5.8 (invented data)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal as D
from typing import Any

from hypothesis import given, settings
from hypothesis import strategies as st

from app.core.calc import Calculator
from app.core.calc.cashflow import planned_occurrences
from app.core.calc.forecast import covered_movements, unplanned_average
from app.core.calc.planned_links import OccurrenceRef, find_planned_links, link_relation
from app.core.calc.reports import ReportCalculator, ReportFilter, value_by_group
from app.core.types import MovementType
from tests.calc.helpers import LedgerBuilder
from tests.calc.test_forecast import (
    CATS,
    KEY,
    LINK_ITEMS,
    LINK_OCCURRENCES,
    LINK_ROWS,
    RENT,
    UTILITIES,
    item,
    recurring_rows,
    row,
)


def test_net_worth_by_group_example() -> None:
    book = LedgerBuilder()
    book.account(1)
    book.account(2, type="credit_card")
    book.account(3, type="fund_account", cash=False)
    book.instrument(10)
    book.instrument(11)
    book.instruments[11] = replace(book.instruments[11], kind="etf")
    book.move(1, MovementType.CONTRIBUTION, "2025-03-01", "3000")
    book.move(2, MovementType.WITHDRAWAL, "2025-03-02", "-120")
    book.move(3, MovementType.BUY, "2025-03-03", "-10000", instrument=10, units="100")
    book.move(3, MovementType.BUY, "2025-03-03", "-2500", instrument=11, units="25")
    book.price(10, "2025-03-31", "100")
    book.price(11, "2025-03-31", "100")
    calc = Calculator(book.build())
    on = date(2025, 3, 31)
    by_kind = value_by_group(calc, on, "kind")
    assert dict(by_kind) == {"cash": D(2880), "fund": D(10000), "etf": D(2500)}
    by_class = value_by_group(calc, on, "asset_class")
    assert dict(by_class) == {"cash": D(2880), "equity": D(12500)}
    assert sum(by_kind.values()) == sum(by_class.values()) == D(15380)


def test_fixed_and_variable_example() -> None:
    rows = recurring_rows()
    calc = ReportCalculator(rows, CATS, date(2023, 6, 1))
    march = ReportFilter(date(2025, 3, 1), date(2025, 3, 31), {1: D(1)}, None, True)
    [p] = calc.fixed_variable(march, date(2025, 3, 1), 1, linked_recurring=frozenset())
    assert (p.fixed, p.variable, p.total) == (D("103.99"), D(810), D("913.99"))
    [linked] = [r.movement_id for r in rows if r.cp_key == KEY["insure"] and r.on.year == 2025]
    [p] = calc.fixed_variable(march, date(2025, 3, 1), 1, linked_recurring={linked})
    assert (p.fixed, p.variable) == (D("418.99"), D(495))


def test_each_condition_of_a_link() -> None:
    fixed = item(1, "expense", "800", "2025-03-01", account=1, category=RENT, cp=KEY["acme"])
    due = date(2025, 3, 10)

    def ok(p: Any, on: str = "2025-03-10", amount: str = "-800", **kw: Any) -> bool:
        kw.setdefault("account", 1)
        return link_relation(p, due, row(1, on, amount, **kw), CATS) is not None

    assert ok(fixed)
    assert not ok(fixed, amount="800")  # 1: sign
    assert not ok(replace(fixed, currency="USD"))  # 2: currency
    assert not ok(fixed, account=2)  # 2: account
    assert ok(fixed, "2025-03-17")  # 3: seven days
    assert not ok(fixed, "2025-03-18")
    assert ok(fixed, amount="-808")  # 4: 1 %
    assert not ok(fixed, amount="-808.01")
    assert not ok(fixed, category=UTILITIES)  # 5: category
    assert not ok(fixed, cp=KEY["gym"])  # 5: counterparty
    assert ok(fixed, category=RENT, cp=KEY["acme"])
    ranged = item(2, "expense", "100", "2025-03-01", variable=True, low="80", high="130")
    assert ok(ranged, amount="-80")
    assert ok(ranged, amount="-130")
    assert not ok(ranged, amount="-130.01")
    open_item = item(3, "expense", "100", "2025-03-01", variable=True)
    assert ok(open_item, amount="-110")
    assert not ok(open_item, amount="-110.01")
    assert not ok(replace(fixed, tracked_from=date(2025, 3, 11)))


@settings(max_examples=200, deadline=None)
@given(order=st.randoms(use_true_random=False))
def test_links_do_not_depend_on_the_order(order: Any) -> None:
    rows, occurrences = list(LINK_ROWS), list(LINK_OCCURRENCES)
    order.shuffle(rows)
    order.shuffle(occurrences)
    a = find_planned_links(LINK_ITEMS, LINK_OCCURRENCES, LINK_ROWS, CATS)
    b = find_planned_links(LINK_ITEMS, occurrences, rows, CATS)
    assert set(a.proposals) == set(b.proposals)
    assert {x.occurrence: x.candidates for x in a.ambiguous} == {
        x.occurrence: x.candidates for x in b.ambiguous
    }
    assert OccurrenceRef(1, date(2025, 3, 1)) in {p.occurrence for p in b.proposals}


@settings(max_examples=1000, deadline=None)
@given(
    data=st.lists(
        st.tuples(
            st.integers(0, 360),
            st.sampled_from([None, RENT, UTILITIES]),
            st.sampled_from(["-10", "-35", "25"]),  # 25 in a category is a refund
        ),
        max_size=30,
    )
)
def test_planned_items_never_add_to_the_unplanned_average(
    data: list[tuple[int, int | None, str]],
) -> None:
    rows = [
        row(n, (date(2024, 4, 1) + timedelta(days=d)).isoformat(), a, category=c)
        for n, (d, c, a) in enumerate(data, 1)
    ]
    planned = item(1, "expense", "10", "2025-04-01", category=RENT)
    today, first = date(2025, 4, 1), date(2024, 4, 1)

    def mean(items: list[Any], linked: dict[int, int]) -> D:
        covered = covered_movements(rows, items, linked, CATS, today, horizon_months=3)
        avg = unplanned_average(rows, covered, today, first)
        assert avg is not None
        return avg.expense

    base = mean([], {})
    # The claim holds when the category, net of refunds, costs something in the window.
    if sum((r.value for r in rows if r.category_id == RENT and r.on < today), D(0)) >= 0:
        assert mean([planned], {}) <= base
    assert mean([replace(planned, active=False)], {}) == base
    paid = [r for r in rows if r.side == "expense" and r.value > 0 and r.on < today]
    if paid:
        other = item(2, "expense", "10", "2025-04-01")
        removed = base - mean([other], {paid[0].movement_id: 2})
        assert round(removed, 20) == round(paid[0].value / D(12), 20)


@settings(max_examples=1000, deadline=None)
@given(
    first=st.dates(date(2000, 1, 1), date(2030, 12, 31)),
    step=st.sampled_from([("monthly", 1), ("quarterly", 3), ("semiannual", 6), ("yearly", 12)]),
    span=st.integers(0, 1500),
)
def test_old_recurrences_give_the_same_dates(first: date, step: tuple[str, int], span: int) -> None:
    """The rule of 0.1.0.dev2: add_months from `first_due`, clamped to the month end."""
    name, months = step
    end = first + timedelta(days=span)
    expected = []
    for k in range(200):
        year, month = divmod(first.year * 12 + first.month - 1 + k * months, 12)
        following = date(year + (month == 11), (month + 1) % 12 + 1, 1)
        day = min(first.day, (following - timedelta(days=1)).day)
        due = date(year, month + 1, day)
        if due > end:
            break
        expected.append(due)
    planned = item(1, "expense", "1", first.isoformat(), name)
    assert planned_occurrences(planned, first, end) == expected
