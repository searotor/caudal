"""What needs the user's attention, for the Summary: counts only, no names or amounts.

It is computed with the cached summary (until the next write), from what other services already
know: how reliable the savings of each month are and the tray of pending things.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.cashflow.errors import CashflowDomainError
from app.core.calc.cashflow import month_end, month_start
from app.core.types import SYSTEM_ACTOR
from app.db import models as m
from app.db.repository import balance_date, uncategorized_condition
from app.imports.matches import MatchService
from app.wealth.bank_check import MATCH_WINDOW_DAYS, is_overdue, reminder_months
from app.wealth.deposits import DepositsService

SECURITIES = (
    m.AccountType.BROKERAGE,
    m.AccountType.FUND_ACCOUNT,
    m.AccountType.PENSION_PLAN,
    m.AccountType.MANAGED_PORTFOLIO,
)


@dataclass(frozen=True, slots=True)
class MonthCaveat:
    month: date
    end: date
    uncategorized: int
    transfers: int  # possible transfers (or charges) still undecided


@dataclass(frozen=True, slots=True)
class Attention:
    months: dict[date, MonthCaveat]  # only the months that have something
    uncategorized: int
    transfers: int
    deposits: int  # maturities waiting to be confirmed
    withholdings: tuple[tuple[int, int], ...]  # (year, accounts whose withholdings do not add up)
    unchecked: int  # portfolios not checked with the bank within the reminder
    transfers_from: date
    transfers_to: date


class AttentionService:
    def __init__(
        self,
        factory: sessionmaker[Session],
        matches: MatchService,
        deposits: DepositsService,
    ) -> None:
        self._factory = factory
        self._matches = matches
        self._deposits = deposits

    def collect(self, today: date, months: Sequence[date], held: Collection[int]) -> Attention:
        """``months``: first days of the months shown with their savings. ``held``: the accounts
        that hold something today."""
        since = today - timedelta(days=MATCH_WINDOW_DAYS)
        pending = self._matches.pending_items(SYSTEM_ACTOR, start=since, end=today)
        with self._factory() as session:
            day = balance_date()  # the month of the Budget
            period = func.strftime("%Y-%m", day)
            by_month = {
                key: int(n)
                for key, n in session.execute(
                    select(period, func.count())
                    .where(uncategorized_condition(), day <= today)
                    .group_by(period)
                )
            }
            unchecked = _unchecked(session, today, held)
        found: dict[date, MonthCaveat] = {}
        for month in months:
            first = month_start(month)
            uncategorized = by_month.get(first.strftime("%Y-%m"), 0)
            transfers = sum(1 for x in pending if month_start(x.on) == first)
            if uncategorized or transfers:
                found[first] = MonthCaveat(first, month_end(first), uncategorized, transfers)
        return Attention(
            months=found,
            uncategorized=sum(by_month.values()),
            transfers=len(pending),
            deposits=len(self._deposits.page(SYSTEM_ACTOR)["proposals"]),
            withholdings=self._withholdings(today),
            unchecked=unchecked,
            transfers_from=since,
            transfers_to=today,
        )

    def _withholdings(self, today: date) -> tuple[tuple[int, int], ...]:
        """This year and the previous one, whose withholdings are still being checked at the
        beginning of the next."""
        found = []
        for year in (today.year, today.year - 1):
            try:
                gaps = self._deposits.interest_checks(SYSTEM_ACTOR, year).gaps
            except CashflowDomainError:  # a missing exchange rate has its own notice
                continue
            if gaps:
                found.append((year, len(gaps)))
        return tuple(found)


def _unchecked(session: Session, today: date, held: Collection[int]) -> int:
    months = reminder_months(session)
    if months <= 0 or not held:
        return 0
    accounts = session.scalars(
        select(m.Account.id).where(
            m.Account.id.in_(list(held)),
            m.Account.type.in_(SECURITIES),
            m.Account.archived_at.is_(None),
        )
    ).all()
    last: dict[int, date] = {
        account_id: checked
        for account_id, checked in session.execute(
            select(m.PositionSnapshot.account_id, func.max(m.PositionSnapshot.as_of)).group_by(
                m.PositionSnapshot.account_id
            )
        )
    }
    return sum(1 for a in accounts if is_overdue(last.get(a), today, months))
