"""The same money, on the same days, in something simpler (SPEC 16.4.3, report 2).

The reference is an index: 1 on its first day, and then what one unit of money put in that day
would be worth. Whatever goes in or out of the portfolio buys or sells the index at its level of
that day. The return and the worst fall of both are measured with the same rule (SPEC 5.5), which
counts the money of a day from its start: a fund compared with itself gives twice the same.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Final, Literal

from app.core.calc.drawdown import Fall, twr_index, worst_fall
from app.core.calc.engine import Calculator, is_valid_split
from app.core.calc.flags import Flag
from app.core.calc.model import DailyPoint, FxMissing, Ledger
from app.core.calc.numeric import HUNDRED, ONE, ZERO, days, in_calc_context
from app.core.calc.returns import DAYS_PER_YEAR
from app.core.types import Money, Pct, Rate, split_proportions

PRICE_DAYS: Final = 7  # the oldest price that a movement can use
CENT: Final = Decimal("0.01")  # amounts are typed in cents: less than this is not a shortfall


@dataclass(frozen=True, slots=True)
class NotKnown:
    """A price or an exchange rate that the reference needs on a day."""

    code: Literal["price", "fx"]
    instrument_id: int
    on: date


@dataclass(frozen=True, slots=True)
class Comparison:
    points: Sequence[tuple[date, Money, Money]]  # day, portfolio, reference
    twr: Rate
    reference_twr: Rate
    worst: Fall | None
    reference_worst: Fall | None
    # The last day compared, when the next withdrawal was more than the reference had
    stopped_on: date | None


@in_calc_context
def fixed_index(annual_pct: Pct, start: date, end: date) -> list[tuple[date, Rate]]:
    """A yearly rate that compounds by days over 365."""
    growth = ONE + annual_pct / HUNDRED
    return [(on, growth ** (Decimal(k) / DAYS_PER_YEAR)) for k, on in enumerate(days(start, end))]


def _split_factors(ledger: Ledger, instrument_id: int) -> list[tuple[date, Decimal]]:
    """What one old unit is in new ones from each split on."""
    rows = split_proportions(
        (m.trade_date, m.split_from or 1, m.split_to or 1)
        for m in ledger.movements
        if m.instrument_id == instrument_id and is_valid_split(m)
    )
    return [(on, Decimal(r[1]) / r[0]) for on, r in sorted(rows.items()) if r is not None]


@in_calc_context
def not_known(
    calc: Calculator, ledger: Ledger, instruments: Iterable[int], needed: Iterable[date]
) -> list[NotKnown]:
    """The first day of `needed` (the first, the last and those with movements) on which each
    instrument has no price of the 7 days before, or no exchange rate."""
    out: list[NotKnown] = []
    wanted = sorted(set(needed))
    for i in sorted(instruments):
        for on in wanted:
            _, price_on, flags = calc.price_on(i, on)
            if price_on is None or flags & Flag.UNPRICED or (on - price_on).days > PRICE_DAYS:
                out.append(NotKnown("price", i, on))
                break
            try:
                ledger.fx.to_base(calc.instruments[i].currency, on)
            except FxMissing:
                out.append(NotKnown("fx", i, on))
                break
    return out


@in_calc_context
def mix_index(
    calc: Calculator, ledger: Ledger, weights: Mapping[int, Pct], start: date, end: date
) -> list[tuple[date, Rate]]:
    """Instruments by weight (they add up to 100), set right again on the first day of each year
    on which all of them have a price of that year. `not_known` must find nothing on `start`."""
    splits = {i: _split_factors(ledger, i) for i in weights}
    held: dict[int, Decimal] = {}
    year: int | None = None  # the last one in which the mix was set right
    out: list[tuple[date, Rate]] = []
    for on in days(start, end):
        value: dict[int, Money] = {}
        this_year = True
        for i in weights:
            price, price_on, _ = calc.price_on(i, on)
            this_year = this_year and price_on is not None and price_on.year == on.year
            for since, factor in splits[i]:
                if since <= on:
                    price *= factor
            value[i] = price * ledger.fx.to_base(calc.instruments[i].currency, on)[1]
        level = sum((held[i] * v for i, v in value.items()), ZERO) if held else ONE
        if not held or (this_year and year != on.year):
            held = {i: level * w / HUNDRED / value[i] for i, w in weights.items()}
            year = on.year if this_year else None
        out.append((on, level))
    return out


@in_calc_context
def compare(
    points: Sequence[DailyPoint], v_before: Money, index: Mapping[date, Rate]
) -> Comparison | None:
    """The portfolio against the index, from its first day with money. `v_before` is its value on
    the day before the first point, which goes into the reference at the level of that day. None
    when there was never any money, or not even the first day can be compared."""
    if v_before == 0:
        first = next((k for k, p in enumerate(points) if p.value or p.inflow or p.outflow), None)
        if first is None:
            return None
        points = points[first:]
    if not points:
        return None
    rows: list[tuple[date, Money, Money]] = []
    units = ZERO
    if v_before != 0:
        before = points[0].on - timedelta(days=1)
        units = v_before / index[before]
        rows.append((before, v_before, v_before))
    stopped_on: date | None = None
    for k, p in enumerate(points):
        level = index[p.on]
        left = units * level + p.inflow + p.outflow
        if left < -CENT:
            stopped_on = p.on - timedelta(days=1)
            points = points[:k]
            break
        if p.inflow or p.outflow:
            left = max(left, ZERO)
            units = left / level
        rows.append((p.on, p.value, left))
    if not rows:
        return None
    if not points:  # only the day before the first one
        return Comparison(rows, ZERO, ZERO, None, None, stopped_on)
    own = twr_index(points, v_before)
    other = twr_index(
        [replace(p, value=r) for p, (_, _, r) in zip(points, rows[-len(points) :], strict=True)],
        v_before,
    )
    return Comparison(
        points=rows,
        twr=own[-1][1] - ONE,
        reference_twr=other[-1][1] - ONE,
        worst=worst_fall(own),
        reference_worst=worst_fall(other),
        stopped_on=stopped_on,
    )
