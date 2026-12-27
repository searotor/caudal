"""Net worth with assets and debts (SPEC 5.13.6): the screen, its series, and the figures of the
summary, the reports and the MQTT sensors. Values with the pure functions of `core.calc`."""

from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from typing import Any, Protocol

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.advances.splits import load_advances
from app.core.calc import Calculator
from app.core.calc.assets import AssetInfo, AssetValue, asset_value
from app.core.calc.fx_gaps import FxGaps
from app.core.calc.loans import next_review
from app.core.calc.model import AssetClassW
from app.core.calc.networth import (
    NetWorthPoint,
    asset_positions,
    holder_net_worth,
    net_worth,
)
from app.core.roles import require_viewer
from app.core.types import Actor, Scope, ScopeKind
from app.db import models as m
from app.db.clock import local_today_factory
from app.db.repository import balance_date, base_currency, load_fx_series
from app.forecast.present import money
from app.wealth.assets import month_ends
from app.wealth.errors import WealthError
from app.wealth.links import LoanLinksService
from app.wealth.state import WealthState, load_wealth

ZERO = Decimal(0)
CLASSES: tuple[AssetClassW, ...] = ("real_estate", "vehicle", "other")


class _Engine(Protocol):
    @property
    def today(self) -> date: ...

    @property
    def calc(self) -> Calculator: ...

    @property
    def gaps(self) -> FxGaps: ...


@dataclass
class WealthDay:
    """The assets and debts of one day, without the ones that lack an exchange rate."""

    values: dict[int, AssetValue]
    assets: dict[int, tuple[AssetInfo, Decimal]]  # asset_id -> (info, V)
    debts: dict[int, tuple[str, Decimal]]  # loan_id -> (currency, D)
    advances: Decimal = ZERO  # pending of the advances to justify, in the base currency
    fx_missing: bool = False
    warnings: list[str] = field(default_factory=list)


def wealth_day(state: WealthState, on: date) -> WealthDay:
    out = WealthDay({}, {}, {})
    for aid, info in state.assets.items():
        value = asset_value(info, state.valuations.get(aid, []), state.index, state.tables, on)
        out.values[aid] = value
        if value.value != 0 and state.to_base(value.value, info.currency, on) is None:
            out.fx_missing = True
            continue
        out.assets[aid] = (info, value.value)
    for loan_id, schedule in state.schedules.items():
        debt = state.outstanding(loan_id, on)
        currency = schedule.terms.currency
        if debt != 0 and state.to_base(debt, currency, on) is None:
            out.fx_missing = True
            continue
        out.debts[loan_id] = (currency, debt)
    out.advances, missing = state.advances.pending(on, state.base_currency, state.fx)
    out.fx_missing = out.fx_missing or missing
    return out


def point(state: WealthState, day: WealthDay, on: date, financial: Decimal) -> NetWorthPoint:
    return net_worth(
        on, financial, day.assets, day.debts, state.base_currency, state.fx, day.advances
    )


def _has_property(session: Session) -> bool:
    return bool(
        session.scalar(select(m.Asset.id).limit(1)) or session.scalar(select(m.Loan.id).limit(1))
    )


def has_wealth(session: Session) -> bool:
    """Something besides the accounts counts, or counted one day, in the net worth."""
    return _has_property(session) or bool(
        session.scalar(select(m.AdvanceItem.movement_id).limit(1))
    )


def _without_gaps(state: WealthState, accounts: Collection[int]) -> WealthState:
    return replace(state, advances=state.advances.without(accounts))


