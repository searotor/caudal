"""Recurring detection by text without numbers and by quarter (SPEC 5.8.3). Invented data."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.cashflow.keys import cp_key, text_key
from app.core.calc.model import CountedRow
from app.core.calc.recurring import covered_groups, detect_recurring

SECRET = b"s" * 32
TODAY, REF = date(2025, 4, 10), date(2025, 3, 1)


def row(ident: int, on: str, amount: str, description: str, party: str | None = None) -> CountedRow:
    value = Decimal(amount)
    return CountedRow(
        ident,
        date.fromisoformat(on),
        1,
        "EUR",
        value,
        value,
        None,
        "expense",
        -value,
        None if party is None else cp_key(SECRET, party),
        None,
        text_key=text_key(SECRET, party, description),
    )


def test_text_key_ignores_references() -> None:
    assert text_key(SECRET, None, "RECIBO GIMNASIO 4411") == text_key(
        SECRET, None, "Recibo  gimnasio 99 REF12345"
    )
    assert text_key(SECRET, "Gimnasio 1001", "x") == text_key(SECRET, "GIMNASIO 2002", "y")
    assert text_key(SECRET, None, "12345") is None
    assert text_key(SECRET, None, None) is None


def test_monthly_by_description_with_a_different_reference_each_time() -> None:
    rows = [
        row(i, f"2025-0{m}-05", "-30.00", f"RECIBO GIMNASIO {m}88{m}")
        for i, m in enumerate((1, 2, 3), 1)
    ]
    [found] = detect_recurring(rows, REF, TODAY, excluded=frozenset())
    assert (found.recurrence, str(found.expected), found.first_due) == (
        "monthly",
        "30.00",
        date(2025, 5, 5),
    )
    assert found.group == ("counterparty", rows[0].text_key)
    assert detect_recurring(rows, REF, TODAY, excluded={("expense", found.group)}) == []


def test_varying_counterparty_reference() -> None:
    rows = [row(m, f"2025-0{m}-05", "-30.00", "x", f"Gimnasio {m}001") for m in (1, 2, 3)]
    [found] = detect_recurring(rows, REF, TODAY, excluded=frozenset())
    assert found.recurrence == "monthly"
    assert found.movement_ids == (1, 2, 3)


def test_quarterly() -> None:
    days = ("2024-05-14", "2024-08-14", "2024-11-14", "2025-02-14")
    rows = [row(i, d, "-90.00", "SEGURO QUIMERA 1234") for i, d in enumerate(days, 1)]
    [found] = detect_recurring(rows, REF, TODAY, excluded=frozenset())
    assert (found.recurrence, found.first_due) == ("quarterly", date(2025, 5, 14))
    assert not found.months
    # cancelled: the last charge is old
    assert detect_recurring(rows[:3], REF, TODAY, excluded=frozenset()) == []


def test_frequent_purchases_are_not_proposed() -> None:
    rows = [
        row(m * 10 + d, f"2025-0{m}-{d * 7:02d}", "-25.00", f"COMPRA MERCADO {d}{m}999")
        for m in (1, 2, 3)
        for d in (1, 2, 3)
    ]
    assert detect_recurring(rows, REF, TODAY, excluded=frozenset()) == []


def test_a_linked_movement_covers_its_text_group() -> None:
    from tests.calc.test_forecast import item

    rows = [row(m, f"2025-0{m}-05", "-30.00", "RECIBO GIMNASIO") for m in (1, 2, 3)]
    gym = item(1, "expense", "30", "2025-01-05")
    covered = covered_groups(rows, [gym], {1: 1}, {}, TODAY, 12)
    assert ("expense", ("counterparty", rows[0].text_key)) in covered
