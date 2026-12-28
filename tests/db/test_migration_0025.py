"""Migration 0025 (SPEC 16.4.1): it adds, changes nothing, and can be undone. Invented data."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from alembic import command
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import IntegrityError

from app.db.engine import alembic_config, create_db_engine

NOW = "2026-01-01T00:00:00.000Z"
NEW = {
    "reference",
    "reference_part",
    "portfolio",
    "portfolio_position",
    "portfolio_target",
    "account_broker_fee",
}


def run(engine: Engine, *statements: str) -> None:
    with engine.begin() as c:
        for statement in statements:
            c.execute(text(statement), {"now": NOW} if ":now" in statement else {})


def rows(engine: Engine, sql: str) -> list[Any]:
    with engine.connect() as c:
        return [tuple(r) for r in c.execute(text(sql))]


@pytest.fixture
def engine(tmp_path: Path) -> Any:
    built = create_db_engine(tmp_path / "m.db")
    command.upgrade(alembic_config(built), "0024")
    run(
        built,
        "INSERT INTO institution (id, name, created_at, updated_at) VALUES (1, 'I', :now, :now)",
        "INSERT INTO account (id, institution_id, name, type, currency, cash_tracking,"
        " counts_as_liquidity, created_at, updated_at)"
        " VALUES (1, 1, 'Uno', 'brokerage', 'EUR', 0, 0, :now, :now),"
        " (2, 1, 'Dos', 'brokerage', 'EUR', 0, 0, :now, :now)",
        "INSERT INTO instrument (id, isin, name, kind, asset_class, currency, created_at,"
        " updated_at) VALUES (1, 'XX0000000017', 'Fondo A', 'fund', 'equity', 'EUR', :now, :now),"
        " (2, 'XX0000000025', 'ETF B', 'etf', 'equity', 'EUR', :now, :now)",
    )
    yield built
    built.dispose()


def up(engine: Engine) -> None:
    command.upgrade(alembic_config(engine), "0025")


def portfolio(ident: int, name: str) -> str:
    return (
        "INSERT INTO portfolio (id, name, created_at, updated_at)"  # noqa: S608 - fixed text
        f" VALUES ({ident}, '{name}', :now, :now)"
    )


def test_it_only_adds(engine: Engine) -> None:
    before = rows(engine, "SELECT * FROM instrument"), rows(engine, "SELECT * FROM account")
    up(engine)
    assert set(inspect(engine).get_table_names()) >= NEW
    assert [r[-1] for r in rows(engine, "SELECT * FROM instrument")] == [None, None]
    assert [r[:-1] for r in rows(engine, "SELECT * FROM instrument")] == before[0]
    assert rows(engine, "SELECT * FROM account") == before[1]
    for table in NEW:
        assert rows(engine, f"SELECT * FROM {table}") == []  # noqa: S608 - fixed names
    command.downgrade(alembic_config(engine), "0024")
    assert not set(inspect(engine).get_table_names()) & NEW
    assert rows(engine, "SELECT * FROM instrument") == before[0]


def test_the_defaults_are_those_of_the_specification(engine: Engine) -> None:
    up(engine)
    run(engine, portfolio(1, "P"), "INSERT INTO account_broker_fee (account_id) VALUES (1)")
    assert rows(
        engine,
        "SELECT band_points, band_ratio, max_sale_cost, price_buffer_pct, reference_id"
        " FROM portfolio",
    ) == [("5.0000", "0.2500", "0.0000", "0.0000", None)]
    assert rows(engine, "SELECT fixed, pct, minimum FROM account_broker_fee") == [
        ("0.0000", "0.0000", "0.0000")
    ]


@pytest.mark.parametrize(
    "statement",
    [
        # the same position in two portfolios
        "INSERT INTO portfolio_position (account_id, instrument_id, portfolio_id)"
        " VALUES (1, 1, 1), (1, 1, 2)",
        "INSERT INTO portfolio_target (portfolio_id, instrument_id, target_pct)"
        " VALUES (1, 1, '100.0001')",
        "INSERT INTO portfolio_target (portfolio_id, instrument_id, min_buy) VALUES (1, 1, '-1')",
        "INSERT INTO reference (name, kind, created_at, updated_at)"
        " VALUES ('R', 'fixed', :now, :now)",
        "INSERT INTO reference (name, kind, annual_rate_pct, created_at, updated_at)"
        " VALUES ('R', 'mix', '2.0000', :now, :now)",
        "UPDATE instrument SET annual_cost_pct = '20.0001' WHERE id = 1",
        "UPDATE instrument SET annual_cost_pct = '-0.0001' WHERE id = 1",
        "INSERT INTO account_broker_fee (account_id, pct) VALUES (1, '100.0001')",
        portfolio(3, "P1"),
    ],
)
def test_what_cannot_be(engine: Engine, statement: str) -> None:
    up(engine)
    run(engine, portfolio(1, "P1"), portfolio(2, "P2"))
    with pytest.raises(IntegrityError):
        run(engine, statement)


def test_what_goes_with_what(engine: Engine) -> None:
    """A portfolio takes its positions and targets; a reference only leaves it without one; and an
    instrument with a target, or in a reference, cannot be deleted under them."""
    up(engine)
    run(
        engine,
        "INSERT INTO reference (id, name, kind, created_at, updated_at)"
        " VALUES (1, 'R', 'mix', :now, :now)",
        "INSERT INTO reference_part (reference_id, instrument_id, weight_pct)"
        " VALUES (1, 2, '100.0000')",
        portfolio(1, "P"),
        "UPDATE portfolio SET reference_id = 1",
        "INSERT INTO portfolio_position (account_id, instrument_id, portfolio_id)"
        " VALUES (1, 1, 1), (2, 1, 1)",
        "INSERT INTO portfolio_target (portfolio_id, instrument_id, target_pct, buy_account_id)"
        " VALUES (1, 1, '100.0000', 2)",
    )
    for ident in (1, 2):
        with pytest.raises(IntegrityError):
            run(engine, f"DELETE FROM instrument WHERE id = {ident}")  # noqa: S608 - fixed ids
    run(engine, "DELETE FROM account WHERE id = 2", "DELETE FROM reference")
    assert rows(engine, "SELECT account_id FROM portfolio_position") == [(1,)]
    assert rows(engine, "SELECT buy_account_id FROM portfolio_target") == [(None,)]
    assert rows(engine, "SELECT reference_id FROM portfolio") == [(None,)]
    assert rows(engine, "SELECT * FROM reference_part") == []
    run(engine, "DELETE FROM portfolio")
    assert rows(engine, "SELECT * FROM portfolio_position") == []
    assert rows(engine, "SELECT * FROM portfolio_target") == []
