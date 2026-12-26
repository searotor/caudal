"""Assets and their valuations (SPEC 5.13.1, 5.13.6, 8.4 quater)."""

from __future__ import annotations

import builtins
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.calc.assets import (
    ASSET_LIMIT,
    VALUATIONS_MAX,
    AssetValue,
    asset_value,
    series_cagr,
)
from app.core.calc.cashflow import add_months, month_end
from app.core.calc.networth import allocate_debt
from app.core.roles import require_admin, require_viewer
from app.core.textcheck import PlainText
from app.core.types import Actor
from app.db import models as m
from app.db.audit import AuditAction, acting_as, write_audit
from app.db.clock import local_today_factory
from app.forecast.present import money
from app.wealth.common import check_cents, check_holders
from app.wealth.errors import WealthError
from app.wealth.loans import MIN_DAY, HolderShareIn, pct_text
from app.wealth.state import WealthState, load_wealth

SPANS: Final = {"1y": 12, "5y": 60, "all": None}
SERIES_POINTS_MAX: Final = 400

_SUBTYPES: Final = {
    "real_estate": {"home", "second_home", "commercial", "garage", "storage", "land", "other"},
    "vehicle": {"car", "motorcycle", "boat", "other"},
    "other": {"other"},
}


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, str_strip_whitespace=True)


_Amount = Field(default=None, gt=0, lt=Decimal("1e15"), max_digits=19, decimal_places=4)


class AssetInput(_In):
    name: PlainText = Field(min_length=1, max_length=80)
    asset_class: Literal["real_estate", "vehicle", "other"]
    subtype: Literal[
        "home", "second_home", "commercial", "garage", "storage", "land", "car",
        "motorcycle", "boat", "other",
    ]  # fmt: skip
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    acquired_on: date
    acquisition_price: Decimal | None = _Amount
    model: Literal["index", "age_table", "fixed_rate", "none"]
    series_id: int | None = Field(default=None, ge=1, le=2**62)
    table_key: str | None = Field(default=None, pattern=r"^[a-z0-9_]{1,40}$")
    use_start_on: date | None = None
    reference_price: Decimal | None = _Amount
    annual_rate_pct: Decimal | None = Field(
        default=None, gt=-100, le=100, max_digits=9, decimal_places=4
    )
    holders: list[HolderShareIn] = Field(default_factory=list, max_length=20)


class ValuationInput(_In):
    on_date: date
    value: Decimal = Field(ge=0, lt=Decimal("1e15"), max_digits=19, decimal_places=4)
    origin: Literal["appraisal", "transaction", "own_estimate"]


def month_ends(first: date, today: date, span: str) -> list[date]:
    """End of each month from `first` (bounded by the span) and today, at most 400 points."""
    months = SPANS[span]
    start = first
    if months is not None:
        start = max(first, add_months(today, -months))
    out: list[date] = []
    day = month_end(start)
    while day < today and len(out) < SERIES_POINTS_MAX - 1:
        out.append(day)
        day = month_end(day + timedelta(days=1))
    out.append(today)
    return out


@dataclass(frozen=True)
class _Position:
    value: AssetValue
    debt: Decimal
    loans: Sequence[tuple[int, Decimal]]  # (loan_id, debt of that loan on this asset)


