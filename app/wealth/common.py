"""Small helpers shared by the wealth services."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal
from functools import lru_cache
from typing import Any, Final

from sqlalchemy import ColumnElement, Select, select
from sqlalchemy.orm import Session

from app.core.calc.assets import AssetInfo
from app.core.calc.cashflow import add_months
from app.core.calc.loans import (
    LOAN_LIMIT,
    LoanEventRow,
    LoanTerms,
    RateEntry,
    Schedule,
    build_schedule,
)
from app.core.calc.model import MovementRow
from app.db import models as m
from app.wealth.errors import WealthError

SHARE_TOTAL = Decimal(100)

_MOVEMENT: Final = (
    m.Movement.id,
    m.Movement.account_id,
    m.Movement.instrument_id,
    m.Movement.type,
    m.Movement.trade_date,
    m.Movement.seq,
    m.Movement.units,
    m.Movement.price,
    m.Movement.amount,
    m.Movement.currency,
    m.Movement.amount_base,
    m.Movement.fee,
    m.Movement.tax,
    m.Movement.cost_override,
    m.Movement.cash_account_id,
    m.Movement.transfer_peer_id,
    m.Movement.split_from,
    m.Movement.split_to,
)


def movement_rows(
    session: Session, *conditions: ColumnElement[bool], limit: int | None = None
) -> list[MovementRow]:
    """The movements as the calculations take them."""
    query: Select[*tuple[Any, ...]] = select(*_MOVEMENT).where(*conditions).limit(limit)
    return [MovementRow(*r) for r in session.execute(query)]


def plus_years(d: date, years: int) -> date:
    return add_months(d, 12 * years)


def check_cents(value: Decimal | None, code: str) -> None:
    """Amounts of loans and assets are kept in cents (SPEC 4.1)."""
    if value is not None and value != value.quantize(Decimal("0.01")):
        raise WealthError(code)


def check_holders(session: Session, holders: Sequence[tuple[int, Decimal]]) -> None:
    """No holders, or distinct existing holders whose shares add up to exactly 100."""
    if not holders:
        return
    ids = [h for h, _ in holders]
    if len(set(ids)) != len(ids) or sum((s for _, s in holders), Decimal(0)) != SHARE_TOTAL:
        raise WealthError("E_HOLDER_SHARES")
    found = set(session.scalars(select(m.Holder.id).where(m.Holder.id.in_(ids))))
    if found != set(ids):
        raise WealthError("E_HOLDER_NOT_FOUND")


def asset_info(row: m.Asset, shares: Mapping[int, Decimal]) -> AssetInfo:
    return AssetInfo(
        id=row.id,
        asset_class=row.asset_class.value,
        currency=row.currency,
        acquired_on=row.acquired_on,
        acquisition_price=row.acquisition_price,
        sold_on=row.sold_on,
        model=row.model.value,
        series_id=row.series_id,
        table_key=row.table_key,
        use_start_on=row.use_start_on,
        reference_price=row.reference_price,
        annual_rate=row.annual_rate_pct,
        shares=dict(shares),
    )


def loan_terms(row: m.Loan) -> LoanTerms:
    return LoanTerms(
        id=row.id,
        currency=row.currency,
        principal=row.principal,
        signed_on=row.signed_on,
        first_payment_on=row.first_payment_on,
        n_payments=row.n_payments,
        frequency=row.frequency.value,
        system=row.system.value,
        day_count=row.day_count.value,
        grace_day_count=None if row.grace_day_count is None else row.grace_day_count.value,
        rate_type=row.rate_type.value,
        initial_rate=row.initial_rate_pct,
        spread=row.spread_pct,
        fixed_months=row.fixed_months,
        review_months=row.review_months,
        floor=row.floor_pct,
        cap=row.cap_pct,
        arm_initial_cap=row.arm_initial_cap_pct,
        arm_periodic_cap=row.arm_periodic_cap_pct,
        arm_lifetime_cap=row.arm_lifetime_cap_pct,
        month_end=row.month_end,
    )


def rate_entries(session: Session, loan_id: int) -> list[RateEntry]:
    rows = session.scalars(
        select(m.LoanRatePeriod)
        .where(m.LoanRatePeriod.loan_id == loan_id)
        .order_by(m.LoanRatePeriod.effective_from)
    )
    return [RateEntry(r.effective_from, r.kind.value, r.value_pct) for r in rows]


def event_rows(session: Session, loan_id: int) -> list[LoanEventRow]:
    rows = session.scalars(
        select(m.LoanEvent)
        .where(m.LoanEvent.loan_id == loan_id)
        .order_by(m.LoanEvent.on_date, m.LoanEvent.id)
    )
    return [
        LoanEventRow(
            r.id,
            r.kind.value,
            r.on_date,
            r.amount,
            r.fee,
            None if r.mode is None else r.mode.value,
            r.periods,
            None if r.interest_charge is None else r.interest_charge.value,
        )
        for r in rows
    ]


@lru_cache(maxsize=2 * LOAN_LIMIT)
def _built(
    terms: LoanTerms,
    rates: tuple[RateEntry, ...],
    events: tuple[LoanEventRow, ...],
    today: date,
) -> Schedule:
    """`build_schedule` is pure and its inputs are frozen, so the result is shared until the
    loan or the day changes: the summary, the forecast and the sensors all need it (in memory
    only)."""
    return build_schedule(terms, rates, events, today)


def loan_schedule(session: Session, row: m.Loan, today: date) -> Schedule:
    """The schedule of a stored loan (computed on the fly; it raises `LoanError`)."""
    return _built(
        loan_terms(row),
        tuple(rate_entries(session, row.id)),
        tuple(event_rows(session, row.id)),
        today,
    )


def loan_schedules(session: Session, today: date, rows: Sequence[m.Loan]) -> dict[int, Schedule]:
    """Schedules of several loans with two queries (rates and events) in total."""
    ids = [r.id for r in rows]
    rates: dict[int, list[RateEntry]] = {i: [] for i in ids}
    events: dict[int, list[LoanEventRow]] = {i: [] for i in ids}
    for r in session.scalars(select(m.LoanRatePeriod).where(m.LoanRatePeriod.loan_id.in_(ids))):
        rates[r.loan_id].append(RateEntry(r.effective_from, r.kind.value, r.value_pct))
    for e in session.scalars(select(m.LoanEvent).where(m.LoanEvent.loan_id.in_(ids))):
        events[e.loan_id].append(
            LoanEventRow(
                e.id,
                e.kind.value,
                e.on_date,
                e.amount,
                e.fee,
                None if e.mode is None else e.mode.value,
                e.periods,
                None if e.interest_charge is None else e.interest_charge.value,
            )
        )
    return {
        r.id: _built(loan_terms(r), tuple(rates[r.id]), tuple(events[r.id]), today) for r in rows
    }
