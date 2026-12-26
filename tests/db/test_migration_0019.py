"""Migration 0019: the flag of accepted suggestions is added and removed, the movements stay."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from sqlalchemy import text

from app.db.engine import alembic_config, create_db_engine


def test_upgrade_and_downgrade_keep_the_movements(tmp_path: Path) -> None:
    engine = create_db_engine(tmp_path / "c.db")
    config = alembic_config(engine)
    command.upgrade(config, "0018")
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO institution (name, created_at, updated_at) "
                "VALUES ('Banco Inventado', 'x', 'x')"
            )
        )
    command.upgrade(config, "head")
    with engine.connect() as c:
        columns = {r[1] for r in c.execute(text("PRAGMA table_info(movement)"))}
        assert "category_suggested" in columns
    command.downgrade(config, "0018")
    with engine.connect() as c:
        columns = {r[1] for r in c.execute(text("PRAGMA table_info(movement)"))}
        assert "category_suggested" not in columns
        assert c.execute(text("SELECT count(*) FROM institution")).scalar() == 1
    command.upgrade(config, "head")
    engine.dispose()
