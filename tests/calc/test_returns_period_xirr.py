"""The XIRR over the period when the money was invested for less than a year (0.1.0.dev14).
Hand-computed, invented."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D

from app.core.calc import Calculator
from app.core.calc.returns import deannualize
from app.core.types import MovementType as T
from app.core.types import Scope, ScopeKind
from tests.calc.helpers import LedgerBuilder


def test_a_yearly_rate_back_to_the_span() -> None:
    # (1.21)^(182 / 365) - 1 = 1.1^(364 / 365) - 1 = 0.09971...
    assert abs(deannualize(D("0.21"), 182) - D("0.09971")) < D("0.00001")  # type: ignore[operator]
    assert deannualize(D("0.44"), 0) is None
    assert deannualize(D("0.10"), 365) is None
    assert deannualize(None, 30) is None
    assert deannualize(D("-1"), 30) is None


def _book() -> tuple[Calculator, Scope]:
    """1 000 in on 1 January 2025, 100 units at 10; the price is 11 on 2 March (60 days later)."""
    b = LedgerBuilder()
    acc = b.account(1, type="brokerage")
    fund = b.instrument(1)
    b.price(fund, "2025-01-01", "10")
    b.price(fund, "2025-03-02", "11")
    b.move(acc, T.CONTRIBUTION, "2025-01-01", "1000")
    b.move(acc, T.BUY, "2025-01-01", "-1000", instrument=fund, units="100")
    return Calculator(b.build()), Scope(ScopeKind.ACCOUNT, acc)


def test_the_period_xirr_counts_from_the_first_flow() -> None:
    """A period that starts before the account: -1 000 on 1 Jan, +1 100 on 2 Mar, 60 days, so
    the XIRR over the span is exactly 10 %, whatever the period was called."""
    calc, scope = _book()
    s = calc.summary(scope, date(2024, 9, 1), date(2025, 3, 2))
    assert s.value_start == 0
    assert s.xirr_period is not None
    assert abs(s.xirr_period - D("0.1")) < D("0.000001")
    assert s.xirr is not None
    assert s.xirr > D("0.78")  # 1.1^(365 / 60) - 1 = 0.7858...


def test_the_period_xirr_counts_from_the_start_with_a_value() -> None:
    """Value 1 000 on the start (1 Feb), 1 100 on 2 Mar: 29 days and again 10 %."""
    calc, scope = _book()
    s = calc.summary(scope, date(2025, 2, 1), date(2025, 3, 2))
    assert s.value_start == D(1000)
    assert s.xirr_period is not None
    assert abs(s.xirr_period - D("0.1")) < D("0.000001")


def test_a_single_day_has_no_period_xirr() -> None:
    calc, scope = _book()
    assert calc.summary(scope, date(2025, 3, 2), date(2025, 3, 2)).xirr_period is None
