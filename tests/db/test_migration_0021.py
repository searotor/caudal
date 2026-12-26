"""Migration 0021: the lines typed before stay as typed, and the downgrade keeps the figures."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

from alembic import command
from sqlalchemy import text

from app.db.engine import alembic_config, create_db_engine


def test_upgrade_and_downgrade(tmp_path: Path) -> None:
    engine = create_db_engine(tmp_path / "c.db")
    config = alembic_config(engine)
    command.upgrade(config, "0020")
    with closing(sqlite3.connect(tmp_path / "c.db")) as raw:  # no foreign keys here
        raw.execute(
            "INSERT INTO declared_position (snapshot_id, instrument_id, units, currency) "
            "VALUES (1, 1, '2.00000000', 'EUR')"
        )
        raw.commit()
    command.upgrade(config, "0021")
    with engine.connect() as c:
        assert c.execute(text("SELECT accepted_bulk FROM declared_position")).scalar() == 0
    command.downgrade(config, "0020")
    with engine.connect() as c:
        columns = {r[1] for r in c.execute(text("PRAGMA table_info(declared_position)"))}
        assert "accepted_bulk" not in columns
        assert c.execute(text("SELECT units FROM declared_position")).scalar() == "2.00000000"
    command.upgrade(config, "0021")
    engine.dispose()
