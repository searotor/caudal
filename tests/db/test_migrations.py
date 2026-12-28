from __future__ import annotations

import re
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

from app.db.engine import alembic_config, check_database, create_db_engine, upgrade_to_head
from app.db.models import Base


def _tables(engine: Engine) -> set[str]:
    with engine.connect() as c:
        rows = c.execute(
            text("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")
        )
        return {r[0] for r in rows}


def test_upgrade_downgrade_upgrade(tmp_path: Path) -> None:
    engine = create_db_engine(tmp_path / "c.db")
    cfg = alembic_config(engine)
    command.upgrade(cfg, "head")
    assert set(Base.metadata.tables) | {"alembic_version"} == _tables(engine)
    command.downgrade(cfg, "base")
    assert _tables(engine) == {"alembic_version"}
    command.upgrade(cfg, "head")
    assert set(Base.metadata.tables) | {"alembic_version"} == _tables(engine)
    engine.dispose()


@pytest.mark.filterwarnings("ignore::sqlalchemy.exc.SAWarning", "ignore::UserWarning")
def test_metadata_matches_migration(engine: Engine) -> None:
    with engine.connect() as c:
        diff = compare_metadata(
            MigrationContext.configure(c, opts={"compare_type": True}), Base.metadata
        )
    assert diff == []


def _normalise(sql: str) -> list[str]:
    """Canonical form: top-level comma-separated items, sorted (constraint order is irrelevant)."""
    flat = (
        re.sub(r"\s+", " ", sql.replace('"', "").replace("`", ""))
        .replace("( ", "(")
        .replace(" )", ")")
        .strip()
    )
    if not flat.startswith("CREATE TABLE"):
        return [flat]
    head, _, rest = flat.partition("(")
    flat = rest[: rest.rindex(")")]
    items: list[str] = [head.strip()]
    depth, quote, current = 0, False, ""
    for ch in flat:
        if ch == "'":
            quote = not quote
        if not quote:
            depth += ch == "("
            depth -= ch == ")"
        if ch == "," and depth == 0 and not quote:
            items.append(current.strip())
            current = ""
        else:
            current += ch
    items.append(current.strip())
    return sorted(items)


def test_ddl_matches_models(engine: Engine, tmp_path: Path) -> None:
    """Checks, partial and expression indexes are not compared by Alembic: compare the DDL."""
    other = create_db_engine(tmp_path / "models.db")
    Base.metadata.create_all(other)

    def schema(e: Engine) -> dict[str, list[str]]:
        with e.connect() as c:
            rows = c.execute(
                text(
                    "SELECT name, sql FROM sqlite_master "
                    "WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%' "
                    "AND name <> 'alembic_version'"
                )
            )
            return {r[0]: _normalise(r[1]) for r in rows}

    migrated, from_models = schema(engine), schema(other)
    other.dispose()
    assert migrated.keys() == from_models.keys()
    for name in migrated:
        assert migrated[name] == from_models[name], name


def test_startup_check_ok_and_failures(tmp_path: Path) -> None:
    from app.db.engine import DatabaseStartupError

    engine = create_db_engine(tmp_path / "c.db")
    with pytest.raises(DatabaseStartupError) as e1:  # not migrated
        check_database(engine)
    assert e1.value.code == "E_DB_REVISION"
    upgrade_to_head(engine)
    check_database(engine)
    engine.dispose()

    corrupt = tmp_path / "bad.db"
    corrupt.write_bytes(b"this is not a database" * 100)
    bad = create_db_engine(corrupt)
    with pytest.raises(DatabaseStartupError) as e2:
        check_database(bad)
    assert e2.value.code in {"E_DB_UNREADABLE", "E_DB_INTEGRITY", "E_DB_CORRUPT"}
    bad.dispose()


def test_pragmas_on_every_connection(engine: Engine) -> None:
    for _ in range(3):
        with engine.connect() as c:
            assert c.execute(text("PRAGMA foreign_keys")).scalar() == 1
            assert c.execute(text("PRAGMA busy_timeout")).scalar() == 5000
            assert c.execute(text("PRAGMA journal_mode")).scalar() == "wal"


