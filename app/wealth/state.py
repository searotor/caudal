"""Assets, loans and index points read once, for the screens that value them on many days."""

from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.advances.splits import AdvancesState, load_advances
from app.core.calc.assets import AssetInfo, DepreciationRow, ValuationRow
from app.core.calc.loans import Schedule, outstanding
from app.core.calc.model import FxMissing, FxSeries
from app.core.calc.networth import LoanAssetShare
from app.db import models as m
from app.db.repository import base_currency, load_fx_series
from app.wealth.common import asset_info, loan_schedules


class IndexPoints:
    """`IndexSeriesView` over the points in use (never the ones in review)."""

    def __init__(self, series: dict[int, list[tuple[date, Decimal]]]) -> None:
        self._series = series
        self._dates = {k: [d for d, _ in v] for k, v in series.items()}

    def last_on_or_before(self, series_id: int, d: date) -> tuple[date, Decimal] | None:
        i = bisect_right(self._dates.get(series_id, []), d)
        return None if i == 0 else self._series[series_id][i - 1]

    def points(self, series_id: int) -> Sequence[tuple[date, Decimal]]:
        return self._series.get(series_id, [])


@dataclass
class WealthState:
    assets: dict[int, AssetInfo]
    valuations: dict[int, list[ValuationRow]]
    index: IndexPoints
    tables: Sequence[DepreciationRow]
    loans: dict[int, m.Loan]
    schedules: dict[int, Schedule]
    loan_assets: dict[int, list[LoanAssetShare]]
    loan_holders: dict[int, dict[int, Decimal]]
    base_currency: str
    fx: FxSeries
    advances: AdvancesState = field(default_factory=AdvancesState)

    def outstanding(self, loan_id: int, on: date) -> Decimal:
        return outstanding(self.schedules[loan_id], on)

    def convert(self, amount: Decimal, source: str, target: str, on: date) -> Decimal | None:
        """`amount` in `target` with the rates on or before `on`, in cents; None without one."""
        if source == target or amount == 0:
            return amount
        try:
            rates = [
                Decimal(1) if c == self.base_currency else self.fx.to_base(c, on)[1]
                for c in (source, target)
            ]
        except FxMissing:
            return None
        return (amount * rates[0] / rates[1]).quantize(Decimal("0.01"))

    def to_base(self, amount: Decimal, currency: str, on: date) -> Decimal | None:
        return self.convert(amount, currency, self.base_currency, on)


def load_wealth(session: Session, today: date, *, only_asset: int | None = None) -> WealthState:
    """Everything needed to value the assets and the debts. With `only_asset`, only the loans of
    that asset and the assets those loans also pay for (their value weighs the split)."""
    links = list(session.scalars(select(m.LoanAsset)))
    loan_ids: set[int] | None = None
    asset_ids: set[int] | None = None
    if only_asset is not None:
        loan_ids = {x.loan_id for x in links if x.asset_id == only_asset}
        asset_ids = {only_asset} | {x.asset_id for x in links if x.loan_id in loan_ids}
    asset_query = select(m.Asset)
    loan_query = select(m.Loan)
    if asset_ids is not None and loan_ids is not None:
        asset_query = asset_query.where(m.Asset.id.in_(asset_ids))
        loan_query = loan_query.where(m.Loan.id.in_(loan_ids))
    holders: dict[int, dict[int, Decimal]] = defaultdict(dict)
    for h in session.scalars(select(m.AssetHolder)):
        holders[h.asset_id][h.holder_id] = h.share_pct
    assets = {
        r.id: asset_info(r, holders.get(r.id, {}))
        for r in session.scalars(asset_query.order_by(m.Asset.id))
    }
    valuations: dict[int, list[ValuationRow]] = defaultdict(list)
    for v in session.scalars(
        select(m.AssetValuation)
        .where(m.AssetValuation.asset_id.in_(assets))
        .order_by(m.AssetValuation.on_date)
    ):
        valuations[v.asset_id].append(ValuationRow(v.on_date, v.value, v.origin.value))
    series_ids = {a.series_id for a in assets.values() if a.series_id is not None}
    points: dict[int, list[tuple[date, Decimal]]] = defaultdict(list)
    for series_id, on, value in session.execute(
        select(m.ValueIndex.series_id, m.ValueIndex.on_date, m.ValueIndex.value)
        .where(m.ValueIndex.series_id.in_(series_ids), m.ValueIndex.needs_review.is_(False))
        .order_by(m.ValueIndex.series_id, m.ValueIndex.on_date)
    ):
        points[series_id].append((on, value))
    tables = [
        DepreciationRow(t.table_key, t.valid_from_year, t.min_years, t.pct)
        for t in session.scalars(select(m.DepreciationTableRow))
    ]
    loans = {r.id: r for r in session.scalars(loan_query.order_by(m.Loan.id))}
    loan_assets: dict[int, list[LoanAssetShare]] = defaultdict(list)
    for x in links:
        if x.loan_id in loans and x.asset_id in assets:
            loan_assets[x.loan_id].append(LoanAssetShare(x.loan_id, x.asset_id, x.share_pct))
    loan_holders: dict[int, dict[int, Decimal]] = defaultdict(dict)
    for lh in session.scalars(select(m.LoanHolder)):
        loan_holders[lh.loan_id][lh.holder_id] = lh.share_pct
    base = base_currency(session)
    return WealthState(
        assets=assets,
        valuations=dict(valuations),
        index=IndexPoints(dict(points)),
        tables=tables,
        loans=loans,
        schedules=loan_schedules(session, today, list(loans.values())),
        loan_assets=dict(loan_assets),
        loan_holders=dict(loan_holders),
        base_currency=base,
        fx=load_fx_series(session, base),
        # the card of one asset does not look at the net worth
        advances=AdvancesState() if only_asset is not None else load_advances(session),
    )
