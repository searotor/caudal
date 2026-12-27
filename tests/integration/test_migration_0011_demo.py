"""SPEC 13 row 8c, criterion 1 on the demo database: migration 0011 only adds tables and one
category, and its downgrade leaves every other table as it was. Without assets or loans the
figures of the summary do not change."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from alembic import command
from sqlalchemy import Engine, inspect, text
from sqlalchemy.orm import Session, sessionmaker

from app.api.summary import SummaryService
from app.cashflow.service import CashflowService
from app.core.types import SYSTEM_ACTOR
from app.db.engine import alembic_config
from tests.integration.recon_world import Baseline, clone_database

TODAY = date(2026, 1, 15)


# Table and column names come from the database schema itself, never from outside.
def _columns(engine: Engine, tables: list[str]) -> dict[str, str]:
    return {t: ", ".join(c["name"] for c in inspect(engine).get_columns(t)) for t in tables}


def _contents(factory: sessionmaker[Session], columns: dict[str, str]) -> dict[str, list[str]]:
    """The rows of each table over the columns it has at 0010: the migration may add more
    (`movement.transfer_value`, block T), which stay NULL."""
    with factory() as s:
        return {
            t: sorted(repr(tuple(r)) for r in s.execute(text(f"SELECT {cols} FROM {t}")))  # noqa: S608
            for t, cols in columns.items()
        }


def test_downgrade_and_upgrade_keep_the_demo(baseline: Baseline, tmp_path: Path) -> None:
    factory = clone_database(baseline, tmp_path / "demo.db")
    engine = factory.kw["bind"]
    config = alembic_config(engine)

    def figures() -> dict[str, object]:
        service = SummaryService(
            factory,
            CashflowService(factory, today=lambda: TODAY),
            today=lambda: TODAY,
            use_daily_cache=False,
        )
        out = service.summary(SYSTEM_ACTOR)
        assert out["wealth"] is None
        return {k: out[k] for k in ("net_worth", "liquidity", "coverage")}

    at_head = figures()
    command.downgrade(config, "0010")
    tables = [t for t in inspect(engine).get_table_names() if t != "alembic_version"]
    columns = _columns(engine, tables)
    before = _contents(factory, columns)
    assert before["movement"]
    command.upgrade(config, "head")
    after = _contents(factory, columns)
    assert {t: v for t, v in after.items() if t != "category"} == {
        t: v for t, v in before.items() if t != "category"
    }
    assert len(after["category"]) == len(before["category"]) + 1 + 7  # 0011 and 0023
    assert figures() == at_head
    command.downgrade(config, "0010")
    assert _contents(factory, columns) == before
    command.upgrade(config, "head")
