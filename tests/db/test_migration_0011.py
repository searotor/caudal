"""Migration 0011 (SPEC 4.2, 13 row 8c criterion 1): tables, category, checks and downgrade."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.types import MovementType
from app.db import models as m
from app.db.engine import alembic_config, create_db_engine

NEW_TABLES = {
    "value_series",
    "value_index",
    "depreciation_table",
    "asset",
    "asset_holder",
    "asset_valuation",
    "loan",
    "loan_holder",
    "loan_asset",
    "loan_rate_period",
    "loan_event",
    "loan_payment_link",
    "movement_match_leg",  # block T (SPEC 6.8.10)
}
NOW = "2026-01-01T00:00:00.000Z"


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    built = create_db_engine(tmp_path / "m.db")
    command.upgrade(alembic_config(built), "0010")
    yield built
    built.dispose()


def categories(engine: Engine) -> list[tuple[str, str]]:
    with engine.connect() as c:
        rows = c.execute(
            text("SELECT system_key, kind FROM category WHERE system_key IS NOT NULL ORDER BY id")
        )
        return [(str(a), str(b)) for a, b in rows]


def test_upgrade_and_downgrade_are_reversible(engine: Engine) -> None:
    config = alembic_config(engine)
    before_tables = set(inspect(engine).get_table_names())
    before = categories(engine)
    command.upgrade(config, "0011")
    assert set(inspect(engine).get_table_names()) - before_tables == NEW_TABLES
    assert categories(engine) == [*before, ("expense.loan_interest", "expense")]
    with engine.connect() as c:
        rows = c.execute(text("SELECT pct FROM depreciation_table ORDER BY min_years")).all()
    assert [int(float(r[0])) for r in rows] == [
        100, 84, 67, 56, 47, 39, 34, 28, 24, 19, 17, 13, 10,
    ]  # fmt: skip
    command.downgrade(config, "0010")
    assert set(inspect(engine).get_table_names()) == before_tables
    assert categories(engine) == before
    command.upgrade(config, "head")


SERIES = text(
    "INSERT INTO value_series (id, source, code, name, frequency, active, confirmed_at,"
    " confirmed_by) VALUES (1, 'manual', 'c', 'n', 'monthly', 1, :now, 'u')"
)
POINT = text(
    "INSERT INTO value_index (series_id, on_date, value, origin, needs_review, fetched_at)"
    " VALUES (1, '2025-01-01', :value, :origin, 0, :now)"
)


def test_constraints_reject_bad_rows(engine: Engine) -> None:
    command.upgrade(alembic_config(engine), "0011")
    with engine.begin() as c:
        c.execute(SERIES, {"now": NOW})
    bad = [
        (POINT, {"value": "0", "origin": "manual"}),  # not positive
        (POINT, {"value": "1", "origin": "guess"}),
        (SERIES, {}),  # same source and code
    ]
    for statement, values in bad:
        with pytest.raises(IntegrityError), engine.begin() as c:
            c.execute(statement, {"now": NOW, **values})


def test_downgrade_refuses_while_the_category_is_in_use(engine: Engine) -> None:
    config = alembic_config(engine)
    command.upgrade(config, "0011")
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO category (parent_id, kind, name)"
                " SELECT id, kind, 'Invented' FROM category"
                " WHERE system_key = 'expense.loan_interest'"
            )
        )
    with pytest.raises(RuntimeError, match="in use"):
        command.downgrade(config, "0010")
    assert set(inspect(engine).get_table_names()) >= NEW_TABLES  # nothing was dropped
    assert ("expense.loan_interest", "expense") in categories(engine)
    with engine.begin() as c:
        c.execute(text("DELETE FROM category WHERE system_key IS NULL"))
    command.downgrade(config, "0010")
    assert ("expense.loan_interest", "expense") not in categories(engine)


def schema(engine: Engine) -> dict[tuple[str, str], tuple[str, str]]:
    """(type, name) -> (table, CREATE statement) of everything in `sqlite_master`."""
    with engine.connect() as c:
        rows = c.execute(text("SELECT type, name, tbl_name, sql FROM sqlite_master")).all()
    return {(str(t), str(n)): (str(tb), str(sql)) for t, n, tb, sql in rows}


def _parts(sql: str) -> list[str]:
    """The clauses of a CREATE statement, so that a table rebuild that only reorders its
    constraints compares equal."""
    lines = sql.replace('CREATE TABLE "movement_match"', "CREATE TABLE movement_match")
    return sorted(" ".join(x.split()).rstrip(",") for x in lines.splitlines() if x.strip())


def test_earlier_tables_keep_their_schema(engine: Engine) -> None:
    config = alembic_config(engine)
    before = schema(engine)
    command.upgrade(config, "0011")
    after = schema(engine)
    touched = {"movement", "movement_match"}  # block T: a new column and a rebuild
    for key, (table, sql) in before.items():
        if table not in touched:
            assert after[key] == (table, sql), key
    command.downgrade(config, "0010")
    restored = schema(engine)
    assert set(restored) == set(before)
    for key, (_table, sql) in before.items():
        assert _parts(restored[key][1]) == _parts(sql), key


def test_upgrade_and_downgrade_empty_the_derived_cache(engine: Engine) -> None:
    config = alembic_config(engine)

    def fill() -> None:
        with engine.begin() as c:
            c.execute(
                text(
                    "INSERT OR IGNORE INTO institution (id, name, created_at, updated_at)"
                    " VALUES (1, 'Invented', :now, :now)"
                ),
                {"now": NOW},
            )
        with engine.begin() as c:
            # plain SQL: the model has columns that this older schema does not have yet
            c.execute(
                text(
                    "INSERT OR IGNORE INTO account (id, institution_id, name, type, currency,"
                    " cash_tracking, counts_as_liquidity, created_at, updated_at)"
                    " VALUES (1, 1, 'Cash', 'current', 'EUR', 1, 1, :now, :now)"
                ),
                {"now": NOW},
            )
            c.execute(
                text(
                    "INSERT INTO daily_account_value (account_id, on_date, value_base,"
                    " cost_base, flags) VALUES (1, '2025-01-01', '1.0000', '1.0000', 0)"
                )
            )
            c.execute(
                text(
                    "INSERT INTO daily_flow (on_date, to_account_id, value_base)"
                    " VALUES ('2025-01-01', 1, '1.0000')"
                )
            )

    def cached() -> int:
        with engine.connect() as c:
            return int(
                c.execute(
                    text(
                        "SELECT (SELECT COUNT(*) FROM daily_account_value)"
                        " + (SELECT COUNT(*) FROM daily_flow)"
                    )
                ).scalar_one()
            )

    fill()
    command.upgrade(config, "0011")
    assert cached() == 0
    fill()
    command.downgrade(config, "0010")
    assert cached() == 0


def _account() -> m.Account:
    return m.Account(
        id=1,
        institution_id=1,
        name="Cash",
        currency="EUR",
        type=m.AccountType.CURRENT,
        cash_tracking=True,
        counts_as_liquidity=True,
    )


def _asset(**changes: Any) -> m.Asset:
    values: dict[str, Any] = {
        "name": "Invented thing",
        "asset_class": m.AssetClass.REAL_ESTATE,
        "subtype": m.AssetSubtype.HOME,
        "currency": "EUR",
        "acquired_on": date(2025, 1, 1),
        "acquisition_price": Decimal(1),
        "model": m.ValuationModelKind.NONE,
    }
    return m.Asset(**{**values, **changes})


def _loan(**changes: Any) -> m.Loan:
    values: dict[str, Any] = {
        "name": "Invented loan",
        "purpose": m.LoanPurpose.MORTGAGE,
        "currency": "EUR",
        "principal": Decimal(1000),
        "signed_on": date(2025, 1, 1),
        "first_payment_on": date(2025, 2, 1),
        "n_payments": 12,
        "frequency": m.LoanFrequency.MONTHLY,
        "system": m.LoanSystem.FRENCH,
        "rate_type": m.LoanRateType.FIXED,
        "initial_rate_pct": Decimal(3),
    }
    return m.Loan(**{**values, **changes})


def _event(kind: m.LoanEventKind, **changes: Any) -> m.LoanEvent:
    return m.LoanEvent(loan_id=1, kind=kind, on_date=date(2025, 3, 1), **changes)


def _link(seq: int, movement_id: int, **changes: Any) -> m.LoanPaymentLink:
    values: dict[str, Any] = {
        "loan_id": 1,
        "kind": m.LoanDueKind.INSTALLMENT,
        "seq": seq,
        "due_on": date(2025, 2, 1),
        "movement_id": movement_id,
        "status": m.LoanLinkStatus.APPLIED,
        "principal": Decimal(1),
        "interest": Decimal(0),
        "fee": Decimal(0),
        "created_by": "system:",
    }
    return m.LoanPaymentLink(**{**values, **changes})


def test_every_remaining_check(engine: Engine) -> None:
    command.upgrade(alembic_config(engine), "head")
    with Session(engine) as session, session.begin():
        session.add(m.Institution(id=1, name="Invented"))
        session.flush()
        session.add(_account())
        session.add(_loan(id=1, name="Base loan"))
        session.add(
            m.ValueSeries(
                id=1,
                source=m.IndexSource.MANUAL,
                code="c",
                name="n",
                frequency=m.IndexFrequency.MONTHLY,
                confirmed_by="u",
            )
        )
        session.flush()
        for n in (1, 2):
            session.add(
                m.Movement(
                    id=n,
                    account_id=1,
                    type=MovementType.WITHDRAWAL,
                    trade_date=date(2025, 2, 1),
                    seq=n,
                    amount=Decimal(-1),
                    currency="EUR",
                    origin=m.MovementOrigin.MANUAL,
                )
            )
        session.flush()
        session.add(_link(1, 1))

    prepayment = m.LoanEventKind.PREPAYMENT
    bad: list[tuple[str, Callable[[], object]]] = [
        ("series_iff_index", lambda: _asset(model=m.ValuationModelKind.INDEX)),
        ("table_iff_age", lambda: _asset(model=m.ValuationModelKind.AGE_TABLE)),
        ("arm_caps_iff_arm", lambda: _loan(system=m.LoanSystem.US_ARM)),
        ("spread_iff_reviewed", lambda: _loan(spread_pct=Decimal(1))),
        ("amount_iff_prepayment", lambda: _event(prepayment, mode=m.PrepaymentMode.REDUCE_TERM)),
        ("mode_iff_prepayment", lambda: _event(prepayment, amount=Decimal(1))),
        ("periods_iff_term_change", lambda: _event(m.LoanEventKind.GRACE)),
        ("split_iff_applied", lambda: _link(2, 2, principal=None, interest=None, fee=None)),
        (
            "day_first",
            lambda: m.ValueIndex(
                series_id=1,
                on_date=date(2025, 1, 2),
                value=Decimal(1),
                origin=m.IndexOrigin.MANUAL,
                fetched_at=NOW,
            ),
        ),
        ("loan_payment_link.loan_id, loan_payment_link.kind", lambda: _link(1, 2)),
        ("loan_payment_link.movement_id", lambda: _link(2, 1)),
    ]
    for constraint, build in bad:
        with (
            pytest.raises(IntegrityError, match=constraint),
            Session(engine) as session,
            session.begin(),
        ):
            session.add(build())
