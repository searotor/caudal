"""Migration 0012: loan disbursements (0.1.0.dev10). Invented data."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import models as m
from app.db.engine import alembic_config, create_db_engine
from tests.db.test_migration_0011 import _event, _loan


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    built = create_db_engine(tmp_path / "m.db")
    command.upgrade(alembic_config(built), "head")
    yield built
    built.dispose()


def _kinds(engine: Engine) -> list[str]:
    with engine.connect() as c:
        return [str(r[0]) for r in c.execute(text("SELECT kind FROM loan_event ORDER BY id"))]


def _dated(on: date, **changes: object) -> m.LoanEvent:
    return m.LoanEvent(loan_id=1, kind=m.LoanEventKind.DISBURSEMENT, on_date=on, **changes)


def test_a_disbursement_has_an_amount_and_nothing_else(engine: Engine) -> None:
    disbursement = m.LoanEventKind.DISBURSEMENT
    with Session(engine) as session, session.begin():
        session.add(_loan(id=1))
        session.flush()
        session.add(_event(disbursement, amount=Decimal(500)))
        session.add(_event(m.LoanEventKind.GRACE, periods=3))
    for bad in (
        _dated(date(2025, 4, 1)),  # no amount
        _dated(date(2025, 5, 1), amount=Decimal(1), periods=2),
        _dated(date(2025, 6, 1), amount=Decimal(1), fee=Decimal(1)),
    ):
        with pytest.raises(IntegrityError), Session(engine) as session, session.begin():
            session.add(bad)
    assert _kinds(engine) == ["disbursement", "grace"]


def test_downgrade_drops_the_disbursements_only(engine: Engine) -> None:
    with Session(engine) as session, session.begin():
        session.add(_loan(id=1))
        session.flush()
        session.add(_event(m.LoanEventKind.DISBURSEMENT, amount=Decimal(500)))
        session.add(_event(m.LoanEventKind.GRACE, periods=3))
    config = alembic_config(engine)
    command.downgrade(config, "0011")
    assert _kinds(engine) == ["grace"]
    with pytest.raises(IntegrityError), engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO loan_event (loan_id, kind, on_date, amount)"
                " VALUES (1, 'disbursement', '2025-07-01', '1')"
            )
        )
    command.upgrade(config, "head")


def test_month_end_is_added_without_touching_the_events(engine: Engine) -> None:
    config = alembic_config(engine)
    command.downgrade(config, "0011")
    with engine.begin() as c:
        cols = [r[1] for r in c.execute(text("PRAGMA table_info(loan)"))]
        assert "month_end" not in cols
    command.upgrade(config, "head")
    with Session(engine) as session, session.begin():
        session.add(_loan(id=1))
        session.flush()
        session.add(_event(m.LoanEventKind.GRACE, periods=3))
    command.downgrade(config, "0011")
    command.upgrade(config, "head")
    assert _kinds(engine) == ["grace"]  # nothing cascaded from the loan table
    with engine.connect() as c:
        assert c.execute(text("SELECT month_end FROM loan")).scalar_one() == 0


def test_0014_adds_the_grace_day_count_as_null(engine: Engine) -> None:
    config = alembic_config(engine)
    command.downgrade(config, "0013")
    with Session(engine) as session, session.begin():
        session.execute(text("DELETE FROM loan"))
    command.upgrade(config, "head")
    with Session(engine) as session, session.begin():
        session.add(_loan(id=1))
        session.flush()
        session.add(_event(m.LoanEventKind.GRACE, periods=3))
    command.downgrade(config, "0013")
    command.upgrade(config, "head")
    assert _kinds(engine) == ["grace"]  # nothing cascaded
    with engine.connect() as c:
        assert c.execute(text("SELECT grace_day_count FROM loan")).scalar_one() is None


def test_0014_refuses_an_unknown_grace_day_count(engine: Engine) -> None:
    with Session(engine) as session, session.begin():
        session.add(_loan(id=1))
    with pytest.raises(IntegrityError), engine.begin() as c:
        c.execute(text("UPDATE loan SET grace_day_count = 'act_999' WHERE id = 1"))