_TS = "2024-01-01T00:00:00Z"


def _seed_0002(engine: Engine) -> None:
    """Invented rows at revision 0002: two paired transfers, a buy and a deleted movement."""
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO institution (id, name, created_at, updated_at) "
                "VALUES (1, 'Qz Bank', :t, :t)"
            ),
            {"t": _TS},
        )
        c.execute(
            text(
                "INSERT INTO account (id, institution_id, name, type, currency, cash_tracking, "
                "counts_as_liquidity, created_at, updated_at) "
                "VALUES (1, 1, 'Main', 'brokerage', 'EUR', 1, 0, :t, :t), "
                "(2, 1, 'Other', 'brokerage', 'EUR', 1, 0, :t, :t)"
            ),
            {"t": _TS},
        )
        c.execute(
            text(
                "INSERT INTO instrument (id, isin, name, kind, asset_class, currency, created_at, "
                "updated_at) VALUES (1, 'QZ0000000017', 'Qz Fund', 'fund', 'equity', 'EUR', :t, :t)"
            ),
            {"t": _TS},
        )
        rows = [
            (1, 1, "buy", "10.00000000", "-100.0000", None),
            (2, 1, "transfer_out", "-10.00000000", "0.0000", None),
            (3, 2, "transfer_in", "10.00000000", "0.0000", None),
            (9, 1, "buy", "1.00000000", "-10.0000", None),
        ]
        for mid, acc, kind, units, amount, peer in rows:
            c.execute(
                text(
                    "INSERT INTO movement (id, account_id, instrument_id, type, trade_date, units, "
                    "amount, currency, origin, transfer_peer_id) VALUES "
                    "(:id, :acc, 1, :kind, '2024-01-02', :units, :amount, 'EUR', 'manual', :peer)"
                ),
                {
                    "id": mid,
                    "acc": acc,
                    "kind": kind,
                    "units": units,
                    "amount": amount,
                    "peer": peer,
                },
            )
        c.execute(text("UPDATE movement SET transfer_peer_id = 3 WHERE id = 2"))
        c.execute(text("UPDATE movement SET transfer_peer_id = 2 WHERE id = 3"))
        c.execute(text("DELETE FROM movement WHERE id = 9"))


def _peers(engine: Engine) -> list[tuple[int, int | None]]:
    with engine.connect() as c:
        return [
            (r[0], r[1])
            for r in c.execute(text("SELECT id, transfer_peer_id FROM movement ORDER BY id"))
        ]


def _seq(engine: Engine) -> int:
    with engine.connect() as c:
        return int(
            c.execute(text("SELECT seq FROM sqlite_sequence WHERE name = 'movement'")).scalar_one()
        )


def _fk_problems(engine: Engine) -> list[object]:
    with engine.connect() as c:
        return list(c.execute(text("PRAGMA foreign_key_check")))


def test_0003_keeps_pairs_and_sequence_and_round_trips(tmp_path: Path) -> None:
    """0003 rebuilds `movement`: transfer pairs, AUTOINCREMENT and data survive both ways."""
    engine = create_db_engine(tmp_path / "c.db")
    cfg = alembic_config(engine)
    command.upgrade(cfg, "0002")
    _seed_0002(engine)
    before = _peers(engine)
    assert before == [(1, None), (2, 3), (3, 2)]
    assert _seq(engine) == 9

    command.upgrade(cfg, "0003")
    assert _peers(engine) == before
    assert _seq(engine) == 9
    assert _fk_problems(engine) == []
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO movement (account_id, instrument_id, type, trade_date, amount, "
                "currency, origin, split_from, split_to) VALUES "
                "(1, 1, 'split', '2024-02-01', '0.0000', 'EUR', 'manual', 1, 10)"
            )
        )
        new_id = c.execute(text("SELECT max(id) FROM movement")).scalar_one()
    assert new_id == 10  # the deleted id 9 is never reused

    command.downgrade(cfg, "0002")
    assert _peers(engine) == before  # the split is removed with its columns
    assert _fk_problems(engine) == []
    with engine.connect() as c:
        cols = {r[1] for r in c.execute(text("PRAGMA table_info(movement)"))}
        ddl = c.execute(text("SELECT sql FROM sqlite_master WHERE name = 'movement'")).scalar_one()
    assert "split_from" not in cols
    assert "split_to" not in cols
    assert "AUTOINCREMENT" in ddl
    assert "'split'" not in ddl
    engine.dispose()


