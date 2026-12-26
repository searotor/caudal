"""Value of an asset (SPEC 5.13.1, 8.4 quater): pure, no database, no network.

V(d) = q(b_value × F(b_on, d)), with the basis (b_on, b_value) the most recent of a valuation,
the reference price (only `age_table`) and the acquisition, and F given by the valuation model.
Every intermediate value has 34 digits (SPEC 5.1); only V is quantized, to cents.

Import `app.core.calc.assets`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Final, Literal, Protocol

from app.core.calc.cashflow import add_months
from app.core.calc.model import AssetClassW, AssetError, ValuationModel
from app.core.calc.numeric import HUNDRED, ONE, in_calc_context
from app.core.types import Money, Pct

ASSET_QUANTUM: Final = Decimal("0.01")
ASSET_LIMIT: Final = 200
VALUATIONS_MAX: Final = 1_000
INDEX_SERIES_MAX: Final = 500
INDEX_POINTS_MAX: Final = 5_000
INDEX_REVIEW_JUMP: Final = Decimal("0.25")
INDEX_REFRESH_DAYS: Final = 7
DAYS_PER_YEAR: Final = Decimal(365)
CAGR_QUANTUM: Final = Decimal("0.01")

Basis = Literal["valuation", "reference", "acquisition"]
AssetWarning = Literal["W_ASSET_NO_VALUE", "W_INDEX_MISSING"]


@dataclass(frozen=True)
class AssetInfo:
    id: int
    asset_class: AssetClassW
    currency: str
    acquired_on: date
    acquisition_price: Money | None
    sold_on: date | None
    model: ValuationModel
    series_id: int | None
    table_key: str | None
    use_start_on: date | None
    reference_price: Money | None
    annual_rate: Pct | None  # in %, −100 < x ≤ 100 (only `fixed_rate`)
    shares: Mapping[int, Pct]  # holder_id → share_pct (empty = no holders)


@dataclass(frozen=True)
class ValuationRow:
    on: date
    value: Money
    origin: Literal["appraisal", "transaction", "own_estimate"]


class IndexSeriesView(Protocol):
    """Points of the index series, without the ones in review (`needs_review = 1`)."""

    def last_on_or_before(self, series_id: int, d: date) -> tuple[date, Decimal] | None: ...

    def points(self, series_id: int) -> Sequence[tuple[date, Decimal]]: ...


@dataclass(frozen=True)
class DepreciationRow:
    table_key: str
    valid_from_year: int
    min_years: int
    pct: Pct


@dataclass(frozen=True)
class AssetValue:
    on: date
    value: Money  # in the currency of the asset, in cents
    estimated: bool
    basis: Basis | None
    basis_on: date | None
    data_on: date | None  # the point I(d) used, if the model is `index`
    warning: AssetWarning | None


def q2(value: Decimal) -> Money:
    return value.quantize(ASSET_QUANTUM)


def use_start(asset: AssetInfo) -> date:
    """u = `use_start_on`, or `acquired_on` if NULL (SPEC 5.13.1)."""
    return asset.use_start_on if asset.use_start_on is not None else asset.acquired_on


def depreciation_pct(
    rows: Sequence[DepreciationRow], table_key: str, use_start: date, on: date
) -> Pct:
    """pct(x) of the age table (SPEC 5.13.1).

    The rows with the largest `valid_from_year` ≤ the year of `on` (or the smallest one if there
    is none); then the `pct` of the row with the largest k = `min_years` ≥ 1 such that
    on > add_months(use_start, 12 k) («more than k years»), else the row k = 0 (100 %).
    Raises `AssetError("E_ASSET_MODEL")` if the table does not exist.
    """
    table = [r for r in rows if r.table_key == table_key]
    if not table:
        raise AssetError("E_ASSET_MODEL")
    years = sorted({r.valid_from_year for r in table})
    eligible = [y for y in years if y <= on.year]
    chosen_year = eligible[-1] if eligible else years[0]
    chosen = [r for r in table if r.valid_from_year == chosen_year]
    best: DepreciationRow | None = None
    for r in chosen:
        older = r.min_years >= 1 and on > add_months(use_start, 12 * r.min_years)
        if older and (best is None or r.min_years > best.min_years):
            best = r
    if best is not None:
        return best.pct
    for r in chosen:
        if r.min_years == 0:
            return r.pct
    return HUNDRED


def _basis(
    asset: AssetInfo, valuations: Sequence[ValuationRow], on: date
) -> tuple[Basis, date, Money] | None:
    """The most recent candidate with date ≤ on; at the same date, valuation > reference >
    acquisition (SPEC 5.13.1)."""
    candidates: list[tuple[date, int, Basis, Money]] = []
    latest: ValuationRow | None = None
    for v in valuations:
        if v.on <= on and (latest is None or v.on > latest.on):
            latest = v
    if latest is not None:
        candidates.append((latest.on, 0, "valuation", latest.value))
    if asset.model == "age_table" and asset.reference_price is not None:
        u = use_start(asset)
        if u <= on:
            candidates.append((u, 1, "reference", asset.reference_price))
    if asset.acquisition_price is not None and asset.acquired_on <= on:
        candidates.append((asset.acquired_on, 2, "acquisition", asset.acquisition_price))
    if not candidates:
        return None
    b_on, _, kind, value = max(candidates, key=lambda c: (c[0], -c[1]))
    return kind, b_on, value


@in_calc_context
def asset_value(
    asset: AssetInfo,
    valuations: Sequence[ValuationRow],
    index: IndexSeriesView,
    tables: Sequence[DepreciationRow],
    on: date,
) -> AssetValue:
    """V(d) of SPEC 5.13.1, in the currency of the asset."""
    zero = Decimal("0.00")
    if on < asset.acquired_on or (asset.sold_on is not None and on >= asset.sold_on):
        return AssetValue(on, zero, False, None, None, None, None)
    basis = _basis(asset, valuations, on)
    if basis is None:
        return AssetValue(on, zero, False, None, None, None, "W_ASSET_NO_VALUE")
    kind, b_on, b_value = basis
    estimated = asset.model != "none" and on > b_on
    if asset.model == "index":
        if asset.series_id is None:
            raise AssetError("E_ASSET_MODEL")
        at_d = index.last_on_or_before(asset.series_id, on)
        at_b = index.last_on_or_before(asset.series_id, b_on)
        if at_d is None or at_b is None:
            return AssetValue(on, q2(b_value), False, kind, b_on, None, "W_INDEX_MISSING")
        factor = at_d[1] / at_b[1]
        return AssetValue(on, q2(b_value * factor), estimated, kind, b_on, at_d[0], None)
    if asset.model == "age_table":
        if asset.table_key is None:
            raise AssetError("E_ASSET_MODEL")
        u = use_start(asset)
        factor = depreciation_pct(tables, asset.table_key, u, on) / depreciation_pct(
            tables, asset.table_key, u, b_on
        )
    elif asset.model == "fixed_rate":
        if asset.annual_rate is None:
            raise AssetError("E_ASSET_MODEL")
        t = asset.annual_rate / HUNDRED
        if not -ONE < t <= ONE:
            raise AssetError("E_ASSET_MODEL")
        exponent = Decimal((on - b_on).days) / DAYS_PER_YEAR
        factor = (ONE + t) ** exponent if exponent != 0 else ONE
    else:
        factor = ONE
    return AssetValue(on, q2(b_value * factor), estimated, kind, b_on, None, None)


@in_calc_context
def series_cagr(points: Sequence[tuple[date, Decimal]], years: Literal[5, 10]) -> Decimal | None:
    """Historical mean annual rate of a series, in % with 2 decimals (SPEC 5.13.1):
    (p_L / p_0)^(1/a) − 1 with the last point p_L (date L) and the point dated exactly
    add_months(L, −12 a). None («not computable») without that point. A historical figure,
    never a forecast."""
    if years not in (5, 10) or not points:
        return None
    ordered = sorted(points)
    last_on, last = ordered[-1]
    start_on = add_months(last_on, -12 * years)
    first = next((v for d, v in ordered if d == start_on), None)
    if first is None or first <= 0 or last <= 0:
        return None
    rate = (last / first) ** (ONE / Decimal(years)) - ONE
    return (rate * HUNDRED).quantize(CAGR_QUANTUM)


__all__ = [
    "ASSET_LIMIT",
    "INDEX_POINTS_MAX",
    "INDEX_REFRESH_DAYS",
    "INDEX_REVIEW_JUMP",
    "INDEX_SERIES_MAX",
    "VALUATIONS_MAX",
    "AssetInfo",
    "AssetValue",
    "DepreciationRow",
    "IndexSeriesView",
    "ValuationRow",
    "asset_value",
    "depreciation_pct",
    "series_cagr",
    "use_start",
]
