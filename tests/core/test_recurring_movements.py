"""Which movements of the history repeat (category suggestions). Invented data."""

from __future__ import annotations

from collections.abc import Hashable
from datetime import date, timedelta
from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from app.core.calc.recurring import recurring_movements

Entry = tuple[int, Hashable, date, Decimal]


def _monthly(start: int, group: str, amount: str, n: int = 6) -> list[Entry]:
    return [(start + i, group, date(2024, i + 1, 3), Decimal(amount)) for i in range(n)]


def test_a_monthly_charge_is_found_among_one_off_ones_of_the_same_payee() -> None:
    fixed = _monthly(1, "a", "-400")
    other: list[Entry] = [
        (100, "a", date(2024, 2, 9), Decimal("-20")),
        (101, "a", date(2024, 2, 19), Decimal("-35")),
        (102, "a", date(2024, 5, 7), Decimal("-90")),
    ]
    found = recurring_movements(fixed + other)
    assert found == {i: "monthly" for i in range(1, 7)}


def test_it_stays_recurrent_after_it_ends_and_amounts_may_vary_a_little() -> None:
    old = [(i, "g", date(2019, i + 1, 28), Decimal(-30 - i % 2)) for i in range(5)]
    assert set(recurring_movements(old)) == {0, 1, 2, 3, 4}


def test_quarterly_and_yearly() -> None:
    quarterly: list[Entry] = [(i, "q", date(2024, 1 + 3 * i, 10), Decimal("-75")) for i in range(4)]
    yearly: list[Entry] = [(10 + i, "y", date(2022 + i, 6, 1), Decimal("-120")) for i in range(3)]
    found = recurring_movements(quarterly + yearly)
    assert {found[i] for i in range(4)} == {"quarterly"}
    assert {found[10 + i] for i in range(3)} == {"yearly"}


def test_one_offs_and_frequent_purchases_are_not_recurrent() -> None:
    weekly = [(i, "w", date(2024, 1, 1) + timedelta(days=7 * i), Decimal("-9")) for i in range(30)]
    assert recurring_movements(weekly) == {}
    assert recurring_movements([(1, "o", date(2024, 1, 1), Decimal("-5"))]) == {}
    assert recurring_movements([]) == {}


@settings(max_examples=150, deadline=None)
@given(
    st.lists(
        st.tuples(
            st.sampled_from("ab"),
            st.dates() | st.dates(date(2018, 1, 1), date(2030, 12, 31)),
            st.decimals(min_value="-1000000000", max_value="1000000000", places=2),
        ),
        max_size=60,
    )
)
def test_any_history_in_any_order(rows: list[tuple[str, date, Decimal]]) -> None:
    entries: list[Entry] = [(i, g, on, amount) for i, (g, on, amount) in enumerate(rows)]
    found = recurring_movements(entries)
    assert set(found) <= set(range(len(rows)))
    assert found == recurring_movements(entries[::-1])


def test_the_first_and_last_dates_there_are() -> None:
    ends: list[Entry] = [
        (i, "e", date(year, month, 1), Decimal("-5"))
        for i, (year, month) in enumerate((y, m) for y in (1, 9999) for m in range(1, 13))
    ]
    assert set(recurring_movements(ends).values()) == {"monthly"}