def test_0003_import_batch_state_keeps_child_rows_both_ways(tmp_path: Path) -> None:
    """`import_batch.state` is added and dropped in place: cascades must not delete children."""
    engine = create_db_engine(tmp_path / "c.db")
    cfg = alembic_config(engine)
    command.upgrade(cfg, "0003")
    batch_sql = (
        "INSERT INTO import_batch (created_at, source, kind, file_sha256, file_name, file_size,"
        " status, counts, created_by, state) VALUES ('x', 'profile', 'prices', :h, 'f.csv', 1,"
        " 'preview', '{}', 'user:1', '{\"a\": 1}')"
    )
    with engine.begin() as c:
        c.execute(text(batch_sql), {"h": "0" * 64})
        c.execute(
            text(
                "INSERT INTO import_row (batch_id, sheet_index, row_number, status)"
                " VALUES (1, 1, 2, 'ok')"
            )
        )
    command.downgrade(cfg, "0002")
    with engine.connect() as c:
        cols = {r[1] for r in c.execute(text("PRAGMA table_info(import_batch)"))}
        assert "state" not in cols
        assert c.execute(text("SELECT count(*) FROM import_row")).scalar_one() == 1
    assert _fk_problems(engine) == []
    command.upgrade(cfg, "0003")
    with engine.connect() as c:
        assert c.execute(text("SELECT state FROM import_batch")).scalar_one() == "{}"
        assert c.execute(text("SELECT count(*) FROM import_row")).scalar_one() == 1
    engine.dispose()


def test_0003_price_replaced_is_a_plain_table_both_ways(tmp_path: Path) -> None:
    """`price_replaced` is created and dropped without rebuilding `price` (cascades keep rows)."""
    engine = create_db_engine(tmp_path / "c.db")
    cfg = alembic_config(engine)
    command.upgrade(cfg, "0003")
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO instrument (isin, name, kind, asset_class, currency, created_at, "
                "updated_at) "
                "VALUES ('QZ0000000009', 'Qz', 'fund', 'equity', 'EUR', 'x', 'x')"
            )
        )
        c.execute(
            text(
                "INSERT INTO import_batch (created_at, source, kind, file_sha256, file_name,"
                " file_size, status, counts, created_by) VALUES ('x', 'price_csv', 'prices', :h,"
                " 'f.csv', 1, 'committed', '{}', 'user:1')"
            ),
            {"h": "0" * 64},
        )
        c.execute(
            text(
                "INSERT INTO price (instrument_id, on_date, price, currency, source, "
                "import_batch_id, fetched_at) VALUES "
                "(1, '2024-01-01', '1.0', 'EUR', 'import', 1, 'x')"
            )
        )
        c.execute(
            text(
                "INSERT INTO price_replaced (batch_id, instrument_id, on_date, price, currency,"
                " source, needs_review, fetched_at) VALUES (1, 1, '2024-01-01', '0.9', 'EUR',"
                " 'provider', 0, 'x')"
            )
        )
    command.downgrade(cfg, "0002")
    with engine.connect() as c:
        tables = {r[0] for r in c.execute(text("SELECT name FROM sqlite_master"))}
        assert "price_replaced" not in tables
        assert c.execute(text("SELECT count(*) FROM price")).scalar_one() == 1
    assert _fk_problems(engine) == []
    command.upgrade(cfg, "0003")
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM price_replaced")).scalar_one() == 0
        assert c.execute(text("SELECT count(*) FROM price")).scalar_one() == 1
    engine.dispose()


