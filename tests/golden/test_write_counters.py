"""The caches empty because `app/db/engine.py` recognises the SQL that the library writes.

If a new version of SQLAlchemy wrote a statement in another way, the caches would keep old figures
without any error. So every table and every form of writing is tried here, with the statements that
the library really sends. Invented data only.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Table, delete, false, insert, select, update
from sqlalchemy.dialects.sqlite import insert as upsert
from sqlalchemy.orm import Session, sessionmaker

from app.core.types import MovementType
from app.db import engine as db_engine
from app.db import models as m
from app.db.engine import (
    NON_DATA_TABLES,
    categorisation_generation,
    create_db_engine,
    make_session_factory,
    upgrade_to_head,
    write_generation,
)

TABLES = sorted(m.Base.metadata.tables)


@pytest.fixture(scope="module")
def factory(tmp_path_factory: pytest.TempPathFactory) -> Iterator[sessionmaker[Session]]:
    engine = create_db_engine(tmp_path_factory.mktemp("counters") / "caudal.db")
    upgrade_to_head(engine)
    yield make_session_factory(engine)
    engine.dispose()


def _counted(factory: sessionmaker[Session], *statements: Any) -> tuple[bool, bool]:
    """Whether running them moved the counter of data and the one of categories."""
    before = write_generation(), categorisation_generation()
    with factory.begin() as session:
        for statement in statements:
            session.execute(statement)
    return write_generation() > before[0], categorisation_generation() > before[1]


@pytest.mark.parametrize("name", TABLES)
def test_every_form_of_writing_every_table_counts(
    factory: sessionmaker[Session], name: str
) -> None:
    table: Table = m.Base.metadata.tables[name]
    column = next(iter(table.primary_key.columns))
    nothing = select(*table.columns).where(false())
    expected = (name not in NON_DATA_TABLES, name in db_engine._CATEGORISATION_TABLES)
    for statement in (
        update(table).values({column: column}).where(false()),
        delete(table).where(false()),
        delete(table).where(false()).returning(column),
        insert(table).from_select(list(table.columns), nothing),
        insert(table).prefix_with("OR IGNORE").from_select(list(table.columns), nothing),
        upsert(table).from_select(list(table.columns), nothing).on_conflict_do_nothing(),
    ):
        assert _counted(factory, statement) == expected, str(statement)


def test_reading_every_table_does_not_count(factory: sessionmaker[Session]) -> None:
    tables = [m.Base.metadata.tables[name] for name in TABLES]
    recent = select(m.Movement.id).cte("recent")
    reads = [*(select(table).limit(1) for table in tables), select(recent)]
    assert _counted(factory, *reads) == (False, False)


def test_the_unit_of_work_counts_single_and_many_rows(factory: sessionmaker[Session]) -> None:
    """The ORM writes one row, a batch with RETURNING, an update by key and a delete by key."""
    with factory.begin() as session:
        bank = m.Institution(name="Banco inventado")
        session.add(bank)
        session.flush()
        account = m.Account(
            institution_id=bank.id, name="Cuenta inventada", type=m.AccountType.CURRENT,
            currency="EUR", cash_tracking=True, counts_as_liquidity=True,
        )  # fmt: skip
        session.add(account)
        session.flush()
        account_id = account.id

    def movement() -> m.Movement:
        return m.Movement(
            account_id=account_id, type=MovementType.WITHDRAWAL, trade_date=date(2025, 1, 2),
            amount=Decimal("-1"), currency="EUR", origin=m.MovementOrigin.MANUAL,
        )  # fmt: skip

    def moved(before: tuple[int, int]) -> bool:
        return write_generation() > before[0] and categorisation_generation() > before[1]

    for count in (1, 3):
        before = write_generation(), categorisation_generation()
        with factory.begin() as session:
            session.add_all(movement() for _ in range(count))
        assert moved(before), count
    before = write_generation(), categorisation_generation()
    with factory.begin() as session:
        rows = list(session.scalars(select(m.Movement)))
        assert len(rows) == 4
        for row in rows:
            row.amount = Decimal("-2")
    assert moved(before)
    before = write_generation(), categorisation_generation()
    with factory.begin() as session:
        for row in session.scalars(select(m.Movement)):
            session.delete(row)
    assert moved(before)


def test_a_write_counts_again_when_it_commits(factory: sessionmaker[Session]) -> None:
    """What another thread computed while the transaction was open read the old rows."""
    with factory.begin() as session:
        session.execute(update(m.Movement).values(seq=m.Movement.seq).where(false()))
        inside = write_generation(), categorisation_generation()
    assert write_generation() >= inside[0] + 2  # before SQLite commits, and after
    assert categorisation_generation() > inside[1]
