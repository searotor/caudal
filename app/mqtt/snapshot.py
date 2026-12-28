"""The aggregates that leave the application (SPEC 8.5 ``AggregateSnapshot``).

This is the only structure the publisher receives: totals, one total per holder (keyed by the
holder's ``sensor_slug``), the return and gain of the year, liquidity, planned expenses, the two
savings figures and two dates. The values come from the existing services: the performance
engine (``Calculator.summary`` and ``value``) and ``CashflowService``.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Final

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.cashflow.headline import last_month_savings
from app.cashflow.service import CashflowService
from app.core.calc import Calculator
from app.core.calc.flags import Flag
from app.core.calc.fx_gaps import FxGaps, tolerant_calculator
from app.core.calc.model import Ledger
from app.core.types import Money, Scope, ScopeKind
from app.db import models as m
from app.db.clock import local_today_factory
from app.db.repository import SqlLedgerRepository, liquidity_horizon_months
from app.wealth.forecast import forecast_loans, liquidity_with_loans
from app.wealth.networth import NetWorthService

HOUSEHOLD: Final = Scope(ScopeKind.HOUSEHOLD)
ZERO: Final = Decimal(0)


@dataclass(frozen=True, slots=True)
class PriceMove:
    """The last move of one instrument's valid price; the instrument itself is not kept."""

    pct: Decimal  # (latest - previous) / previous * 100, unrounded
    on_date: date  # date of the latest valid price


@dataclass(frozen=True, slots=True)
class AggregateSnapshot:
    as_of: date
    currency: str
    net_worth: Money
    net_worth_by_holder: Mapping[str, Money]  # key = sensor_slug
    ytd_twr_pct: Decimal | None
    ytd_gain: Money
    liquidity: Money
    planned_expenses_horizon: Money
    last_month_savings: Money | None
    savings_rate_12m: Decimal | None  # percent
    last_price_date: date | None
    last_import_at: datetime | None
    # Sensor slugs of archived holders: never published, but always retired from the broker,
    # also after a restart (the publisher does not remember what it published before).
    archived_holder_slugs: frozenset[str] = frozenset()
    price_moves: tuple[PriceMove, ...] = ()
    # Phase 8c (SPEC 11): totals only, no asset or loan is named.
    fx_missing: bool = False  # a rate is missing: the money figures are not published
    net_worth_total: Money = ZERO  # 5.13.6; equals net_worth without assets and loans
    loans_outstanding: Money = ZERO
    days_to_rate_review: int | None = None


def build_snapshot(
    factory: sessionmaker[Session],
    *,
    today: Callable[[], date] | None = None,
    household: Callable[[date], tuple[Ledger, Calculator] | None] | None = None,
) -> AggregateSnapshot:
    """Compute the aggregates for today (the configured time zone).

    ``household``: the ledger and calculator of the Summary for that day, so that a change is
    not computed twice; None from it (a rate is missing) and they are read here."""
    day = (today or local_today_factory(factory))()
    repo = SqlLedgerRepository(factory)
    shared = None if household is None else household(day)
    if shared is None:
        ledger, engine, gaps = tolerant_calculator(repo.load(day))
    else:
        (ledger, engine), gaps = shared, FxGaps()
    with factory() as session:
        horizon = liquidity_horizon_months(session)
        all_holders = list(
            session.execute(select(m.Holder.id, m.Holder.sensor_slug, m.Holder.archived_at))
        )
        holders = [(hid, slug) for hid, slug, archived in all_holders if archived is None]
        archived_slugs = frozenset(slug for _hid, slug, archived in all_holders if archived)
        planned = repo.load_planned_items(session=session)
        last_price = session.execute(select(func.max(m.Price.on_date))).scalar_one_or_none()
        last_import = session.execute(
            select(func.max(m.ImportBatch.committed_at)).where(
                m.ImportBatch.status == m.BatchStatus.COMMITTED
            )
        ).scalar_one_or_none()
        moves = price_moves(session)
        loans = forecast_loans(session, day)

    net_worth = engine.value(HOUSEHOLD, day)
    by_holder = {
        slug: engine.value(Scope(ScopeKind.HOLDER, holder_id), day) for holder_id, slug in holders
    }
    year = engine.summary(HOUSEHOLD, date(day.year, 1, 1), day)
    ytd_twr: Decimal | None = None
    nothing = year.value_start == 0 and year.value_end == 0 and year.net_flows == 0
    if not nothing and not year.flags & Flag.UNRELIABLE:
        ytd_twr = year.twr * 100
    with factory() as session:
        figures = liquidity_with_loans(
            session, ledger, engine, planned, loans, day, horizon
        ).figures
    net_worth_service = NetWorthService(factory, today=lambda: day)
    wealth = net_worth_service.summary(day, net_worth)
    pending = net_worth_service.advances_by_holder(day, [i for i, _slug in holders])  # 16.3.10
    by_holder = {slug: by_holder[slug] - pending.get(i, ZERO) for i, slug in holders}
    headline = last_month_savings(
        CashflowService(factory, today=lambda: day), day, ledger=None if gaps else ledger
    )
    rate = None if headline.rate_12m is None else headline.rate_12m * 100
    return AggregateSnapshot(
        as_of=day,
        currency=ledger.base_currency,
        net_worth=net_worth,
        net_worth_by_holder=by_holder,
        ytd_twr_pct=ytd_twr,
        ytd_gain=year.gain,
        liquidity=figures.liquidity,
        planned_expenses_horizon=figures.planned_total,
        last_month_savings=headline.savings,
        savings_rate_12m=rate,
        last_price_date=last_price,
        last_import_at=_parse_utc(last_import),
        archived_holder_slugs=archived_slugs,
        price_moves=moves,
        fx_missing=bool(gaps),
        net_worth_total=wealth["net_worth_total"],
        loans_outstanding=wealth["loans_outstanding"],
        days_to_rate_review=wealth["days_to_rate_review"],
    )


def price_moves(session: Session) -> tuple[PriceMove, ...]:
    """Latest vs previous valid (not ``needs_review``) price of every held or watched instrument.

    An instrument with fewer than two valid prices has no move.
    """
    held = select(m.Movement.instrument_id).where(m.Movement.instrument_id.is_not(None))
    ids = session.scalars(
        select(m.Instrument.id).where(
            m.Instrument.archived_at.is_(None),
            (m.Instrument.watch.is_(True)) | (m.Instrument.id.in_(held)),
        )
    ).all()
    moves: list[PriceMove] = []
    for instrument_id in ids:
        rows = session.execute(
            select(m.Price.on_date, m.Price.price)
            .where(m.Price.instrument_id == instrument_id, m.Price.needs_review.is_(False))
            .order_by(m.Price.on_date.desc())
            .limit(2)
        ).all()
        if len(rows) < 2 or rows[1].price <= 0:
            continue
        latest, previous = rows[0], rows[1]
        moves.append(
            PriceMove((latest.price - previous.price) / previous.price * 100, latest.on_date)
        )
    return tuple(moves)


def _parse_utc(text: str | None) -> datetime | None:
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(UTC)
    except ValueError:
        return None