def test_0004_backfills_markers_keeps_pairs_and_sequence_and_round_trips(tmp_path: Path) -> None:
    """0004 rebuilds `movement`: pairs and sequence survive; the old text markers become columns."""
    engine = create_db_engine(tmp_path / "c.db")
    cfg = alembic_config(engine)
    command.upgrade(cfg, "0002")
    _seed_0002(engine)
    command.upgrade(cfg, "0003")
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO movement (id, account_id, instrument_id, type, trade_date, units, "
                "amount, currency, origin, description, external_id) VALUES "
                "(20, 1, 1, 'adjustment', '2024-03-01', '2.00000000', '0.0000', 'EUR', "
                "'reconciliation', 'posición de apertura', 'W_OPENING_COST_ESTIMATED'), "
                "(21, 1, 1, 'adjustment', '2024-03-01', '1.00000000', '0.0000', 'EUR', "
                "'reconciliation', 'ajuste de conciliación', NULL), "
                "(22, 1, 1, 'buy', '2024-03-02', '1.00000000', '-5.0000', 'EUR', 'manual', "
                "'posición de apertura', 'W_OPENING_COST_ESTIMATED')"
            )
        )
    before = _peers(engine)
    seq = _seq(engine)

    command.upgrade(cfg, "0004")
    assert _peers(engine) == before
    assert _seq(engine) == seq
    assert _fk_problems(engine) == []
    with engine.connect() as c:
        rows = {
            r[0]: tuple(r[1:])
            for r in c.execute(
                text(
                    "SELECT id, reconciliation_kind, reconciliation_snapshot_id, cost_estimated, "
                    "external_id FROM movement WHERE id >= 20"
                )
            )
        }
    assert rows[20] == ("opening", None, 1, None)
    assert rows[21] == ("adjust", None, 0, None)
    assert rows[22] == (None, None, 0, "W_OPENING_COST_ESTIMATED")  # a manual row is untouched

    command.downgrade(cfg, "0003")
    assert _peers(engine) == before
    assert _seq(engine) == seq
    assert _fk_problems(engine) == []
    with engine.connect() as c:
        cols = {r[1] for r in c.execute(text("PRAGMA table_info(movement)"))}
        back = {
            r[0]: (r[1], r[2])
            for r in c.execute(
                text("SELECT id, description, external_id FROM movement WHERE id IN (20, 21)")
            )
        }
    assert not cols & {"reconciliation_kind", "reconciliation_snapshot_id", "cost_estimated"}
    assert back[20] == ("posición de apertura", "W_OPENING_COST_ESTIMATED")
    assert back[21] == ("ajuste de conciliación", None)
    command.upgrade(cfg, "0004")
    assert _fk_problems(engine) == []
    engine.dispose()


def test_opening_unique_index_exists_with_its_where(tmp_path: Path) -> None:
    engine = create_db_engine(tmp_path / "idx.db")
    upgrade_to_head(engine)
    with engine.connect() as c:
        sql = c.execute(
            text("SELECT sql FROM sqlite_master WHERE type='index' AND name='ux_movement_opening'")
        ).scalar_one()
    engine.dispose()
    normalized = " ".join(sql.split())
    assert normalized.startswith("CREATE UNIQUE INDEX ux_movement_opening ON movement")
    assert "ifnull(instrument_id, 0)" in normalized
    assert normalized.endswith("WHERE reconciliation_kind = 'opening'")


