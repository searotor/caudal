"""Reconciliation (SPEC 5.7) and opening positions (SPEC 6.3 step 3). Invented data."""

from __future__ import annotations

import pytest

from app.core.calc import (
    Calculator,
    MappingFxSeries,
    MappingPriceSeries,
    opening_cost_estimated,
    opening_from_snapshot,
    reconcile,
)
from app.core.calc.model import DeclaredLine, DeclaredSnapshot, Tolerances
from app.core.types import MovementType as T
from tests.calc.helpers import D, LedgerBuilder, d


def _calc() -> Calculator:
    b = LedgerBuilder()
    acc = b.account(1, type="brokerage")
    for i in (1, 2, 3):
        b.instrument(i)
    b.instrument(4, currency="USD")
    b.price(1, "2025-01-01", "10")
    b.move(acc, T.CONTRIBUTION, "2025-01-01", "1000")
    b.move(acc, T.CONTRIBUTION, "2025-01-01", "50", currency="USD", amount_base="40")
    b.move(acc, T.BUY, "2025-01-01", "-100", instrument=1, units="10")
    b.move(acc, T.BUY, "2025-01-01", "-50", instrument=2, units="5")
    b.move(acc, T.BUY, "2025-01-01", "-30", instrument=3, units="3")
    b.move(acc, T.SELL, "2025-01-02", "30", instrument=3, units="-3")
    b.rate("USD", "2025-01-01", "1.25")
    return Calculator(b.build())


def line(
    instrument: int | None,
    units: str | None = None,
    value: str | None = None,
    currency: str = "EUR",
    cost: str | None = None,
    price: str | None = None,
) -> DeclaredLine:
    return DeclaredLine(
        instrument_id=instrument,
        units=None if units is None else D(units),
        price=None if price is None else D(price),
        price_date=None,
        value=None if value is None else D(value),
        currency=currency,
        cost=None if cost is None else D(cost),
    )


def test_reconcile_statuses() -> None:
    calc = _calc()
    snap = DeclaredSnapshot(
        1,
        1,
        d("2025-01-05"),
        complete=True,
        lines=[
            line(1, "10.0005", "100.00"),  # |Δu| = 0.0005 <= 0.001: ok
            line(2, "5.5"),  # diff
            line(3, "1"),  # sold: computed 0 -> missing_in_ledger
            line(None, value="850.005"),  # cash 1 000 - 180 + 30 = 850; |Δc| = 0.005: ok
        ],
    )
    report = reconcile(snap, calc, Tolerances())
    statuses = [(x.instrument_id, x.currency, x.status) for x in report.lines]
    assert statuses == [
        (1, "EUR", "ok"),
        (2, "EUR", "diff"),
        (3, "EUR", "missing_in_ledger"),
        (None, "EUR", "ok"),
        (None, "USD", "missing_in_file"),  # complete snapshot without the USD cash line
    ]
    assert not report.ok
    assert report.lines[0].computed_units == D(10)
    assert report.lines[3].computed_cash == D(850)


def test_reconcile_value_warning_and_value_only_lines() -> None:
    calc = _calc()
    snap = DeclaredSnapshot(
        2,
        1,
        d("2025-01-05"),
        complete=False,
        lines=[
            line(1, "10", "120.00"),  # 120 - 10 x 10 = 20 > 1.00: informative warning
            line(2, None, "50.00"),  # no units: nothing to compare in units
            line(1, "10", "120.00", currency="USD"),  # other currency: not comparable
            line(2, "5", "999"),  # no price for instrument 2: no warning
            line(None, value="1", currency="GBP"),  # no GBP cash pocket at all
            line(None, units="50", currency="USD"),  # cash balance given in `units`
        ],
    )
    report = reconcile(snap, calc, Tolerances(), instrument_currencies={1: "EUR", 2: "EUR"})
    assert [x.value_warning for x in report.lines] == [True, False, False, False, False, False]
    assert [x.status for x in report.lines] == ["ok", "ok", "ok", "ok", "missing_in_ledger", "ok"]
    # Incomplete snapshot: undeclared positions are not reported.
    assert len(report.lines) == 6


def test_reconcile_complete_snapshot_reports_undeclared_position() -> None:
    calc = _calc()
    snap = DeclaredSnapshot(
        3,
        1,
        d("2025-01-05"),
        complete=True,
        lines=[line(None, value="850"), line(None, value="50", currency="USD")],
    )
    report = reconcile(snap, calc, Tolerances())
    assert [(x.instrument_id, x.status) for x in report.lines[2:]] == [
        (1, "missing_in_file"),
        (2, "missing_in_file"),
    ]


def test_opening_from_snapshot() -> None:
    prices = MappingPriceSeries({3: [(d("2024-12-31"), D("4.5"))]})
    snap = DeclaredSnapshot(
        9,
        7,
        d("2025-01-01"),
        complete=True,
        lines=[
            line(1, "10", "120", cost="95.5"),  # declared cost
            line(2, "4", "60"),  # no cost: market value
            line(3, "2"),  # no cost, no value: units x last price = 9.00
            line(5, "3", price="2.5"),  # units x line price = 7.50
            line(6, "3"),  # nothing known: cost 0 (estimated)
            line(8, "0"),  # zero units: no adjustment
            line(None, value="250.5"),  # cash
            line(None, value="0", currency="USD"),  # zero cash: no adjustment
        ],
    )
    rows = opening_from_snapshot(snap, prices)
    assert [(r.id, r.instrument_id, r.units, r.cost_override, r.amount) for r in rows] == [
        (-1, 1, D("10.00000000"), D("95.5000"), D(0)),
        (-2, 2, D("4.00000000"), D("60.0000"), D(0)),
        (-3, 3, D("2.00000000"), D("9.0000"), D(0)),
        (-4, 5, D("3.00000000"), D("7.5000"), D(0)),
        (-5, 6, D("3.00000000"), D("0.0000"), D(0)),
        (-6, None, None, None, D("250.5000")),
    ]
    assert all(r.type == T.ADJUSTMENT and r.trade_date == d("2025-01-01") for r in rows)
    assert all(r.account_id == 7 and r.transfer_peer_id is None for r in rows)
    assert [opening_cost_estimated(x) for x in snap.lines[:3]] == [False, True, True]
    assert rows[2].price == D("4.5")
    # The adjustments make a valid ledger: opening value 120 + 60 + 9 + 7.5 + 0 + 250.5.
    b = LedgerBuilder()
    b.account(7, type="brokerage")
    for i in (1, 2, 3, 5, 6):
        b.instrument(i)
    calc = Calculator(b.build(rows))
    assert calc.lots(7, 1, d("2025-01-01"))[0].cost_base == D("95.5")


def test_opening_from_snapshot_converts_other_currencies() -> None:
    fx = MappingFxSeries("EUR", {"USD": [(d("2025-01-01"), D("2"))]})
    snap = DeclaredSnapshot(
        1,
        1,
        d("2025-01-01"),
        complete=False,
        lines=[
            line(1, "1", cost="10", currency="USD"),
            line(2, "1", cost="10", currency="EUR"),
        ],
    )
    rows = opening_from_snapshot(snap, MappingPriceSeries({}), base_currency="EUR", fx=fx)
    assert [r.cost_override for r in rows] == [D("5.0000"), D("10.0000")]
    with pytest.raises(ValueError, match="fx is required"):
        opening_from_snapshot(snap, MappingPriceSeries({}), base_currency="EUR")
