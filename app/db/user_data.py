"""Which tables hold what the user has put in: what the total deletion of Settings removes and, by
the same list, what makes an installation not empty for a restoration."""

from __future__ import annotations

import sqlite3
from typing import Any, Final

from sqlalchemy import Select, literal, select
from sqlalchemy.dialects import sqlite
from sqlalchemy.orm import Session

from app.db import models as m

# In the order in which they can be deleted.
WIPE_ORDER: Final = (
    m.PortfolioTarget,
    m.PortfolioPosition,
    m.Portfolio,
    m.ReferencePart,
    m.Reference,
    m.AccountBrokerFee,
    m.AdvanceItem,
    m.Advance,
    m.BudgetMonthLine,
    m.BudgetMonth,
    m.BudgetSpecial,
    m.BudgetOneOffMovement,
    m.BudgetOneOff,
    m.BudgetLine,
    m.RecurringAnswer,
    m.ObservationDismissal,
    m.AccountUpToDate,
    m.LoanCostMovement,
    m.LoanCost,  # before the disbursement it was taken out of
    m.LoanPaymentLink,
    m.LoanEvent,
    m.LoanRatePeriod,
    m.LoanAsset,
    m.LoanHolder,
    m.Loan,
    m.AssetValuation,
    m.AssetHolder,
    m.Asset,
    m.ValueIndex,
    m.ValueSeries,
    m.MovementMatchLeg,
    m.MovementMatch,
    m.InterestLink,
    m.Deposit,  # before its movements and its account
    m.WithholdingRule,  # only those of an account (WIPE_ONLY)
    m.PlannedLink,
    m.ForecastDismissal,
    m.DailyFlow,
    m.DailyAccountValue,
    m.Movement,
    m.DeclaredPosition,
    m.PositionSnapshot,
    m.ImportGridRow,
    m.ImportRow,
    m.ImportEditTombstone,
    m.ImportSameRow,
    m.ImportBatch,
    m.PriceReplaced,
    m.Price,
    m.FxRate,
    m.InstrumentPriceSource,
    m.InstrumentAlias,
    m.AccountAlias,
    m.PlannedItem,
    m.CategoryRule,
    m.CounterpartyGroupKey,
    m.CounterpartyGroup,
    m.CounterpartyDismissal,
    m.AccountHolder,
    m.Account,
    m.Instrument,
    m.Holder,
    m.Institution,
    m.ImportProfile,
)
# Of these only part is deleted: the rules of a country are settings and stay.
WIPE_ONLY: Final = {m.WithholdingRule: m.WithholdingRule.account_id.is_not(None)}
# Settings that hold amounts of a holder: they go with the holders, whose ids are used again.
WIPE_SETTINGS: Final = frozenset({"prior_losses"})
# What the total deletion leaves, on purpose: users, settings (categories and the country rules
# of the settings page among them), the audit log, shipped reference data and a usage counter
# (tests/api/test_rc3_round4.py keeps this and WIPE_ORDER covering every model).
WIPE_KEPT: Final = frozenset(
    {
        "AppUser",
        "UserSession",
        "HaUser",
        "HaGrant",
        "Setting",
        "Category",
        "AuditLog",
        "DepreciationTableRow",
        "ProviderUsage",
    }
)
# Rows that nobody typed: Caudal downloads the exchange rates of the base currency by itself.
_NOT_TYPED: Final = {m.FxRate: m.FxRate.source == m.FxSource.ECB}


def _queries() -> dict[str, Select[Any]]:
    """For each table, one that finds a row if the user has put something in it."""
    found = {}
    for model in WIPE_ORDER:
        query = select(literal(1)).select_from(model).limit(1)
        if model in WIPE_ONLY:
            query = query.where(WIPE_ONLY[model])
        if model in _NOT_TYPED:
            query = query.where(~_NOT_TYPED[model])
        found[model.__tablename__] = query
    amounts = m.Setting.key.in_(WIPE_SETTINGS) & (m.Setting.value != "{}")
    found[m.Setting.__tablename__] = select(literal(1)).where(amounts).limit(1)
    return found


def has_user_data(session: Session) -> bool:
    """After the total deletion it is always False."""
    return any(session.scalar(query) is not None for query in _queries().values())


def file_has_user_data(conn: sqlite3.Connection) -> bool:
    """The same of a database that is not open by the application, and may be of another version."""
    tables = {str(r[0]) for r in conn.execute("SELECT name FROM sqlite_master")}
    options = {"literal_binds": True}
    return any(
        conn.execute(
            str(query.compile(dialect=sqlite.dialect(), compile_kwargs=options))
        ).fetchone()
        for name, query in _queries().items()
        if name in tables
    )
