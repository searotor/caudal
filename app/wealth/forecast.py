"""Loan installments and deposit maturities in the forecast, the liquidity and the planned
expenses (SPEC 5.8.5): the one place that the forecast, the summary and the sensors read."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.advances.splits import load_advances
from app.cashflow.counted import with_settled
from app.core.calc import Calculator
from app.core.calc.cashflow import add_months, month_end
from app.core.calc.forecast import DepositSource, LoanSource
from app.core.calc.liquidity import LiquidityFigures, liquidity_figures, open_deposits
from app.core.calc.loans import Schedule
from app.core.calc.model import Ledger, PlannedItemInfo
from app.core.calc.numeric import calc_context
from app.core.types import Money, Scope, ScopeKind
from app.db import models as m
from app.db.repository import balance_date
from app.wealth.common import loan_schedules
from app.wealth.distinct import distinct_pairs
from app.wealth.loans import planned_duplicates

ZERO = Decimal(0)


@dataclass(frozen=True)
class LoanDuplicate:
    """A planned item that repeats the installment that the loan already puts in the forecast."""

    loan_id: int
    loan_name: str
    item_id: int
    item_name: str


@dataclass(frozen=True)
class ForecastLoans:
    """The loans that enter the forecast (not archived, `include_in_forecast`)."""

    rows: dict[int, m.Loan]
    schedules: list[Schedule]
    duplicates: list[LoanDuplicate]  # W_LOAN_PLANNED_DUPLICATE
    # (loan, kind, seq) of what was paid with a movement that is already in the balance
    paid: frozenset[tuple[int, str, int]] = frozenset()

    @property
    def duplicated(self) -> bool:
        return bool(self.duplicates)


def forecast_loans(session: Session, today: date) -> ForecastLoans:
    rows = list(
        session.scalars(
            select(m.Loan)
            .where(m.Loan.archived_at.is_(None), m.Loan.include_in_forecast.is_(True))
            .order_by(m.Loan.id)
        )
    )
    schedules = loan_schedules(session, today, rows)
    distinct = distinct_pairs(session)
    duplicates = [
        LoanDuplicate(r.id, r.name, item.id, item.name)
        for r in rows
        for item in planned_duplicates(session, r, schedules[r.id], today)
        if (r.id, item.id) not in distinct
    ]
    paid = frozenset(
        (loan, kind.value, seq)
        for loan, kind, seq in session.execute(
            select(m.LoanPaymentLink.loan_id, m.LoanPaymentLink.kind, m.LoanPaymentLink.seq)
            .join(m.Movement, m.Movement.id == m.LoanPaymentLink.movement_id)
            .where(m.LoanPaymentLink.status == m.LoanLinkStatus.APPLIED, balance_date() <= today)
        )
    )
    return ForecastLoans({r.id: r for r in rows}, list(schedules.values()), duplicates, paid)


@dataclass(frozen=True)
class Liquidity:
    figures: LiquidityFigures  # planned_total includes the installments of the horizon
    cash: Money  # L_caja: L without the term deposits that mature within the projected months
    loans: LoanSource
    deposits: DepositSource
    foreign: Money = ZERO  # the money of others that was taken off (16.3.10)


def liquidity_with_loans(
    session: Session,
    ledger: Ledger,
    calc: Calculator,
    planned: Iterable[PlannedItemInfo],
    loans: ForecastLoans,
    today: date,
    horizon_months: int,
) -> Liquidity:
    planned = with_settled(session, list(planned), today)
    figures = liquidity_figures(ledger, calc, planned, today, horizon_months)
    end = figures.horizon_end
    liquid = {a.id for a in ledger.accounts.values() if a.counts_as_liquidity}
    # what is owed to the user is not added: it is not there until it arrives
    foreign, no_rate = load_advances(session).foreign_cash(
        today, ledger.base_currency, ledger.fx, liquid
    )
    # The scenarios end with month t + H - 1, earlier than the liquidity window [t, t + H
    # months]: only deposits maturing inside the projected months leave the starting cash and
    # come back as occurrences. A later one stays in it, so that C_{H-1} = L - sum(expenses).
    projected_end = month_end(add_months(today, horizon_months - 1))
    source = LoanSource(loans.schedules, ledger.base_currency, ledger.fx, today, loans.paid)
    archived = set(session.scalars(select(m.Account.id).where(m.Account.archived_at.is_not(None))))
    deposits: list[tuple[int, date, Money]] = []
    with calc_context():
        figures = replace(figures, liquidity=figures.liquidity - foreign)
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
            fx_missing=figures.fx_missing or source.fx_missing > 0 or no_rate,
        )
    return Liquidity(figures, cash, source, DepositSource(deposits), foreign)
