"""Time-weighted return (SPEC 5.5) and XIRR (SPEC 5.6)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from app.core.calc.flags import XirrNoSolution
from app.core.calc.model import DailyPoint
from app.core.calc.numeric import ONE, ZERO, in_calc_context
from app.core.types import Money

DAYS_PER_YEAR = Decimal(365)

# SPEC 5.6 constants.
XIRR_X0 = Decimal("0.1")
XIRR_LOW = Decimal("-0.9999")
XIRR_HIGH = Decimal(1000)
XIRR_DX_TOL = Decimal("1e-12")
XIRR_NPV_REL_TOL = Decimal("1e-6")
XIRR_NEWTON_MAX = 50
XIRR_BISECT_TOL = Decimal("1e-10")
XIRR_BISECT_MAX = 300


def daily_return(v_prev: Money, inflow: Money, outflow: Money, v: Money) -> tuple[Decimal, bool]:
    """r_d = (V_d - V_{d-1} - I_d - O_d) / (V_{d-1} + I_d); returns (r_d, unreliable)."""
    denominator = v_prev + inflow
    if denominator == 0:
        return ZERO, False
    if denominator < 0:
        return ZERO, True
    return (v - v_prev - inflow - outflow) / denominator, False


@in_calc_context
def twr_detail(points: Sequence[DailyPoint], v_before: Money) -> tuple[Decimal, bool]:
    """TWR of the points plus whether any day had V_{d-1} + I_d < 0 (`unreliable`)."""
    growth = ONE
    unreliable = False
    v_prev = v_before
    for p in points:
        r, bad = daily_return(v_prev, p.inflow, p.outflow, p.value)
        unreliable = unreliable or bad
        growth *= ONE + r
        v_prev = p.value
    return growth - ONE, unreliable


def twr(points: Sequence[DailyPoint], v_before: Money) -> Decimal:
    """Chained daily modified Dietz with inflows at the start of the day (SPEC 5.5)."""
    return twr_detail(points, v_before)[0]


@in_calc_context
def annualize(rate: Decimal, n_days: int) -> Decimal | None:
    """(1 + rate)^(365 / n) - 1 if n >= 365, else None (SPEC 5.5).

    Also None when 1 + rate <= 0 (only possible with negative values), where the power is not
    defined; the caller already flags that period as `unreliable`.
    """
    if n_days < 365:
        return None
    base = ONE + rate
    if base <= 0:
        return None
    return base ** (DAYS_PER_YEAR / Decimal(n_days)) - ONE


def deannualize(rate: Decimal | None, n_days: int) -> Decimal | None:
    """(1 + rate)^(n / 365) - 1 for a span of fewer than 365 days, else None: the yearly XIRR
    turned back into the return over the span (0.1.0.dev14)."""
    if rate is None or n_days >= 365 or n_days <= 0:
        return None
    base = ONE + rate
    if base <= 0:
        return None
    return base ** (Decimal(n_days) / DAYS_PER_YEAR) - ONE


class _Npv:
    """NPV(x) = sum c_i (1 + x)^(-t_i), with t_i = k_i / 365 (actual/365)."""

    def __init__(self, flows: Sequence[tuple[int, Decimal]]) -> None:
        self.flows = flows
        self.scale = sum((abs(c) for _, c in flows), ZERO)

    def value_and_slope(self, x: Decimal) -> tuple[Decimal, Decimal]:
        base = ONE + x
        # (1 + x)^(-k/365) = y^k with y = (1 + x)^(-1/365): integer powers are fast and exact
        # to the context precision.
        y = base ** (-ONE / DAYS_PER_YEAR)
        npv = ZERO
        slope = ZERO
        for k, c in self.flows:
            term = c * y**k
            npv += term
            slope -= Decimal(k) / DAYS_PER_YEAR * term / base
        return npv, slope

    def value(self, x: Decimal) -> Decimal:
        y = (ONE + x) ** (-ONE / DAYS_PER_YEAR)
        return sum((c * y**k for k, c in self.flows), ZERO)


def _newton(npv: _Npv) -> Decimal | None:
    x = XIRR_X0
    tolerance = XIRR_NPV_REL_TOL * npv.scale
    for _ in range(XIRR_NEWTON_MAX):
        value, slope = npv.value_and_slope(x)
        if slope == 0:
            return None
        step = value / slope
        x_next = x - step
        if not XIRR_LOW < x_next < XIRR_HIGH:
            return None
        if abs(step) < XIRR_DX_TOL and abs(value) < tolerance:
            return x_next
        x = x_next
    return None


def _bisect(npv: _Npv) -> Decimal:
    lo, hi = XIRR_LOW, XIRR_HIGH
    f_lo, f_hi = npv.value(lo), npv.value(hi)
    if f_lo == 0 and f_hi == 0:
        # NPV vanishes at both ends: identically zero (or indistinguishable from it), so no
        # rate is singled out. Never walk to an endpoint and report it as a return.
        raise XirrNoSolution("XIRR: NPV is zero at both bounds")
    if f_lo == 0:
        return lo
    if f_hi == 0:
        return hi
    if f_lo * f_hi > 0:
        raise XirrNoSolution("XIRR: NPV does not change sign")
    two = Decimal(2)
    mid = (lo + hi) / two
    for _ in range(XIRR_BISECT_MAX):
        mid = (lo + hi) / two
        if (hi - lo) / two < XIRR_BISECT_TOL:
            break
        f_mid = npv.value(mid)
        if f_mid == 0:
            return mid
        if (f_mid > 0) == (f_lo > 0):
            lo, f_lo = mid, f_mid
        else:
            hi = mid
    return mid


@in_calc_context
def xirr(flows: Sequence[tuple[date, Money]]) -> Decimal:
    """Annual internal rate of return of dated investor flows (SPEC 5.6).

    Newton from 0.1; bisection on [-0.9999, 1000] as fallback. Raises `XirrNoSolution` when the
    flows do not change sign, all fall on the same day, NPV is zero at both bounds or no root
    is found.
    """
    # NPV is linear in the flows, so netting them by day leaves it unchanged; it also turns an
    # identically-zero NPV (every day nets to zero) into "no flows" instead of a spurious root.
    by_day: dict[date, Decimal] = {}
    for d, c in flows:
        by_day[d] = by_day.get(d, ZERO) + c
    items = [(d, c) for d, c in sorted(by_day.items()) if c != 0]
    if not any(c > 0 for _, c in items) or not any(c < 0 for _, c in items):
        raise XirrNoSolution("XIRR: flows of a single sign")
    if len({d for d, _ in items}) == 1:
        # All flows at t = 0: NPV(x) is the same constant for every rate, so either every rate
        # or none is a root. There is no time over which to earn a return.
        raise XirrNoSolution("XIRR: all flows fall on the same day")
    origin = min(d for d, _ in items)
    # Using the earliest flow as origin instead of `s` multiplies NPV by a positive constant
    # (1 + x)^k, which leaves the root unchanged.
    npv = _Npv([((d - origin).days, c) for d, c in items])
    result = _newton(npv)
    if result is not None:
        return result
    return _bisect(npv)