class NetWorthService:
    def __init__(
        self,
        factory: sessionmaker[Session],
        engine: Callable[[Actor], _Engine] | None = None,
        *,
        today: Callable[[], date] | None = None,
    ) -> None:
        self._factory = factory
        self._engine = engine
        self._today = today or local_today_factory(factory)
        self._links = LoanLinksService(factory, today=self._today)

    def _engine_for(self, actor: Actor) -> _Engine:
        if self._engine is None:  # pragma: no cover - only `summary` is used without one
            raise RuntimeError("no calculation engine")
        return self._engine(actor)

    @staticmethod
    def _scope(holder_id: int | None) -> Scope:
        if holder_id is None:
            return Scope(ScopeKind.HOUSEHOLD)
        return Scope(ScopeKind.HOLDER, holder_id)

    def today(self, actor: Actor, *, holder_id: int | None = None) -> dict[str, Any]:
        require_viewer(actor)
        engine = self._engine_for(actor)
        day_on = engine.today
        financial = engine.calc.value(self._scope(holder_id), day_on)
        with self._factory() as session:
            if holder_id is not None and session.get(m.Holder, holder_id) is None:
                raise WealthError("E_HOLDER_NOT_FOUND")
            state = load_wealth(session, self._today())
            state = _without_gaps(state, engine.gaps.account_ids)
            names = {i: n for i, n in session.execute(select(m.Asset.id, m.Asset.name))}
            loan_names = {i: n for i, n in session.execute(select(m.Loan.id, m.Loan.name))}
        day = wealth_day(state, day_on)
        base = state.base_currency
        shares = [s for rows in state.loan_assets.values() for s in rows]
        positions = asset_positions(day_on, day.assets, day.debts, base, state.fx, shares)
        by_class: dict[AssetClassW, Decimal] = {c: ZERO for c in CLASSES}
        debts = ZERO
        advances = day.advances
        if holder_id is None:
            total = point(state, day, day_on, financial)
            net = total.net
            by_class = {c: total.assets_by_class.get(c, ZERO) for c in CLASSES}
            debts = total.debts
        else:
            advances, _missing = state.advances.pending(day_on, base, state.fx, holder_id)
            net = holder_net_worth(
                day_on,
                holder_id,
                financial,
                day.assets,
                day.debts,
                state.loan_holders,
                base,
                state.fx,
                advances,
            )
            for info, value in day.assets.values():
                share = info.shares.get(holder_id)
                converted = state.to_base(value, info.currency, day_on)
                if share and converted is not None:
                    by_class[info.asset_class] += share / Decimal(100) * converted
            for loan_id, (currency, debt) in day.debts.items():
                share = state.loan_holders.get(loan_id, {}).get(holder_id)
                converted = state.to_base(debt, currency, day_on)
                if share and converted is not None:
                    debts += share / Decimal(100) * converted
        warnings = ["E_FX_MISSING"] if day.fx_missing or engine.gaps else []
        warnings += sorted({v.warning for v in day.values.values() if v.warning})
        if any(p.over_value for p in positions):
            warnings.append("W_ASSET_DEBT_OVER_VALUE")
        items = []
        for p in positions:
            info = state.assets[p.asset_id]
            if holder_id is not None and not info.shares.get(holder_id):
                continue
            if p.value_base == 0 and p.debt_base == 0:
                continue
            items.append(
                {
                    "id": p.asset_id,
                    "name": names[p.asset_id],
                    "value": money(p.value_base),
                    "estimated": day.values[p.asset_id].estimated,
                    "debt": money(p.debt_base),
                    "equity": money(p.equity_base),
                    "ltv": money(p.ltv),
                    "over_value": p.over_value,
                }
            )
        loans = []
        for loan_id, (currency, debt) in day.debts.items():
            if debt == 0 or (
                holder_id is not None and not state.loan_holders.get(loan_id, {}).get(holder_id)
            ):
                continue
            principal = state.loans[loan_id].principal
            loans.append(
                {
                    "id": loan_id,
                    "name": loan_names[loan_id],
                    "outstanding": money(debt),
                    "currency": currency,
                    "amortized_pct": money((principal - debt) / principal * Decimal(100)),
                }
            )
        return {
            "currency": base,
            "holder": holder_id,
            "financial": money(financial),
            "assets_by_class": {c: money(v) for c, v in by_class.items() if v != 0},
            "debts": money(debts),
            # only while something is pending
            **({"advances": money(advances)} if advances != 0 else {}),
            "net": money(net),
            "assets": items,
            "loans": loans,
            "warnings": warnings,
        }

    def series(self, actor: Actor, span: str, *, holder_id: int | None = None) -> dict[str, Any]:
        require_viewer(actor)
        if span not in ("1y", "5y", "all"):
            raise WealthError("E_VALIDATION", field="range")
        engine = self._engine_for(actor)
        with self._factory() as session:
            if holder_id is not None and session.get(m.Holder, holder_id) is None:
                raise WealthError("E_HOLDER_NOT_FOUND")
            state = load_wealth(session, self._today())
            state = _without_gaps(state, engine.gaps.account_ids)
            firsts = [
                session.scalar(select(func.min(balance_date()))),
                session.scalar(select(func.min(m.Asset.acquired_on))),
                session.scalar(select(func.min(m.Loan.signed_on))),
            ]
        first = min((d for d in firsts if d is not None), default=engine.today)
        scope = self._scope(holder_id)
        points = []
        for on in month_ends(first, engine.today, span):
            financial = engine.calc.value(scope, on)
            day = wealth_day(state, on)
            advances = day.advances
            if holder_id is None:
                total = point(state, day, on, financial)
                assets = financial + sum(total.assets_by_class.values(), ZERO)
                debts, net = total.debts, total.net
            else:
                advances, _missing = state.advances.pending(
                    on, state.base_currency, state.fx, holder_id
                )
                net = holder_net_worth(
                    on,
                    holder_id,
                    financial,
                    day.assets,
                    day.debts,
                    state.loan_holders,
                    state.base_currency,
                    state.fx,
                    advances,
                )
                debts = sum(
                    (
                        state.loan_holders.get(i, {}).get(holder_id, ZERO)
                        / Decimal(100)
                        * (state.to_base(debt, currency, on) or ZERO)
                        for i, (currency, debt) in day.debts.items()
                    ),
                    ZERO,
                )
                assets = net + debts + advances
            points.append(
                {
                    "date": on,
                    "assets": money(assets),
                    "debts": money(debts),
                    **({"advances": money(advances)} if advances != 0 else {}),
                    "net": money(net),
                }
            )
        return {
            "currency": state.base_currency,
            "points": points,
            "warnings": ["E_FX_MISSING"] if engine.gaps else [],
        }

    # ------------------------------------------------------------------ for other consumers

    def advances_by_holder(
        self, on: date, holders: Collection[int], *, left_out: Collection[int] = ()
    ) -> dict[int, Decimal]:
        """What is pending of the advances in the accounts of each holder, in the base currency
        and not rounded. The caller has already checked the level."""
        with self._factory() as session:
            advances = load_advances(session).without(left_out)
            if not advances.items:
                return {}
            base = base_currency(session)
            fx = load_fx_series(session, base)
        return {h: advances.pending(on, base, fx, h)[0] for h in holders}

    def summary(
        self, on: date, financial: Decimal, *, left_out: Collection[int] = ()
    ) -> dict[str, Any]:
        """Figures and notices of the summary page and of the sensors (no names: ``about``
        holds the ids that each notice is about). ``left_out``: the accounts that `financial`
        leaves out for lack of a rate. The caller has already checked the level."""
        today = self._today()
        with self._factory() as session:
            review = session.scalar(
                select(func.count())
                .select_from(m.ValueIndex)
                .where(m.ValueIndex.needs_review.is_(True))
            )
            if not has_wealth(session):
                return {
                    "wealth": None,
                    "net_worth_total": financial,
                    "loans_outstanding": ZERO,
                    "days_to_rate_review": None,
                    "warnings": {"index_points_in_review": review} if review else {},
                    "about": {},
                }
            owns = _has_property(session)
            state = _without_gaps(load_wealth(session, today), left_out)
            unlinked = self._links.recent_unlinked(session, today)
        day = wealth_day(state, on)
        total = point(state, day, on, financial)
        shares = [s for rows in state.loan_assets.values() for s in rows]
        positions = asset_positions(
            on, day.assets, day.debts, state.base_currency, state.fx, shares
        )
        soon: list[int] = []
        missing: list[int] = []
        days: list[int] = []
        for loan_id, schedule in state.schedules.items():
            row = state.loans[loan_id]
            if row.archived_at is not None:
                continue
            if "W_LOAN_REVIEW_MISSING" in schedule.warnings:
                missing.append(loan_id)
            found = next_review(schedule, today)
            if found is None:
                continue
            left = (found.on - today).days
            days.append(left)
            if row.review_notice_days is not None and left <= row.review_notice_days:
                soon.append(loan_id)
        # early repayments are linked in the events of their loan, installments in their own screen
        elsewhere = {d.loan_id for d in unlinked}
        if any(d.kind == "installment" for d in unlinked) or len(elsewhere) != 1:
            elsewhere = set()
        about = {
            "loan_review_soon": soon,
            "loan_review_missing": missing,
            "asset_debt_over_value": [p.asset_id for p in positions if p.over_value],
        }
        warnings: dict[str, Any] = {
            **{code: bool(ids) for code, ids in about.items()},
            "loan_payments_unlinked": len(unlinked),
            **({"loan_events_unlinked": next(iter(elsewhere))} if elsewhere else {}),
            "index_points_in_review": review or 0,
        }
        return {
            "wealth": {
                "net_worth": money(total.net),
                "assets": money(sum(total.assets_by_class.values(), ZERO)),
                "debts": money(total.debts),
                **({"advances": money(total.advances)} if total.advances != 0 else {}),
            }
            if owns or total.advances != 0
            else None,
            "net_worth_total": total.net,
            "loans_outstanding": total.debts,
            "days_to_rate_review": min(days) if days else None,
            "warnings": {k: v for k, v in warnings.items() if v},
            "about": about,
        }


__all__ = [
    "NetWorthService",
    "WealthDay",
    "has_wealth",
    "point",
    "wealth_day",
]
