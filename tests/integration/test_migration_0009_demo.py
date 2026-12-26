"""SPEC 13 row 8a, criterion 1 on the demo database: planned expenses survive migration 0009 and
the summary and the `planned_expenses` sensor keep the figures of 0.1.0.dev2.

The figures "before" were produced once by the code of 0.1.0.dev2 (git commit 910c112:
`SummaryService.summary` and `build_snapshot` on the seed 42 demo at schema 0008 with `ROWS`,
today = `TODAY`), not by a copy of its rule.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

from alembic import command
from sqlalchemy import text

from app.api.summary import SummaryService
from app.cashflow.service import CashflowService
from app.core.types import SYSTEM_ACTOR
from app.db.engine import alembic_config
from app.mqtt.snapshot import build_snapshot
from tests.integration.recon_world import Baseline, clone_database

TODAY = date(2026, 1, 15)
ROWS = (
    # id, name, amount, currency, first_due, recurrence, until, active
    (1, "Invented rent", "800.0000", "EUR", "2025-01-31", "monthly", None, 1),
    (2, "Invented insurance", "300.0000", "EUR", "2025-05-20", "yearly", None, 1),
    (3, "Invented course", "55.5000", "EUR", "2026-03-01", "none", None, 1),
    (4, "Invented fee", "90.0000", "EUR", "2025-02-10", "quarterly", "2026-06-30", 1),
    (5, "Invented paused", "999.0000", "EUR", "2025-01-01", "monthly", None, 0),
    (6, "Invented club", "40.0000", "EUR", "2025-08-31", "semiannual", None, 1),
)
COLUMNS = "id, name, amount, currency, first_due, recurrence, until, active, holder_id, category_id"
# Golden numbers of 910c112 (see the module docstring).
DEV2_PLANNED = Decimal("10215.5000")
DEV2_LIQUIDITY = Decimal("41222.5400")
DEV2_COVERAGE = Decimal("31007.0400")


def test_migration_on_the_demo_keeps_rows_and_figures(baseline: Baseline, tmp_path: Path) -> None:
    factory = clone_database(baseline, tmp_path / "demo.db")
    engine = factory.kw["bind"]
    config = alembic_config(engine)
    command.downgrade(config, "0008")
    insert = text(
        "INSERT INTO planned_expense (id, name, amount, currency, first_due, recurrence, until,"
        " active, created_at, updated_at) VALUES (:i, :n, :a, :c, :f, :r, :u, :v, :t, :t)"
    )
    with engine.begin() as c:
        for row in ROWS:
            keys = ("i", "n", "a", "c", "f", "r", "u", "v")
            c.execute(
                insert, {**dict(zip(keys, row, strict=True)), "t": "2025-01-01T00:00:00.000Z"}
            )
    select_old = text(f"SELECT {COLUMNS} FROM planned_expense ORDER BY id")  # noqa: S608 - constant
    with engine.connect() as c:
        before = c.execute(select_old).all()

    command.upgrade(config, "head")
    select_new = text(
        f"SELECT {COLUMNS} FROM planned_item"  # noqa: S608 - constant column list
        " WHERE direction = 'expense' AND amount_kind = 'fixed' ORDER BY id"
    )
    with engine.connect() as c:
        assert c.execute(select_new).all() == before

    cashflow = CashflowService(factory, today=lambda: TODAY)

    def summary() -> dict[str, object]:
        service = SummaryService(factory, cashflow, today=lambda: TODAY, use_daily_cache=False)
        return service.summary(SYSTEM_ACTOR)

    with_items = summary()
    assert Decimal(str(with_items["planned_expenses_horizon"])) == DEV2_PLANNED
    liquidity = Decimal(str(with_items["liquidity"]))
    assert liquidity == DEV2_LIQUIDITY
    assert Decimal(str(with_items["coverage"])) == DEV2_COVERAGE
    sensor = build_snapshot(factory, today=lambda: TODAY)
    assert sensor.planned_expenses_horizon == DEV2_PLANNED
    assert sensor.liquidity == DEV2_LIQUIDITY

    with engine.begin() as c:
        c.execute(text("DELETE FROM planned_item"))
    assert Decimal(str(summary()["liquidity"])) == liquidity  # planned items never move it

    command.downgrade(config, "0008")
    command.upgrade(config, "head")
    engine.dispose()
