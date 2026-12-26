"""Loan installments and deposit maturities in the forecast, the liquidity and the planned
expenses (SPEC 5.8.5): the one place that the forecast, the summary and the sensors read."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.calc import Calculator
from app.core.calc.cashflow import add_months, month_end
from app.core.calc.forecast import DepositSource, LoanSource
from app.core.calc.liquidity import LiquidityFigures, liquidity_figures, open_deposits
from app.core.calc.loans import Schedule
from app.core.calc.model import Ledger, PlannedItemInfo
from app.core.calc.numeric import calc_context
from app.core.types import Money, Scope, ScopeKind
from app.db import models as m
from app.wealth.common import loan_schedules
from app.wealth.loans import planned_duplicate

ZERO = Decimal(0)


@dataclass(frozen=True)
class ForecastLoans:
    """The loans that enter the forecast (not archived, `include_in_forecast`)."""

    rows: dict[int, m.Loan]
    schedules: list[Schedule]
    duplicated: bool  # W_LOAN_PLANNED_DUPLICATE


def forecast_loans(session: Session, today: date) -> ForecastLoans:
    rows = list(
        session.scalars(
            select(m.Loan)
            .where(m.Loan.archived_at.is_(None), m.Loan.include_in_forecast.is_(True))
            .order_by(m.Loan.id)
        )
    )
    schedules = loan_schedules(session, today, rows)
    duplicated = any(planned_duplicate(session, r, schedules[r.id], today) for r in rows)
    return ForecastLoans({r.id: r for r in rows}, list(schedules.values()), duplicated)


@dataclass(frozen=True)
class Liquidity:
    figures: LiquidityFigures  # planned_total includes the installments of the horizon
    cash: Money  # L_caja: L without the term deposits that mature within the projected months
    loans: LoanSource
    deposits: DepositSource


def liquidity_with_loans(
    session: Session,
    ledger: Ledger,
    calc: Calculator,
    planned: Iterable[PlannedItemInfo],
    loans: ForecastLoans,
    today: date,
    horizon_months: int,
) -> Liquidity:
    figures = liquidity_figures(ledger, calc, planned, today, horizon_months)
    end = figures.horizon_end
    # The scenarios end with month t + H - 1, earlier than the liquidity window [t, t + H
    # months]: only deposits maturing inside the projected months leave the starting cash and
    # come back as occurrences. A later one stays in it, so that C_{H-1} = L - sum(expenses).
    projected_end = month_end(add_months(today, horizon_months - 1))
    source = LoanSource(loans.schedules, ledger.base_currency, ledger.fx, today)
    archived = set(session.scalars(select(m.Account.id).where(m.Account.archived_at.is_not(None))))
    deposits: list[tuple[int, date, Money]] = []
    with calc_context():
        for account in ledger.accounts.values():
            # the same deposits that `liquidity_total` adds to the cash
            if (
                account.type == "term_deposit"
                and not account.counts_as_liquidity
                and account.id not in archived
                and account.maturity_on is not None
                and today < account.maturity_on <= min(end, projected_end)
            ):
                value = calc.value(Scope(ScopeKind.ACCOUNT, account.id), today)
                deposits.append((account.id, account.maturity_on, value))
        # deposits inside a liquid account (0.1.0.dev13), the same ones `liquidity_total` adds
        for d, amount in open_deposits(ledger, today, end):
            if (
                amount is not None
                and d.matures_on is not None
                and today < d.matures_on <= (projected_end)
            ):
                deposits.append((d.account_id, d.matures_on, amount))
        installments = sum((o.expected for o in source.occurrences(today, end)), ZERO)
        cash = figures.liquidity - sum((v for _, _, v in deposits), ZERO)
        figures = replace(
            figures,
            planned_total=figures.planned_total + installments,
            fx_missing=figures.fx_missing or source.fx_missing > 0,
        )
    return Liquidity(figures, cash, source, DepositSource(deposits))
