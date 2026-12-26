"""Migration 0020: existing deposits take the percentage of the settings, Spain is seeded, and
the downgrade removes what was added. Invented data only."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import text

from app.db.engine import alembic_config, create_db_engine


@pytest.mark.parametrize(
    ("setting", "kept"), [('"19"', "19.0000"), ('"0"', None), (None, None), ('"x"', None)]
)
def test_upgrade_and_downgrade(tmp_path: Path, setting: str | None, kept: str | None) -> None:
    engine = create_db_engine(tmp_path / "c.db")
    config = alembic_config(engine)
    command.upgrade(config, "0019")
    with closing(sqlite3.connect(tmp_path / "c.db")) as raw:  # no foreign keys here
        raw.execute(
            "INSERT INTO deposit (account_id, open_movement_id, currency, principal, "
            "opened_on, matures_on, created_at, created_by) VALUES "
            "(1, 1, 'EUR', '1000.0000', '2025-01-01', '2025-04-01', 'x', 'x')"
        )
        if setting is not None:
            raw.execute(
                "INSERT INTO setting (key, value) VALUES ('deposit_withholding_pct', ?)",
                (setting,),
            )
        raw.commit()
    command.upgrade(config, "0020")
    with engine.connect() as c:
        assert c.execute(text("SELECT withholding_pct FROM deposit")).scalar() == kept
        seeded = c.execute(
            text("SELECT country, kind, effective_from, rate_pct FROM withholding_rule ORDER BY 2")
        ).all()
        assert [tuple(r) for r in seeded] == [
            ("ES", k, "2026-01-01", "19.0000") for k in ("dividend", "fund", "interest")
        ]
    command.downgrade(config, "0019")
    with engine.connect() as c:
        tables = {r[0] for r in c.execute(text("SELECT name FROM sqlite_master"))}
        assert not tables & {"withholding_rule", "interest_link"}
        assert "withholding_pct" not in {
            r[1] for r in c.execute(text("PRAGMA table_info(deposit)"))
        }
        assert c.execute(text("SELECT count(*) FROM deposit")).scalar() == 1
    command.upgrade(config, "0020")
    engine.dispose()