def test_0009_moves_planned_expenses_and_the_downgrade_is_lossy_as_documented(
    tmp_path: Path,
) -> None:
    engine = create_db_engine(tmp_path / "f.db")
    cfg = alembic_config(engine)
    command.upgrade(cfg, "0008")
    ts = "2025-01-01T00:00:00.000Z"
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO planned_expense (id, name, amount, currency, first_due, recurrence,"
                " until, holder_id, active, created_at, updated_at, category_id) VALUES"
                " (3, 'Invented rent', '800.0000', 'EUR', '2025-01-05', 'monthly', NULL, NULL, 1,"
                " :t, :t, NULL),"
                " (7, 'Invented fee', '12.5000', 'USD', '2025-02-01', 'none', '2025-03-01', NULL,"
                " 0, :t, :t, NULL)"
            ),
            {"t": ts},
        )
    select_old = text(
        "SELECT id, name, amount, currency, first_due, recurrence, until, holder_id, active,"
        " created_at, updated_at, category_id FROM planned_expense ORDER BY id"
    )
    with engine.connect() as c:
        before = c.execute(select_old).all()

    command.upgrade(cfg, "0009")
    with engine.connect() as c:
        rows = c.execute(
            text(
                "SELECT id, direction, amount, amount_kind, amount_min, origin, account_id,"
                " months, length(tracked_from) FROM planned_item ORDER BY id"
            )
        ).all()
        assert [tuple(r) for r in rows] == [
            (3, "expense", "800.0000", "fixed", None, "manual", None, None, 10),
            (7, "expense", "12.5000", "fixed", None, "manual", None, None, 10),
        ]
        assert "planned_expense" not in _tables(engine)
        assert list(c.execute(text("PRAGMA foreign_key_check"))) == []
    with engine.begin() as c:  # what the old table cannot hold
        for item_id, direction, recurrence, months in (
            (8, "income", "monthly", None),
            (9, "expense", "months", "6,12"),
        ):
            c.execute(
                text(
                    "INSERT INTO planned_item (id, direction, name, amount, currency, first_due,"
                    " recurrence, months, tracked_from, active, created_at, updated_at) VALUES"
                    " (:i, :d, 'Invented', '5.0000', 'EUR', '2025-06-01', :r, :m, '2025-06-01', 1,"
                    " :t, :t)"
                ),
                {"i": item_id, "d": direction, "r": recurrence, "m": months, "t": ts},
            )

    command.downgrade(cfg, "0008")
    with engine.connect() as c:
        assert c.execute(select_old).all() == before
    assert not {"planned_item", "planned_link", "forecast_dismissal"} & _tables(engine)
    command.upgrade(cfg, "head")
    engine.dispose()


def test_0026_keeps_the_budget_and_its_downgrade_drops_only_what_is_new(tmp_path: Path) -> None:
    engine = create_db_engine(tmp_path / "g.db")
    cfg = alembic_config(engine)
    command.upgrade(cfg, "0025")
    insert = text(
        "INSERT INTO budget_line (id, category_id, direction, kind, amount, origin, valid_from,"
        " created_at) VALUES (:id, NULL, 'expense', :kind, :amount, 'edited', '2025-06-01',"
        " '2025-06-01T00:00:00.000Z')"
    )
    old = [
        {"id": 3, "kind": "usual", "amount": "250.0100"},
        {"id": 7, "kind": "contingency", "amount": "35.0000"},
    ]
    with engine.begin() as c:
        c.execute(insert, old)
    select = text("SELECT id, kind, amount, origin, valid_from FROM budget_line ORDER BY id")
    with engine.connect() as c:
        before = c.execute(select).all()
        columns = c.execute(text("PRAGMA table_info(budget_line)")).all()

    command.upgrade(cfg, "0026")
    with engine.connect() as c:
        assert c.execute(select).all() == before
        assert c.execute(text("PRAGMA table_info(budget_line)")).all() == columns
        assert list(c.execute(text("PRAGMA foreign_key_check"))) == []
    with engine.begin() as c:
        c.execute(insert, [{"id": 10, "kind": "total", "amount": "300.0000"},
                           {"id": 11, "kind": "month", "amount": "320.0000"}])  # fmt: skip
        c.execute(text("INSERT INTO setting (key, value) VALUES ('budget_version', '2')"))
    with pytest.raises(IntegrityError), engine.begin() as c:  # one amount from each month
        c.execute(insert, [{"id": 12, "kind": "total", "amount": "1.0000"}])

    command.downgrade(cfg, "0025")
    with engine.connect() as c:
        assert c.execute(select).all() == before
        assert "budget_one_off" not in _tables(engine)
        assert c.scalar(text("SELECT count(*) FROM setting WHERE key = 'budget_version'")) == 0
    with pytest.raises(IntegrityError), engine.begin() as c:
        c.execute(insert, [{"id": 10, "kind": "total", "amount": "300.0000"}])
    command.upgrade(cfg, "head")
    engine.dispose()