class AssetsService:
    def __init__(
        self, factory: sessionmaker[Session], *, today: Callable[[], date] | None = None
    ) -> None:
        self._factory = factory
        self._today = today or local_today_factory(factory)

    # ------------------------------------------------------------------ reads

    @staticmethod
    def _asset(session: Session, asset_id: int) -> m.Asset:
        row = session.get(m.Asset, asset_id)
        if row is None:
            raise WealthError("E_ASSET_NOT_FOUND")
        return row

    def _view(
        self,
        session: Session,
        row: m.Asset,
        state: WealthState,
        position: _Position,
        holders: Sequence[dict[str, Any]],
    ) -> dict[str, Any]:
        value = position.value
        debt = position.debt
        warnings: builtins.list[str] = [value.warning] if value.warning else []
        if debt > value.value and row.sold_on is None:
            warnings.append("W_ASSET_DEBT_OVER_VALUE")
        ltv = None if value.value == 0 else debt / value.value * Decimal(100)
        return {
            "id": row.id,
            "name": row.name,
            "asset_class": row.asset_class.value,
            "subtype": row.subtype.value,
            "currency": row.currency,
            "model": row.model.value,
            "value": money(value.value),
            "estimated": value.estimated,
            "basis": value.basis,
            "basis_on": value.basis_on,
            "data_on": value.data_on,
            "debt": money(debt),
            "equity": money(value.value - debt),
            "ltv": money(ltv),
            "holders": list(holders),
            "archived": row.archived_at is not None,
            "sold_on": row.sold_on,
            "warnings": warnings,
        }

    @staticmethod
    def _holders(session: Session) -> dict[int, list[dict[str, Any]]]:
        out: dict[int, list[dict[str, Any]]] = {}
        for asset_id, holder_id, name, share in session.execute(
            select(
                m.AssetHolder.asset_id,
                m.AssetHolder.holder_id,
                m.Holder.display_name,
                m.AssetHolder.share_pct,
            )
            .join(m.Holder, m.Holder.id == m.AssetHolder.holder_id)
            .order_by(m.AssetHolder.holder_id)
        ):
            out.setdefault(asset_id, []).append(
                {"holder_id": holder_id, "name": name, "share_pct": pct_text(share)}
            )
        return out

    @staticmethod
    def _positions(state: WealthState, on: date) -> dict[int, _Position]:
        """Value and associated debt of every asset at `on`, both in the asset currency. A debt
        in another currency without a rate is left out."""
        values = {
            aid: asset_value(info, state.valuations.get(aid, []), state.index, state.tables, on)
            for aid, info in state.assets.items()
        }
        debts: dict[int, Decimal] = {}
        parts: dict[int, list[tuple[int, Decimal]]] = {}
        for loan_id, shares in state.loan_assets.items():
            schedule = state.schedules.get(loan_id)
            if schedule is None:
                continue
            total = state.outstanding(loan_id, on)
            weights = {}
            for share in shares:
                info = state.assets[share.asset_id]
                base = state.to_base(values[share.asset_id].value, info.currency, on)
                weights[share.asset_id] = Decimal(0) if base is None else base
            for asset_id, part in allocate_debt(total, shares, weights).items():
                converted = state.convert(
                    part, schedule.terms.currency, state.assets[asset_id].currency, on
                )
                if converted is None:
                    continue
                debts[asset_id] = debts.get(asset_id, Decimal(0)) + converted
                parts.setdefault(asset_id, []).append((loan_id, converted))
        return {
            aid: _Position(value, debts.get(aid, Decimal(0)), parts.get(aid, []))
            for aid, value in values.items()
        }

    def list(
        self,
        actor: Actor,
        *,
        on: date | None = None,
        asset_class: str | None = None,
        archived: bool = False,
    ) -> builtins.list[dict[str, Any]]:
        require_viewer(actor)
        day = on or self._today()
        with self._factory() as session:
            state = load_wealth(session, self._today())
            positions = self._positions(state, day)
            holders = self._holders(session)
            query = select(m.Asset).order_by(m.Asset.id)
            if asset_class is not None:
                query = query.where(m.Asset.asset_class == m.AssetClass(asset_class))
            if not archived:
                query = query.where(m.Asset.archived_at.is_(None))
            return [
                self._view(session, row, state, positions[row.id], holders.get(row.id, []))
                for row in session.scalars(query)
            ]

    def detail(self, actor: Actor, asset_id: int) -> dict[str, Any]:
        require_viewer(actor)
        today = self._today()
        with self._factory() as session:
            row = self._asset(session, asset_id)
            state = load_wealth(session, today)
            position = self._positions(state, today)[asset_id]
            view = self._view(
                session, row, state, position, self._holders(session).get(asset_id, [])
            )
            series_name = None
            points: Sequence[tuple[date, Decimal]] = []
            if row.series_id is not None:
                series = session.get(m.ValueSeries, row.series_id)
                series_name = None if series is None else series.name
                points = state.index.points(row.series_id)
            valuations = session.scalars(
                select(m.AssetValuation)
                .where(m.AssetValuation.asset_id == asset_id)
                .order_by(m.AssetValuation.on_date.desc())
            )
            shares = {
                loan_id: share
                for loan_id, share in session.execute(
                    select(m.LoanAsset.loan_id, m.LoanAsset.share_pct).where(
                        m.LoanAsset.asset_id == asset_id
                    )
                )
            }
            debt_by_loan = dict(position.loans)
            loans = session.execute(
                select(m.Loan.id, m.Loan.name).where(m.Loan.id.in_(shares)).order_by(m.Loan.id)
            )
            return {
                **view,
                "acquired_on": row.acquired_on,
                "acquisition_price": money(row.acquisition_price),
                "series_id": row.series_id,
                "series_name": series_name,
                "table_key": row.table_key,
                "annual_rate_pct": pct_text(row.annual_rate_pct),
                "use_start_on": row.use_start_on,
                "reference_price": money(row.reference_price),
                "sale_price": money(row.sale_price),
                "cagr_5": money(series_cagr(points, 5)),
                "cagr_10": money(series_cagr(points, 10)),
                "valuations": [
                    {
                        "id": v.id,
                        "on_date": v.on_date,
                        "value": money(v.value),
                        "origin": v.origin.value,
                    }
                    for v in valuations
                ],
                "loans": [
                    {
                        "loan_id": i,
                        "name": name,
                        "share_pct": pct_text(shares[i]),
                        "debt": money(debt_by_loan.get(i, Decimal(0))),
                        "currency": row.currency,
                    }
                    for i, name in loans
                ],
            }

    def series(self, actor: Actor, asset_id: int, span: str) -> dict[str, Any]:
        require_viewer(actor)
        if span not in SPANS:
            raise WealthError("E_VALIDATION", field="range")
        today = self._today()
        with self._factory() as session:
            row = self._asset(session, asset_id)
            state = load_wealth(session, today, only_asset=asset_id)
        points = []
        for day in month_ends(row.acquired_on, today, span):
            position = self._positions(state, day)[asset_id]
            value = position.value
            points.append(
                {
                    "date": day,
                    "value": money(value.value),
                    "debt": money(position.debt),
                    "equity": money(value.value - position.debt),
                    "estimated": value.estimated,
                }
            )
        return {"currency": row.currency, "points": points}

    # ------------------------------------------------------------------ writes

    def _validate(self, session: Session, data: AssetInput, asset_id: int | None) -> None:
        today = self._today()
        other = select(m.Asset.id).where(func.lower(m.Asset.name) == data.name.lower())
        if asset_id is not None:
            other = other.where(m.Asset.id != asset_id)
        if session.scalar(other.limit(1)) is not None:
            raise WealthError("E_NAME_CONFLICT", field="name")
        if data.subtype not in _SUBTYPES[data.asset_class]:
            raise WealthError("E_ASSET_SUBTYPE", field="subtype")
        check_cents(data.acquisition_price, "E_ASSET_AMOUNT_SCALE")
        check_cents(data.reference_price, "E_ASSET_AMOUNT_SCALE")
        if not MIN_DAY <= data.acquired_on <= add_months(today, 12):
            raise WealthError("E_ASSET_DATE", field="acquired_on")
        if data.use_start_on is not None and not MIN_DAY <= data.use_start_on <= data.acquired_on:
            raise WealthError("E_ASSET_DATE", field="use_start_on")
        model = data.model
        if (
            (data.series_id is not None) != (model == "index")
            or (data.table_key is not None) != (model == "age_table")
            or (data.annual_rate_pct is not None) != (model == "fixed_rate")
            or (model != "age_table" and data.reference_price is not None)
            or (model != "age_table" and data.use_start_on is not None)
            or (model == "index" and data.asset_class != "real_estate")
            or (model == "age_table" and data.asset_class != "vehicle")
        ):
            raise WealthError("E_ASSET_MODEL", field="model")
        if data.series_id is not None and session.get(m.ValueSeries, data.series_id) is None:
            raise WealthError("E_SERIES_NOT_FOUND", field="series_id")
        if data.table_key is not None and (
            session.scalar(
                select(m.DepreciationTableRow.min_years)
                .where(m.DepreciationTableRow.table_key == data.table_key)
                .limit(1)
            )
            is None
        ):
            raise WealthError("E_ASSET_MODEL", field="table_key")
        check_holders(session, [(h.holder_id, h.share_pct) for h in data.holders])

    @staticmethod
    def _assign(row: m.Asset, data: AssetInput) -> None:
        values = data.model_dump(exclude={"holders"})
        values["asset_class"] = m.AssetClass(data.asset_class)
        values["subtype"] = m.AssetSubtype(data.subtype)
        values["model"] = m.ValuationModelKind(data.model)
        for key, value in values.items():
            setattr(row, key, value)

    @staticmethod
    def _set_holders(session: Session, asset_id: int, data: AssetInput) -> None:
        current = {
            h.holder_id: h
            for h in session.scalars(
                select(m.AssetHolder).where(m.AssetHolder.asset_id == asset_id)
            )
        }
        for share in data.holders:
            row = current.pop(share.holder_id, None)
            if row is None:
                session.add(
                    m.AssetHolder(
                        asset_id=asset_id, holder_id=share.holder_id, share_pct=share.share_pct
                    )
                )
            elif row.share_pct != share.share_pct:
                row.share_pct = share.share_pct
        for row in current.values():
            session.delete(row)

    def create(self, data: AssetInput, actor: Actor) -> int:
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            total = session.scalar(select(func.count()).select_from(m.Asset))
            if (total or 0) >= ASSET_LIMIT:
                raise WealthError("E_ASSET_LIMIT")
            self._validate(session, data, None)
            row = m.Asset()
            self._assign(row, data)
            session.add(row)
            session.flush()
            self._set_holders(session, row.id, data)
            return row.id

    def update(self, asset_id: int, data: AssetInput, actor: Actor) -> None:
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            row = self._asset(session, asset_id)
            self._validate(session, data, asset_id)
            if row.sold_on is not None and data.acquired_on > row.sold_on:
                raise WealthError("E_ASSET_DATE", field="acquired_on")
            self._assign(row, data)
            self._set_holders(session, asset_id, data)

    def sell(
        self,
        asset_id: int,
        sold_on: date,
        sale_price: Decimal | None,
        *,
        unlink: bool,
        actor: Actor,
    ) -> None:
        require_admin(actor)
        check_cents(sale_price, "E_ASSET_AMOUNT_SCALE")
        if sale_price is not None and sale_price < 0:
            raise WealthError("E_ASSET_AMOUNT_SCALE", field="sale_price")
        today = self._today()
        with acting_as(actor), self._factory.begin() as session:
            row = self._asset(session, asset_id)
            if not row.acquired_on <= sold_on <= today:
                raise WealthError("E_ASSET_DATE", field="sold_on")
            links = list(
                session.scalars(select(m.LoanAsset).where(m.LoanAsset.asset_id == asset_id))
            )
            if links:
                state = load_wealth(session, today, only_asset=asset_id)
                position = self._positions(state, sold_on)[asset_id]
                if position.debt > 0 and not unlink:
                    raise WealthError("E_ASSET_HAS_DEBT")
                if unlink:
                    for link in links:
                        self._unlink(session, link)
            row.sold_on, row.sale_price = sold_on, sale_price
            write_audit(
                session.connection(),
                AuditAction.ASSET_SELL,
                object_type="asset",
                object_id=asset_id,
                detail={
                    "date": int(sold_on.strftime("%Y%m%d")),
                    "unlinked": len(links) if unlink else 0,
                },
                actor=actor,
            )

    @staticmethod
    def _unlink(session: Session, link: m.LoanAsset) -> None:
        """Remove an asset from a loan; explicit shares of the others are dropped (in proportion
        to their value again), because they no longer add up to 100."""
        loan_id = link.loan_id
        explicit = link.share_pct is not None
        session.delete(link)
        session.flush()
        if explicit:
            for other in session.scalars(select(m.LoanAsset).where(m.LoanAsset.loan_id == loan_id)):
                other.share_pct = None

    def archive(self, asset_id: int, actor: Actor, *, archived: bool = True) -> None:
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            row = self._asset(session, asset_id)
            if not archived:
                row.archived_at = None
            elif row.archived_at is None:
                row.archived_at = datetime.now().astimezone().isoformat(timespec="seconds")

    def delete(self, asset_id: int, actor: Actor) -> None:
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            row = self._asset(session, asset_id)
            if session.scalar(
                select(m.LoanAsset.loan_id).where(m.LoanAsset.asset_id == asset_id).limit(1)
            ):
                raise WealthError("E_ASSET_HAS_DEBT")
            session.delete(row)

    def set_valuation(
        self,
        asset_id: int,
        data: ValuationInput,
        actor: Actor,
        *,
        valuation_id: int | None = None,
    ) -> int:
        require_admin(actor)
        check_cents(data.value, "E_ASSET_AMOUNT_SCALE")
        with acting_as(actor), self._factory.begin() as session:
            asset = self._asset(session, asset_id)
            if not MIN_DAY <= data.on_date <= self._today():
                raise WealthError("E_ASSET_DATE", field="on_date")
            clash = session.scalar(
                select(m.AssetValuation.id).where(
                    m.AssetValuation.asset_id == asset.id,
                    m.AssetValuation.on_date == data.on_date,
                )
            )
            if clash is not None and clash != valuation_id:
                raise WealthError("E_DUPLICATE", field="on_date")
            if valuation_id is None:
                total = session.scalar(
                    select(func.count())
                    .select_from(m.AssetValuation)
                    .where(m.AssetValuation.asset_id == asset_id)
                )
                if (total or 0) >= VALUATIONS_MAX:
                    raise WealthError("E_VALUATIONS_LIMIT")
                row = m.AssetValuation(asset_id=asset_id)
                session.add(row)
            else:
                row = self._valuation(session, asset_id, valuation_id)
            row.on_date, row.value = data.on_date, data.value
            row.origin = m.ValuationOrigin(data.origin)
            session.flush()
            return row.id

    @staticmethod
    def _valuation(session: Session, asset_id: int, valuation_id: int) -> m.AssetValuation:
        row = session.get(m.AssetValuation, valuation_id)
        if row is None or row.asset_id != asset_id:
            raise WealthError("E_VALUATION_NOT_FOUND")
        return row

    def delete_valuation(self, asset_id: int, valuation_id: int, actor: Actor) -> None:
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            session.delete(self._valuation(session, asset_id, valuation_id))


__all__ = ["AssetInput", "AssetsService", "ValuationInput", "month_ends"]
