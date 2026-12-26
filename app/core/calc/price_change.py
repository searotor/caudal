"""Price change of an instrument over a period, in the instrument's currency (SPEC 8.4)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from math import gcd
from typing import Literal, get_args

from app.core.calc.model import PriceSeries
from app.core.calc.numeric import ONE, business_days_between, calc_context
from app.core.calc.periods import period_start
from app.core.types import Price

PriceChangePeriod = Literal["1m", "6m", "ytd", "1y"]
Reason = Literal["no_price", "no_reference", "reference_too_old", "split_conflict"]


@dataclass(frozen=True)
class PriceChange:
    period: PriceChangePeriod
    reference_on: date | None
    reference_price: Price | None
    end_on: date | None
    end_price: Price | None
    split_factor: Decimal
    change: Decimal | None
    reason: Reason | None
    stale_end: bool


def _factor_terms(
    splits: Sequence[tuple[date, int, int]], after: date, until: date
) -> tuple[int, int]:
    """Numerator and denominator of the product of split_from / split_to in (after, until]."""
    num = den = 1
    for day, split_from, split_to in splits:
        if after < day <= until:
            num *= split_from
            den *= split_to
    g = gcd(num, den) or 1
    return num // g, den // g


def price_changes(
    prices: PriceSeries,
    splits: Sequence[tuple[date, int, int]],
    instrument_id: int,
    today: date,
    *,
    stale_price_days: int = 5,
    max_reference_gap_days: int = 7,
    split_conflicts: Sequence[date] = (),
) -> list[PriceChange]:
    """The change for 1m, 6m, ytd and 1y; the reference is the close of the eve of the period.

    `split_conflicts` are the dates whose split rows disagree on the proportion: a period that
    contains one has no change (`split_conflict`), as its scale is unknown."""
    end = prices.last_on_or_before(instrument_id, today)
    out: list[PriceChange] = []
    with calc_context():
        for period in get_args(PriceChangePeriod):
            reference_day = period_start(period, today) - timedelta(days=1)
            if end is None:
                out.append(
                    PriceChange(period, None, None, None, None, ONE, None, "no_price", False)
                )
                continue
            end_on, end_price = end
            stale = business_days_between(end_on, today) > stale_price_days
            ref = prices.last_on_or_before(instrument_id, reference_day)
            if ref is None:
                out.append(
                    PriceChange(
                        period, None, None, end_on, end_price, ONE, None, "no_reference", stale
                    )
                )
                continue
            ref_on, ref_price = ref
            num, den = _factor_terms(splits, ref_on, end_on)
            factor = ONE if num == den else Decimal(num) / Decimal(den)
            too_old = (reference_day - ref_on).days > max_reference_gap_days
            conflict = any(ref_on < day <= end_on for day in split_conflicts)
            change: Decimal | None = None
            if not too_old and not conflict and ref_price != 0:
                change = end_price * den / (ref_price * num) - ONE
            reason: Reason | None = "reference_too_old" if too_old else None
            if not too_old and conflict:
                reason = "split_conflict"
            elif not too_old and change is None:
                reason = "no_reference"
            out.append(
                PriceChange(
                    period, ref_on, ref_price, end_on, end_price, factor, change, reason, stale
                )
            )
    return out
