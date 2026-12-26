"""Migration 0018: the answer about the withholding of the interest of an account. Invented data."""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.db.engine import alembic_config, create_db_engine


def test_the_column_goes_and_comes_back_and_old_accounts_are_unknown(tmp_path: Path) -> None:
    engine = create_db_engine(tmp_path / "m.db")
    config = alembic_config(engine)
    command.upgrade(config, "0017")
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO institution (id, name, created_at, updated_at)"
                " VALUES (1, 'Invented', 'x', 'x')"
            )
        )
        c.execute(
            text(
                "INSERT INTO account (id, institution_id, name, type, currency, cash_tracking,"
                " counts_as_liquidity, created_at, updated_at)"
                " VALUES (1, 1, 'Savings', 'savings', 'EUR', 1, 1, 'x', 'x')"
            )
        )
    for _ in range(2):
        command.upgrade(config, "head")
        with engine.connect() as c:
            found = c.execute(text("SELECT name, interest_withholding FROM account"))
            assert found.one() == ("Savings", "unknown")
        with pytest.raises(IntegrityError), engine.begin() as c:
            c.execute(text("UPDATE account SET interest_withholding = 'other'"))
        command.downgrade(config, "0017")
        assert "interest_withholding" not in {
            c["name"] for c in inspect(engine).get_columns("account")
        }
    engine.dispose()
