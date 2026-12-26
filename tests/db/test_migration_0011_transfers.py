"""Block T of migration 0011 (SPEC 6.8.10): invented data only."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import IntegrityError

from app.db.engine import alembic_config, create_db_engine

NOW = "2026-01-01T00:00:00.000Z"


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    built = create_db_engine(tmp_path / "t.db")
    command.upgrade(alembic_config(built), "0010")
    yield built
    built.dispose()


def seed(engine: Engine) -> None:
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO institution (id, name, created_at, updated_at)"
                " VALUES (1, 'Invented', :n, :n)"
            ),
            {"n": NOW},
        )
        c.execute(
            text(
                "INSERT INTO account (id, institution_id, name, type, currency, cash_tracking,"
                " counts_as_liquidity, created_at, updated_at)"
                " VALUES (1, 1, 'Cash', 'current', 'EUR', 1, 1, :n, :n)"
            ),
            {"n": NOW},
        )
        for movement_id, kind, amount in ((1, "withdrawal", "-5"), (2, "contribution", "5")):
            c.execute(
                text(
                    "INSERT INTO movement (id, account_id, type, trade_date, seq, amount,"
                    " currency, origin)"
                    " VALUES (:id, 1, :kind, '2025-01-01', 0, :amount, 'EUR', 'manual')"
                ),
                {"id": movement_id, "kind": kind, "amount": amount},
            )
        c.execute(
            text(
                "INSERT INTO movement_match (id, kind, status, first_id, second_id, created_at,"
                " created_by) VALUES (7, 'transfer', 'dismissed', 1, 2, :n, 'u')"
            ),
            {"n": NOW},
        )


def rows(engine: Engine) -> list[tuple[object, ...]]:
    with engine.connect() as c:
        query = text(
            "SELECT id, kind, status, action, first_id, second_id, original, created_at"
            " FROM movement_match ORDER BY id"
        )
        return [tuple(r) for r in c.execute(query)]


GROUP = text(
    "INSERT INTO movement_match (kind, status, first_id, second_id, shape, quality, legs_key,"
    " compare_currency, residual, original, created_at, created_by) VALUES ('security_transfer',"
    " :status, 1, :second, :shape, 'exact', :key, 'EUR', '0.0000', :original, :n, 'u')"
)


def test_upgrade_keeps_the_matches_checks_and_downgrade_restores(engine: Engine) -> None:
    seed(engine)
    before = rows(engine)
    config = alembic_config(engine)
    command.upgrade(config, "0011")
    assert rows(engine) == before
    good = {
        "status": "applied",
        "second": None,
        "shape": "one_to_many",
        "key": "a" * 64,
        "original": '{"group":[{"id":2,"cost_override":"3.0000"}]}',
        "n": NOW,
    }
    for bad in ({"shape": None}, {"key": None}, {"second": 2}):
        with pytest.raises(IntegrityError), engine.begin() as c:
            c.execute(GROUP, {**good, **bad})
    with pytest.raises(IntegrityError), engine.begin() as c:
        c.execute(text("UPDATE movement SET transfer_value = '0' WHERE id = 1"))
    leg = text(
        "INSERT INTO movement_match_leg (match_id, movement_id, role, ordinal, weight,"
        " value_source) VALUES (:match, :movement, 'in', :ordinal, '1.0000', 'declared')"
    )
    with engine.begin() as c:
        c.execute(GROUP, good)
        c.execute(text("UPDATE movement SET transfer_value = '12.5000' WHERE id = 1"))
        match = c.execute(text("SELECT max(id) FROM movement_match")).scalar_one()
        c.execute(leg, {"match": match, "movement": 2, "ordinal": 1})
    for bad_leg in (
        {"match": match, "movement": 1, "ordinal": 13},
        {"match": 7, "movement": 2, "ordinal": 0},  # a movement in two groups
    ):
        with pytest.raises(IntegrityError), engine.begin() as c:
            c.execute(leg, bad_leg)
    command.downgrade(config, "0010")
    assert rows(engine) == before
    assert "movement_match_leg" not in inspect(engine).get_table_names()
    assert "transfer_value" not in {x["name"] for x in inspect(engine).get_columns("movement")}
    with engine.connect() as c:
        restored = c.execute(text("SELECT cost_override FROM movement WHERE id = 2")).scalar_one()
    assert restored == "3.0000"
    command.upgrade(config, "head")
