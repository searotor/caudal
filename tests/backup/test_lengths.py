"""No column of a received copy can have a value longer than the ones Caudal writes: all of them are
looked at, also the one somebody adds tomorrow."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterator
from contextlib import closing

import pytest
from sqlalchemy import CheckConstraint, Table, Text

from app.backup import database
from app.backup.format import CopyError
from app.db import models as m
from app.db.engine import create_db_engine, upgrade_to_head

TABLES = m.Base.metadata.sorted_tables
# Texts without a limit in the database that the application writes. Before adding one, look at how
# long it can be: with more than ``_LONGEST`` bytes it needs its own limit in ``_LONGER``.
WITHOUT_LIMIT = {
    "app_user.password_hash", "asset.table_key", "audit_log.object_type",
    "ha_user.bound_admin_name",
    "import_batch.counts", "import_batch.edit_counts", "import_batch.state",
    "import_grid_row.cells", "import_grid_row.orig_cells", "import_row.error_code",
    "import_row.error_field", "import_row.payload", "instrument_price_source.provider",
    "price.provider", "price_replaced.provider", "provider_usage.provider", "setting.key",
    "setting.value", "value_series.last_error",
}  # fmt: skip


def limit(table: str, column: str) -> int:
    return database._LONGER.get((table, column), database._LONGEST)


@pytest.fixture(scope="module")
def conn(tmp_path_factory: pytest.TempPathFactory) -> Iterator[sqlite3.Connection]:
    path = tmp_path_factory.mktemp("lengths") / "caudal.db"
    engine = create_db_engine(path)
    upgrade_to_head(engine)
    engine.dispose()
    with closing(sqlite3.connect(path)) as opened:
        opened.execute("PRAGMA ignore_check_constraints=ON")
        yield opened


@pytest.mark.parametrize("table", TABLES, ids=lambda t: str(t.name))
def test_every_column(table: Table, conn: sqlite3.Connection) -> None:
    def add(column: str, length: int) -> None:
        row: dict[str, object] = {c.name: 999_999 for c in table.columns if not c.nullable}
        row[column] = "x" * length
        names, marks = ", ".join(row), ", ".join("?" * len(row))
        conn.execute(
            f"INSERT INTO {table.name} ({names}) VALUES ({marks})",  # noqa: S608
            tuple(row.values()),
        )

    for column in table.columns:
        if column.primary_key and len(table.primary_key) == 1 and str(column.type) == "INTEGER":
            continue  # the number of the row: SQLite takes nothing else
        most = limit(table.name, column.name)
        add(column.name, most)
        database._require_short(conn)
        conn.rollback()
        add(column.name, most + 1)
        with pytest.raises(CopyError) as error:
            database._require_short(conn)
        assert error.value.reason == "database_long_values", column.name
        conn.rollback()


def _checks(table: Table) -> str:
    every = [*table.constraints, *(k for c in table.columns for k in c.constraints)]
    return "\n".join(str(c.sqltext) for c in every if isinstance(c, CheckConstraint))


def test_what_the_database_admits_fits() -> None:
    """A copy made by Caudal is never refused: the limits of the tables are below these."""
    seen = 0
    for table in TABLES:
        for name, size, most in re.findall(
            r"length\((?:CAST\()?(\w+)( AS BLOB\))?\) (?:<=|BETWEEN \d+ AND) (\d+)", _checks(table)
        ):
            seen += 1
            each = 1 if size else 4  # bytes of a character
            assert int(most) * each <= limit(table.name, name), f"{table.name}.{name}"
    assert seen > 40


def test_a_text_without_limit_is_looked_at() -> None:
    found = set()
    for table in TABLES:
        text = _checks(table)
        for column in table.columns:
            name = column.name
            if type(column.type) is not Text or name.endswith(("_at", "_by")) or name == "at":
                continue
            limited = rf"\b{name} (IN \(|NOT GLOB )|length\((CAST\()?{name}\b"
            if not re.search(limited, text):
                found.add(f"{table.name}.{name}")
    assert found == WITHOUT_LIMIT
