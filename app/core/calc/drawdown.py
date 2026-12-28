"""Falls of an index of returns, never of a value: what is paid in would hide them (SPEC 16.4.3)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from app.core.calc.model import DailyPoint
from app.core.calc.numeric import HUNDRED, ONE, ZERO, in_calc_context
from app.core.calc.returns import daily_return
from app.core.types import Money, Pct, Rate

# Two levels closer than this are the same one: 1 x 2/3 x 3/2 is not exactly 1 in decimals.
SAME_LEVEL = Decimal("1e-20")


@dataclass(frozen=True)
class Fall:
    """From the highest of the index to its lowest before getting back there."""

    pct: Pct  # negative, from 0 to -100
    peak_on: date
    trough_on: date
    recovered_on: date | None


@in_calc_context
def twr_index(points: Sequence[DailyPoint], v_before: Money) -> list[tuple[date, Rate]]:
    """The chain of the daily returns of the engine, from 1 on the day before the first point.
    ``v_before`` is the value on that day. Empty without points."""
    if not points:
        return []
    level = ONE
    out = [(points[0].on - timedelta(days=1), level)]
    before = v_before
    for p in points:
        level *= ONE + daily_return(before, p.inflow, p.outflow, p.value)[0]
        out.append((p.on, level))
        before = p.value
    return out


@in_calc_context
def worst_fall(index: Sequence[tuple[date, Rate]]) -> Fall | None:
    """The first of the deepest ones. None when it never fell."""
    worst: Fall | None = None
    current: Fall | None = None  # since the last highest, while below it
    peak_on, peak = (index[0][0], index[0][1]) if index else (date.min, ONE)
    for on, level in index:
        if level >= peak * (ONE - SAME_LEVEL):
            if current is not None and current is worst:
                worst = Fall(current.pct, current.peak_on, current.trough_on, on)
            current = None
            if level > peak * (ONE + SAME_LEVEL):
                peak_on, peak = on, level
            continue
        pct = (level / peak - ONE) * HUNDRED
        if current is None or pct < current.pct:
            deepest = worst is None or worst is current or pct < worst.pct
            current = Fall(pct, peak_on, on, None)
            if deepest:
                worst = current
    return worst


@dataclass(frozen=True, slots=True)
class Level:
    on: date
    index: Rate
    fall: Pct  # from the highest so far, 0 or less
    peak_on: date  # the first day at that highest


@in_calc_context
def levels(index: Sequence[tuple[date, Rate]]) -> list[Level]:
    """How far below its highest so far the index is on each day."""
    out: list[Level] = []
    peak_on, peak = (index[0][0], index[0][1]) if index else (date.min, ONE)
    for on, level in index:
        if level > peak * (ONE + SAME_LEVEL):
            peak_on, peak = on, level
        below = level < peak * (ONE - SAME_LEVEL)
        out.append(Level(on, level, (level / peak - ONE) * HUNDRED if below else ZERO, peak_on))
    return out
