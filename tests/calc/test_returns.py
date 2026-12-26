"""TWR and XIRR edge cases (SPEC 5.5, 5.6). Figures are invented and derived by hand."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.core.calc import XirrNoSolution, annualize, twr, twr_detail, xirr
from app.core.calc import returns as returns_mod
from app.core.calc.model import DailyPoint
from app.core.calc.numeric import business_days_between, q
from tests.calc.helpers import D

DAY = date(2025, 1, 1)


def point(offset: int, value: str, inflow: str = "0", outflow: str = "0") -> DailyPoint:
    return DailyPoint(DAY + timedelta(days=offset), D(value), D(inflow), D(outflow), D(0), 0)


def test_twr_zero_denominator_gives_zero_return() -> None:
    """V_{d-1} + I_d = 0: nothing invested, r_d = 0 and the result is reliable."""
    rate, unreliable = twr_detail([point(1, "0"), point(2, "110", "100")], D(0))
    # Day 1: denominator 0 -> r = 0. Day 2: (110 - 0 - 100) / (0 + 100) = 0.10.
    assert (rate, unreliable) == (D("0.1"), False)


def test_twr_negative_denominator_is_unreliable() -> None:
    """V_{d-1} + I_d < 0 (negative cash): r_d = 0 and the period is flagged `unreliable`."""
    rate, unreliable = twr_detail([point(1, "-40")], D("-50"))
    assert (rate, unreliable) == (D(0), True)
    assert twr([point(1, "-40")], D("-50")) == D(0)


def test_twr_without_flows_telescopes() -> None:
    """No flows: TWR = V_e / V_{s-1} - 1 = 1 210 / 1 000 - 1 = 0.21."""
    assert twr([point(1, "1100"), point(2, "1210")], D(1000)) == D("0.21")


def test_annualize_only_from_365_days() -> None:
    assert annualize(D("0.1"), 364) is None
    assert annualize(D("0.1"), 365) == D("0.1")
    # Two years at 21 %: (1.21)^(365/730) - 1 = 0.10.
    assert q(annualize(D("0.21"), 730) or D(0), 10) == D("0.1000000000")
    # 1 + TWR <= 0 has no real power: not computable.
    assert annualize(D(-2), 400) is None


def test_xirr_without_sign_change_raises() -> None:
    with pytest.raises(XirrNoSolution):
        xirr([(DAY, D(-100)), (DAY + timedelta(days=30), D(-5))])
    with pytest.raises(XirrNoSolution):
        xirr([(DAY, D(100))])
    with pytest.raises(XirrNoSolution):
        xirr([(DAY, D(0)), (DAY + timedelta(days=1), D(0))])


def test_xirr_one_year_simple() -> None:
    """-100 today, +110 in 365 days: x = 0.10 exactly."""
    assert q(xirr([(DAY, D(-100)), (DAY + timedelta(days=365), D(110))]), 10) == D("0.1")


def test_xirr_falls_back_to_bisection_when_newton_leaves_the_interval() -> None:
    """-1 today and +1 000 after 1 day: x = 1000^365 - 1 is far above 1 000, Newton leaves the
    interval and bisection finds no sign change -> no solution."""
    with pytest.raises(XirrNoSolution):
        xirr([(DAY, D(-1)), (DAY + timedelta(days=1), D(1000))])


def test_xirr_bisection_finds_the_root(monkeypatch: pytest.MonkeyPatch) -> None:
    """Forcing Newton to fail, bisection still returns 0.10 within its 1e-10 tolerance."""
    monkeypatch.setattr(returns_mod, "_newton", lambda npv: None)
    x = xirr([(DAY, D(-100)), (DAY + timedelta(days=365), D(110))])
    assert abs(x - D("0.1")) < D("1e-9")


def test_xirr_bisection_iteration_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """With the iteration cap reached, the last midpoint is returned."""
    monkeypatch.setattr(returns_mod, "_newton", lambda npv: None)
    monkeypatch.setattr(returns_mod, "XIRR_BISECT_MAX", 3)
    x = xirr([(DAY, D(-100)), (DAY + timedelta(days=365), D(110))])
    assert D("-0.9999") < x < D(1000)


def test_newton_zero_slope_and_iteration_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """All flows on the origin date: NPV' = 0 -> Newton gives up (then no sign change)."""
    npv = returns_mod._Npv([(0, D(-1)), (0, D(2))])
    assert returns_mod._newton(npv) is None
    monkeypatch.setattr(returns_mod, "XIRR_NEWTON_MAX", 1)
    npv = returns_mod._Npv([(0, D(-100)), (365, D(150))])
    assert returns_mod._newton(npv) is None


def test_xirr_negative_rate() -> None:
    """-100 today, +81 in two years: (1 + x)^2 = 0.81 -> x = -0.10."""
    flows = [(DAY, D(-100)), (DAY + timedelta(days=730), D(81))]
    assert q(xirr(flows), 10) == D("-0.1")


def test_business_days_between() -> None:
    friday = date(2025, 1, 3)
    assert business_days_between(friday, friday) == 0
    assert business_days_between(friday, date(2025, 1, 5)) == 0  # Sat, Sun
    assert business_days_between(friday, date(2025, 1, 6)) == 1  # Mon
    assert business_days_between(friday, date(2025, 1, 13)) == 6
