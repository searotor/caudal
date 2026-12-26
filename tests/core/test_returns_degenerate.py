"""Degenerate XIRR and one-day TWR cases (SPEC 5.5, 5.6). Every figure is invented.

Regression of the summary that showed a «today» XIRR of about +99 999 %: a one-day period puts
-V_start and +V_end on the same date, so NPV(x) = V_end - V_start for every rate x. Newton saw a
zero slope and bisection, with no check for an identically-zero NPV, walked to the upper bound
(1 000 = 100 000 %). Each case below is derived by hand in its docstring.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta

import pytest

from app.core.calc import Calculator, XirrNoSolution, account_day_rows, xirr
from app.core.calc import returns as returns_mod
from app.core.calc.numeric import q
from app.core.types import MovementType as T
from app.core.types import Scope, ScopeKind
from tests.calc.helpers import D, LedgerBuilder, d

DAY = date(2025, 3, 3)
HOUSEHOLD = Scope(ScopeKind.HOUSEHOLD)


@pytest.mark.parametrize(
    "flows",
    [
        # Value 1 000.00 at the start, 1 010.00 at the end, same day: NPV(x) = 10 for every x.
        [(DAY, D("-1000.00")), (DAY, D("1010.00"))],
        # A contribution on the day as well: NPV(x) = -1 000 - 50 + 1 060 = 10 for every x.
        [(DAY, D("-1000.00")), (DAY, D("-50.00")), (DAY, D("1060.00"))],
        # Constant value, no flows: NPV(x) = -1 000 + 1 000 = 0 for every x (every rate is a
        # "root"; none is meaningful).
        [(DAY, D("-1000.00")), (DAY, D("1000.00"))],
    ],
)
def test_xirr_of_flows_on_a_single_day_has_no_solution(flows: list[tuple[date, D]]) -> None:
    with pytest.raises(XirrNoSolution):
        xirr(flows)


def test_xirr_with_npv_identically_zero_across_days_has_no_solution() -> None:
    """-100 and +100 on day 0, -50 and +50 on day 30: each day nets to 0, so NPV(x) = 0 for every
    x. Netting by day leaves no non-zero flow: no solution, never a number."""
    later = DAY + timedelta(days=30)
    flows = [(DAY, D(-100)), (DAY, D(100)), (later, D(-50)), (later, D(50))]
    with pytest.raises(XirrNoSolution):
        xirr(flows)


def test_xirr_nets_flows_by_day_without_changing_the_root() -> None:
    """-150 and +50 on day 0 (net -100), +110 after 365 days: x = 110 / 100 - 1 = 0.10."""
    flows = [(DAY, D(-150)), (DAY, D(50)), (DAY + timedelta(days=365), D(110))]
    assert q(xirr(flows), 10) == D("0.1")


def test_bisection_refuses_npv_zero_at_both_bounds() -> None:
    """NPV(x) = 0 at -0.9999 and at 1 000 (an all-zero NPV): no rate is singled out."""
    npv = returns_mod._Npv([(0, D(-5)), (0, D(5))])
    with pytest.raises(XirrNoSolution):
        returns_mod._bisect(npv)


def test_bisection_returns_a_bound_that_is_an_exact_root(monkeypatch: pytest.MonkeyPatch) -> None:
    """-1 today and +1 after 365 days: NPV(x) = -1 + 1 / (1 + x), zero at x = 0 (y = 1 exactly).
    Moving the lower bound to 0, f_lo = 0 while f_hi = -1 + 1 / 1 001 != 0: the bound is the
    root, returned as is instead of bisecting towards it."""
    monkeypatch.setattr(returns_mod, "XIRR_LOW", D(0))
    npv = returns_mod._Npv([(0, D(-1)), (365, D(1))])
    assert npv.value(D(0)) == 0
    assert returns_mod._bisect(npv) == D(0)


def _flat_ledger() -> LedgerBuilder:
    """Brokerage S settled in current account C; one ETF whose price has 6 decimals.

    Day 1: contribution 1 000.00 into C; buy 3 u at 10.123456 (cash -30.37 from C).
            C = 969.63, S = 3 x 10.123456 = 30.370368 (exact), cached at 4 decimals: 30.3704.
    Day 2: nothing, same price: V = 1 000.000368 exactly as on day 1.
    """
    b = LedgerBuilder()
    b.account(1, type="current")
    b.account(2, type="brokerage", cash=False, settlement=1)
    b.instrument(1)
    b.price(1, "2025-01-01", "10.123456")
    b.price(1, "2025-01-02", "10.123456")
    b.move(1, T.CONTRIBUTION, "2025-01-01", "1000.00")
    b.move(2, T.BUY, "2025-01-01", "-30.37", instrument=1, units="3", price="10.123456")
    return b


def test_one_day_summary_with_constant_value_and_no_flows() -> None:
    """Day 2 alone: V_{s-1} = V_e and no flows -> TWR = 0 exactly, gain 0, no XIRR (both
    flows fall on day 2)."""
    calc = Calculator(_flat_ledger().build())
    s = calc.summary(HOUSEHOLD, d("2025-01-02"), d("2025-01-02"))
    assert (s.twr, s.gain, s.net_flows, s.xirr) == (D(0), D(0), D(0), None)


def test_one_day_twr_from_the_cache_is_exactly_zero_without_changes() -> None:
    """With the daily series served from the rows (money scale 4), the start value of the TWR
    comes from the same rows: r = (1 000.0004 - 1 000.0004) / 1 000.0004 = 0 exactly, instead
    of (1 000.0004 - 1 000.000368) / 1 000.000368 = 3.2e-8 from mixing scales. The start and
    end values of the summary stay exact (from the ledger)."""
    ledger = _flat_ledger().build()
    day1, day2 = d("2025-01-01"), d("2025-01-02")
    rows = [
        replace(r, value_base=q(r.value_base, 4), cost_base=q(r.cost_base, 4))
        for r in account_day_rows(Calculator(ledger), day1, day2)
    ]
    cached = Calculator(ledger)
    cached.use_daily_values(rows, day2)
    s = cached.summary(HOUSEHOLD, day2, day2)
    assert s.twr == 0
    assert s.value_start == s.value_end == D("1000.000368")
    assert s.xirr is None
    for account in (1, 2):
        assert cached.summary(Scope(ScopeKind.ACCOUNT, account), day2, day2).twr == 0
