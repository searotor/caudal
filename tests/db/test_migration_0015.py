"""Migration 0015: term deposits inside an account (0.1.0.dev13). Invented data."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.types import MovementType
from app.db import models as m
from app.db.engine import alembic_config, create_db_engine
from tests.db.test_migration_0011 import _account


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    built = create_db_engine(tmp_path / "m.db")
    command.upgrade(alembic_config(built), "head")
    yield built
    built.dispose()


def _book(engine: Engine) -> None:
    with Session(engine) as session, session.begin():
        session.add(m.Institution(id=1, name="Invented"))
        session.flush()
        session.add(_account())
        session.flush()
        rows = (
            (1, MovementType.WITHDRAWAL, date(2025, 3, 3), -6000),
            (2, MovementType.CONTRIBUTION, date(2025, 6, 3), 6060),
        )
        for mid, kind, on, amount in rows:
            session.add(
                m.Movement(id=mid, account_id=1, type=kind, trade_date=on, seq=mid,
                           amount=Decimal(amount), currency="EUR", origin=m.MovementOrigin.MANUAL)
            )  # fmt: skip


def _deposit(c: object, matures: str = "2025-06-03", principal: str = "6000") -> None:
    c.execute(  # type: ignore[attr-defined]
        text("INSERT INTO deposit (account_id, open_movement_id, close_movement_id, currency,"
             " principal, opened_on, matures_on, created_at, created_by) VALUES (1, 1, 2, 'EUR',"
             " :p, '2025-03-03', :m, 'x', 'test')"), {"p": principal, "m": matures})  # fmt: skip


def test_the_table_goes_and_comes_back(engine: Engine) -> None:
    config = alembic_config(engine)
    command.downgrade(config, "0014")
    assert "deposit" not in inspect(engine).get_table_names()
    command.upgrade(config, "head")
    assert "deposit" in inspect(engine).get_table_names()


@pytest.mark.parametrize(("matures", "principal"), [("2025-03-03", "6000"), ("2025-06-03", "0")])
def test_the_checks_refuse_bad_dates_and_amounts(
    engine: Engine, matures: str, principal: str
) -> None:
    _book(engine)
    with pytest.raises(IntegrityError), engine.begin() as c:
        _deposit(c, matures, principal)


def test_deleting_the_movements_deletes_or_reopens_the_deposit(engine: Engine) -> None:
    _book(engine)
    with engine.begin() as c:
        _deposit(c)
        c.execute(text("DELETE FROM movement WHERE id = 2"))
        assert c.execute(text("SELECT close_movement_id FROM deposit")).scalar_one() is None
        c.execute(text("DELETE FROM movement WHERE id = 1"))
        assert c.execute(text("SELECT count(*) FROM deposit")).scalar_one() == 0
