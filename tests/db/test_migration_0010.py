"""Migration 0010 (SPEC 13 row 8b, criterion 1): data survives down and up, and the checks hold."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import IntegrityError

from app.db.engine import alembic_config
from app.db.models import ImportBatch, Movement
from app.imports.types import ImportTarget
from tests.imports.service_support import ADMIN, make_env
from tests.imports.test_grid_service import FILE_A, HEAD, TWIN, cash_setup

NEW_TABLES = {"import_grid_row", "import_edit_tombstone"}
_GRID = "INSERT INTO import_grid_row VALUES "


def test_down_and_up_keep_the_data(tmp_path: Path) -> None:
    for env in make_env(tmp_path):
        pid, account, _ = cash_setup(env)
        target = ImportTarget(account_id=account)
        done = env.importer.preview((HEAD + TWIN).encode(), pid, target, ADMIN)
        env.importer.commit(done.batch_id, ADMIN)
        with env.factory.begin() as s:
            s.add(
                Movement(
                    account_id=account, type="contribution", trade_date=date(2025, 1, 1),
                    amount=Decimal(1), currency="EUR", fee=Decimal(0), tax=Decimal(0),
                    origin="manual", seq=0,
                    dedupe_key="0" * 64,
                )
            )  # fmt: skip
        open_one = env.importer.preview(FILE_A, pid, target, ADMIN)
        engine: Engine = env.engine
        cfg = alembic_config(engine)
        command.downgrade(cfg, "0009")
        names = set(inspect(engine).get_table_names())
        assert not NEW_TABLES & names
        columns = {c["name"] for c in inspect(engine).get_columns("movement")}
        assert "edited_row" not in columns
        with engine.connect() as c:
            assert c.execute(text("SELECT count(*) FROM movement")).scalar() == 2
        command.upgrade(cfg, "head")
        with env.factory() as s:
            batch = s.get(ImportBatch, open_one.batch_id)
            assert batch is not None
            assert (batch.grid_status, batch.grid_version, batch.edit_counts) == ("none", 0, None)
        with engine.connect() as c:
            assert c.execute(text("SELECT sum(edited_row), count(*) FROM movement")).one() == (0, 2)
            assert not c.execute(text("PRAGMA foreign_key_check")).all()
        # a preview from before the migration (no positions) is confirmed as before
        again = env.importer.preview((HEAD + "05/02/2025;Uno;-1,00\n").encode(), pid, target, ADMIN)
        with engine.begin() as c:
            c.execute(text("UPDATE import_row SET position=NULL, record_sha=NULL, record_ord=NULL"))
            c.execute(text("DELETE FROM import_grid_row"))
            c.execute(text("UPDATE import_batch SET grid_status='none' WHERE status='preview'"))
        assert env.importer.commit(again.batch_id, ADMIN).movements == 1


@pytest.mark.parametrize(
    "statement",
    [
        _GRID + "(:b, 1, 90, 90, 'inserted', 0, '[]', '[]', NULL, NULL)",
        _GRID + "(:b, 1, 91, 91, 'file', 0, NULL, NULL, NULL, NULL)",
        _GRID + "(:b, 1, 92, 92, 'file', 0, '[]', NULL, '" + "a" * 64 + "', NULL)",
        _GRID + "(:b, 1, 93, 1024, 'file', 0, '[]', NULL, NULL, NULL)",
        "UPDATE movement SET edited_row = 1 WHERE import_batch_id IS NULL",
        "UPDATE import_batch SET grid_status = 'other' WHERE id = :b",
        "UPDATE import_batch SET grid_version = -1 WHERE id = :b",
        "UPDATE import_batch SET edit_counts = '{' WHERE id = :b",
        "UPDATE import_row SET record_ord = 1, record_sha = NULL WHERE batch_id = :b",
    ],
)
def test_checks_reject(tmp_path: Path, statement: str) -> None:
    for env in make_env(tmp_path):
        pid, account, _ = cash_setup(env)
        pv = env.importer.preview(FILE_A, pid, ImportTarget(account_id=account), ADMIN)
        with env.factory.begin() as s:
            s.add(
                Movement(
                    account_id=account, type="contribution", trade_date=date(2025, 1, 1),
                    amount=Decimal(1), currency="EUR", fee=Decimal(0), tax=Decimal(0),
                    origin="manual", seq=0,
                    dedupe_key="0" * 64,
                )
            )  # fmt: skip
        with pytest.raises(IntegrityError), env.engine.begin() as c:
            c.execute(text(statement), {"b": pv.batch_id} if ":b" in statement else {})
