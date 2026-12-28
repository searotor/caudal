"""What the advances to justify take out of the figures (SPEC 16.3.10): the own part of each
movement for income and expenses, and what is pending for the net worth and the liquidity. No
service is imported here: the loaders of `cashflow` and `wealth` use it."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass, field, replace
from datetime import date

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session, aliased

from app.core.calc.advances import (
    AdvanceItemRow,
    AdvanceShare,
    foreign_cash,
    in_base,
    pending_by_currency,
)
from app.core.calc.model import FxSeries
from app.core.types import Money, Pct
from app.db import models as m
from app.db.repository import balance_date


def advance_items(session: Session, *advance_ids: int) -> list[AdvanceItemRow]:
    """The movements of the advances given (all of them if none), by value date. The account is
    the one where the engine puts their cash (SPEC 4.3), or none."""
    own = aliased(m.Account)
    pocket = func.coalesce(
        m.Movement.cash_account_id,
        own.settlement_account_id,
        case((own.cash_tracking.is_(True), own.id)),
    )
    query = (
        select(
            m.AdvanceItem.movement_id,
            m.AdvanceItem.advance_id,
            pocket,
            balance_date(),
            m.Movement.currency,
            m.Movement.amount,
            m.AdvanceItem.own_amount,
            m.AdvanceItem.closing_amount,
        )
        .join(m.Movement, m.Movement.id == m.AdvanceItem.movement_id)
        .join(own, own.id == m.Movement.account_id)
        .order_by(balance_date(), m.AdvanceItem.movement_id)
    )
    if advance_ids:
        query = query.where(m.AdvanceItem.advance_id.in_(advance_ids))
    return [AdvanceItemRow(*row) for row in session.execute(query)]


def advance_shares(session: Session) -> Mapping[int, AdvanceShare]:
    """movement_id -> what it counts for in income and expenses."""
    return {
        x.movement_id: AdvanceShare(x.advance_id, x.amount, x.own) for x in advance_items(session)
    }


@dataclass(frozen=True)
class AdvancesState:
    """The movements of every advance, read once for the screens that value many days."""

    items: tuple[AdvanceItemRow, ...] = ()
    shares: Mapping[int, Mapping[int, Pct]] = field(default_factory=dict)  # account -> holder -> %

    def without(self, accounts: Collection[int]) -> AdvancesState:
        """Without the accounts that the net worth leaves out for lack of an exchange rate."""
        if not accounts:
            return self
        return replace(self, items=tuple(x for x in self.items if x.account_id not in accounts))

    def pending(
        self, on: date, base_currency: str, fx: FxSeries, holder: int | None = None
    ) -> tuple[Money, bool]:
        """(pending on `on` in the base currency, whether a rate is missing), not rounded."""
        found = pending_by_currency(self.items, on, holder, self.shares)
        return in_base(found, base_currency, fx, on)

    def foreign_cash(
        self, on: date, base_currency: str, fx: FxSeries, accounts: Collection[int]
    ) -> tuple[Money, bool]:
        """The same for the money of others inside `accounts`; what is owed is not in it."""
        return in_base(foreign_cash(self.items, on, accounts), base_currency, fx, on)


def load_advances(session: Session) -> AdvancesState:
    items = tuple(advance_items(session))
    if not items:
        return AdvancesState()
    shares: dict[int, dict[int, Pct]] = {}
    for account, holder, pct in session.execute(
        select(m.AccountHolder.account_id, m.AccountHolder.holder_id, m.AccountHolder.share_pct)
    ):
        shares.setdefault(account, {})[holder] = pct
    return AdvancesState(items, shares)


__all__ = ["AdvancesState", "advance_items", "advance_shares", "load_advances"]
