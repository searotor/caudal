"""Migration 0022: only a new table; what was stored does not change."""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.db.engine import alembic_config, create_db_engine


def test_upgrade_and_downgrade(tmp_path: Path) -> None:
    engine = create_db_engine(tmp_path / "c.db")
    config = alembic_config(engine)
    command.upgrade(config, "0021")
    before = set(inspect(engine).get_table_names())
    command.upgrade(config, "0022")
    assert set(inspect(engine).get_table_names()) - before == {"import_same_row"}
    insert = "INSERT INTO import_same_row VALUES (1, 1, 1, :a, :b, '2026-01-01T00:00:00Z')"
    for a, b in (("a" * 64, "a" * 64), ("A" * 64, "b" * 64), ("a" * 63, "b" * 64)):
        with engine.connect() as c, pytest.raises(IntegrityError):
            c.execute(text(insert), {"a": a, "b": b})
    command.downgrade(config, "0021")
    assert set(inspect(engine).get_table_names()) == before
    command.upgrade(config, "0022")
    engine.dispose()
