"""The calendar reads only the accounts its deposits need, with the same answer as from the whole
ledger. Invented data.

Worked by hand for 2025-04-01 (60 days, until 2025-05-30), base EUR:

* deposit 2 (EUR): 5 000 + 100 paid in from account 1 and 25 of interest = 5 125.00 on 05-15;
* deposit 3 (USD): 1 100 USD at 1.10 USD per EUR = 1 000.00 on 05-20; the rate of the 10th of
  April (1.25) is later than today and is not used;
* deposit 4 (GBP): there is no rate of the pound, so it is left out with a warning;
* the planned expense of 55 USD on the 20th of April and of May: 2 x 50.00 = 100.00.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.core.calc.model import Ledger
from app.core.types import SYSTEM_ACTOR, MovementType
from app.db import models as m
from app.db.engine import create_db_engine, make_session_factory, upgrade_to_head
from app.db.repository import SqlLedgerRepository
from app.forecast.service import ForecastService

TODAY = date(2025, 4, 1)
Factory = sessionmaker[Session]


def _account(ident: int, currency: str, matures: date | None = None) -> m.Account:
    return m.Account(
        id=ident,
        institution_id=1,
        name=f"Invented {ident}",
        currency=currency,
        type=m.AccountType.CURRENT if matures is None else m.AccountType.TERM_DEPOSIT,
        cash_tracking=True,
        counts_as_liquidity=matures is None,
        maturity_on=matures,
    )


def _movement(
    ident: int, account: int, kind: MovementType, amount: str, currency: str, **extra: Any
) -> m.Movement:
    return m.Movement(
        id=ident,
        account_id=account,
        type=kind,
        trade_date=extra.pop("on", date(2025, 1, 10)),
        amount=Decimal(amount),
        currency=currency,
        seq=ident,
        origin=m.MovementOrigin.MANUAL,
        **extra,
    )


@pytest.fixture
def factory(tmp_path: Path) -> Factory:
    engine = create_db_engine(tmp_path / "calendar.db")
    upgrade_to_head(engine)
    made = make_session_factory(engine)
    with made.begin() as s:
        s.add(m.Institution(id=1, name="Invented"))
        for day, rate in ((date(2025, 1, 2), "1.10"), (date(2025, 4, 10), "1.25")):
            s.add(
                m.FxRate(
                    currency="USD", on_date=day, per_eur=Decimal(rate), source=m.FxSource.MANUAL
                )
            )
        s.flush()
        s.add_all([_account(1, "EUR"), _account(5, "EUR")])
        s.add(
            m.PlannedItem(
                direction=m.PlannedDirection.EXPENSE,
                name="Invented payment",
                amount=Decimal(55),
                amount_kind=m.AmountKind.FIXED,
                currency="USD",
                first_due=date(2025, 4, 20),
                recurrence=m.Recurrence.MONTHLY,
                tracked_from=TODAY,
                origin=m.PlannedOrigin.MANUAL,
                active=True,
            )
        )
        s.flush()
        s.add_all(
            [
                _movement(1, 1, MovementType.CONTRIBUTION, "9000", "EUR"),
                _movement(2, 5, MovementType.CONTRIBUTION, "700", "EUR"),
            ]
        )
    return made


def _deposits(factory: Factory) -> None:
    with factory.begin() as s:
        s.add_all(
            [
                _account(2, "EUR", date(2025, 5, 15)),
                _account(3, "USD", date(2025, 5, 20)),
                _account(4, "GBP", date(2025, 5, 21)),
            ]
        )
        s.flush()
        out, inn = MovementType.TRANSFER_OUT, MovementType.TRANSFER_IN
        s.add_all(
            [
                _movement(3, 1, out, "-5000", "EUR"),
                _movement(4, 2, inn, "5000", "EUR", on=date(2025, 1, 12)),
                # on its way today: it leaves account 1 before it reaches the deposit
                _movement(5, 1, out, "-100", "EUR", on=date(2025, 3, 31)),
                _movement(6, 2, inn, "100", "EUR", on=TODAY),
                _movement(7, 2, MovementType.INTEREST, "25", "EUR", on=date(2025, 2, 10)),
                _movement(8, 3, MovementType.CONTRIBUTION, "1100", "USD"),
                _movement(9, 4, MovementType.CONTRIBUTION, "300", "GBP"),
            ]
        )
        s.flush()
        for a, b in ((3, 4), (5, 6)):
            one, two = s.get_one(m.Movement, a), s.get_one(m.Movement, b)
            one.transfer_peer_id, two.transfer_peer_id = b, a


def _calendar(factory: Factory) -> dict[str, Any]:
    return ForecastService(factory, secret=b"k" * 32, today=lambda: TODAY).calendar(SYSTEM_ACTOR)


@pytest.fixture
def loads(monkeypatch: pytest.MonkeyPatch) -> list[Ledger]:
    """The ledgers read, in order."""
    found: list[Ledger] = []
    read = SqlLedgerRepository.load

    def spy(self: SqlLedgerRepository, *args: Any, **kwargs: Any) -> Ledger:
        found.append(read(self, *args, **kwargs))
        return found[-1]

    monkeypatch.setattr(SqlLedgerRepository, "load", spy)
    return found


def _from_the_whole_ledger(factory: Factory, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    read = SqlLedgerRepository.load

    def whole(self: SqlLedgerRepository, until: date, *_: Any, session: Session) -> Ledger:
        return read(self, until, session=session)

    with monkeypatch.context() as patch:
        patch.setattr(SqlLedgerRepository, "load", whole)
        return _calendar(factory)


def test_without_deposits_no_movement_is_read(
    factory: Factory, loads: list[Ledger], monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _calendar(factory)
    assert data["totals"] == {"income": "0.00", "expense": "100.00", "deposits": "0.00"}
    assert data["warnings"] == []
    [ledger] = loads
    assert list(ledger.movements) == []
    assert data == _from_the_whole_ledger(factory, monkeypatch)


def test_deposits_are_worth_the_same_as_in_the_whole_ledger(
    factory: Factory, loads: list[Ledger], monkeypatch: pytest.MonkeyPatch
) -> None:
    _deposits(factory)
    data = _calendar(factory)
    assert data["totals"] == {"income": "0.00", "expense": "100.00", "deposits": "6125.00"}
    assert [
        (day["date"], e["ref"], e["expected"])
        for day in data["days"]
        for e in day["events"]
        if e["source"] == "deposit"
    ] == [(date(2025, 5, 15), 2, "5125.00"), (date(2025, 5, 20), 3, "1000.00")]
    assert data["warnings"] == ["W_PLANNED_FX_MISSING"]
    [ledger] = loads
    # account 1 pays into deposit 2; account 5 has nothing to do with any of them
    assert {r.account_id for r in ledger.movements} == {1, 2, 3, 4}
    assert data == _from_the_whole_ledger(factory, monkeypatch)
