"""The positions of the scope of a report, and what each one weighs in it (SPEC 16.4.3)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.summary import Engine
from app.db import models as m
from app.portfolios.types import ReportScope

ONE = Decimal(1)
HUNDRED = Decimal(100)


def positions_in(
    session: Session, engine: Engine, scope: ReportScope
) -> Mapping[tuple[int, int], Decimal]:
    """Every position there has been, sold ones too: (account, instrument) -> weight, 1 or the
    share of the holder. Empty when there is none; what `positions_scope` takes when not.

    An account left out for lack of an exchange rate has none (`engine.gaps`)."""
    wanted: set[tuple[int, int]] | None = None
    if scope.kind == "portfolio":
        wanted = {
            (account_id, instrument_id)
            for account_id, instrument_id in session.execute(
                select(m.PortfolioPosition.account_id, m.PortfolioPosition.instrument_id).where(
                    m.PortfolioPosition.portfolio_id == scope.id
                )
            )
        }
    # an instrument an account only names, in a dividend or a fee, counts there too
    named: dict[int, set[int]] = defaultdict(set)
    for x in engine.ledger.movements:
        if x.instrument_id is not None:
            named[x.account_id].add(x.instrument_id)
    out: dict[tuple[int, int], Decimal] = {}
    for account_id, account in engine.ledger.accounts.items():
        weight = ONE
        if scope.kind == "holder":
            weight = account.shares.get(scope.id or 0, Decimal(0)) / HUNDRED
        elif scope.kind == "institution" and account.institution_id != scope.id:
            continue
        if weight <= 0:
            continue
        for instrument_id in sorted(
            named[account_id] | set(engine.calc.position_instruments(account_id))
        ):
            if wanted is None or (account_id, instrument_id) in wanted:
                out[(account_id, instrument_id)] = weight
    return out
