"""Migration 0024 (SPEC 16.3.1): what it keeps, what it moves and when it refuses. Invented data."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import IntegrityError

from app.db.engine import alembic_config, create_db_engine

NOW = "2026-01-01T00:00:00.000Z"
NEW = {
    "advance",
    "advance_item",
    "budget_line",
    "budget_special",
    "budget_month",
    "budget_month_line",
    "recurring_answer",
    "observation_dismissal",
    "account_up_to_date",
    "loan_cost",
    "loan_cost_movement",
}
LOANS = ("loan", "loan_holder", "loan_rate_period", "loan_event", "loan_payment_link", "movement")


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    built = create_db_engine(tmp_path / "m.db")
    command.upgrade(alembic_config(built), "0023")
    world(built)
    yield built
    built.dispose()


def up(engine: Engine) -> None:
    command.upgrade(alembic_config(engine), "0024")


def down(engine: Engine) -> None:
    command.downgrade(alembic_config(engine), "0023")


def run(engine: Engine, *statements: str) -> None:
    with engine.begin() as c:
        for statement in statements:
            c.execute(text(statement), {"now": NOW} if ":now" in statement else {})


def rows(engine: Engine, table: str) -> list[dict[str, Any]]:
    with engine.connect() as c:
        found = c.execute(text(f"SELECT * FROM {table} ORDER BY 1, 2"))  # noqa: S608 - fixed names
        return [dict(r._mapping) for r in found]


def link(
    ident: int | None,
    loan: int,
    kind: str,
    seq: int,
    due: str,
    movement: int,
    split: tuple[str, str, str] | None = None,
) -> str:
    """The INSERT of an applied link, or of a dismissed one without `split`."""
    parts = "NULL, NULL, NULL" if split is None else ", ".join(f"'{x}'" for x in split)
    status = "dismissed" if split is None else "applied"
    return (
        "INSERT INTO loan_payment_link (id, loan_id, kind, seq, due_on, movement_id, status,"  # noqa: S608
        " principal, interest, fee, created_at, created_by) VALUES"
        f" ({'NULL' if ident is None else ident}, {loan}, '{kind}', {seq}, '{due}', {movement},"
        f" '{status}', {parts}, :now, 't')"
    )


def world(engine: Engine) -> None:
    """Loan 1: monthly from the 31st, a fee of 850, prepayments on installments 1 and 3 and
    links. Loan 2: signed on the day of its only prepayment, last day of the month, no fee."""
    loan = (
        "INSERT INTO loan (id, name, purpose, currency, principal, signed_on, first_payment_on,"
        " month_end, n_payments, frequency, system, rate_type, initial_rate_pct, opening_fee,"
        " created_at, updated_at) VALUES "
    )
    run(
        engine,
        "INSERT INTO institution (id, name, created_at, updated_at) VALUES (1, 'I', :now, :now)",
        "INSERT INTO holder (id, display_name, sensor_slug, created_at, updated_at)"
        " VALUES (1, 'H', 'h', :now, :now)",
        "INSERT INTO account (id, institution_id, name, type, currency, cash_tracking,"
        " counts_as_liquidity, created_at, updated_at)"
        " VALUES (1, 1, 'A', 'current', 'EUR', 1, 1, :now, :now)",
        *(
            "INSERT INTO movement (account_id, type, trade_date, amount, currency, origin)"
            " VALUES (1, 'withdrawal', '2025-03-31', '-100.0000', 'EUR', 'manual')"
            for _ in range(8)
        ),
        f"{loan}(1, 'Uno', 'other', 'EUR', '10000.0000', '2025-01-10', '2025-01-31', 0, 24,"
        f" 'monthly', 'french', 'fixed', '3.0000', '850.0000', :now, :now)",
        f"{loan}(2, 'Dos', 'other', 'EUR', '10000.0000', '2025-02-10', '2025-05-31', 1, 24,"
        f" 'quarterly', 'french', 'fixed', '3.0000', '0.0000', :now, :now)",
        "INSERT INTO loan_holder (loan_id, holder_id, share_pct) VALUES (1, 1, '100')",
        "INSERT INTO loan_rate_period (loan_id, effective_from, kind, value_pct)"
        " VALUES (1, '2025-06-30', 'rate', '2.0000')",
        "INSERT INTO loan_event (id, loan_id, kind, on_date, amount, fee, mode, periods) VALUES"
        " (5, 1, 'prepayment', '2025-03-31', '90.0000', '10.0000', 'reduce_term', NULL),"
        " (6, 1, 'prepayment', '2025-01-31', '100.0000', NULL, 'reduce_payment', NULL),"
        " (7, 1, 'grace', '2025-05-31', NULL, NULL, NULL, 2),"
        " (8, 1, 'disbursement', '2025-02-10', '500.0000', NULL, NULL, NULL),"
        " (9, 2, 'prepayment', '2025-02-10', '100.0000', NULL, 'reduce_term', NULL),"
        " (10, 2, 'prepayment', '2025-11-30', '100.0000', NULL, 'reduce_term', NULL)",
        link(1, 1, "installment", 1, "2025-01-31", 1, ("90", "10", "0")),
        link(2, 1, "prepayment", 3, "2025-03-31", 2, ("90", "0", "10")),
        link(3, 1, "prepayment", 1, "2025-01-31", 3, ("100", "0", "0")),
        link(4, 1, "prepayment", 3, "2025-03-31", 4),
        # the event of this one is gone, and nothing can be proposed any more
        link(5, 1, "prepayment", 2, "2025-02-28", 5),
        link(6, 1, "installment", 2, "2025-02-28", 5),
        link(7, 2, "prepayment", 0, "2025-02-10", 6, ("100", "0", "0")),
        link(8, 2, "prepayment", 3, "2025-11-30", 7, ("100", "0", "0")),
        link(20, 1, "installment", 3, "2025-03-31", 8),
        "DELETE FROM loan_payment_link WHERE id = 20",
    )


def test_only_the_links_of_the_prepayments_change(engine: Engine) -> None:
    before = {table: rows(engine, table) for table in LOANS}
    up(engine)
    after = {table: rows(engine, table) for table in LOANS}
    assert {r.pop("budget_month") for r in after["movement"]} == {None}
    for table in ("loan_holder", "loan_rate_period", "movement"):
        assert after[table] == before[table]
    charges = {r["id"]: r.pop("interest_charge") for r in after["loan_event"]}
    assert after["loan_event"] == before["loan_event"]
    assert charges == {
        n: "next_installment" if n not in (7, 8) else None for n in (5, 6, 7, 8, 9, 10)
    }
    seq = {2: 5, 3: 6, 4: 5, 7: 9, 8: 10}  # the id of their event
    assert after["loan_payment_link"] == [
        {**r, "seq": seq.get(r["id"], r["seq"])}
        for r in before["loan_payment_link"]
        if r["id"] != 5
    ]
    with engine.connect() as c:
        assert c.execute(text("PRAGMA foreign_key_check")).all() == []


def test_ids_already_used_are_not_given_again(engine: Engine) -> None:
    up(engine)
    run(
        engine,
        link(None, 1, "installment", 3, "2025-03-31", 8),
        "DELETE FROM loan_event WHERE id = 10",
        "INSERT INTO loan_event (loan_id, kind, on_date, periods)"
        " VALUES (2, 'grace', '2025-05-31', 1)",
    )
    assert rows(engine, "loan_payment_link")[-1]["id"] == 21
    assert rows(engine, "loan_event")[-1]["id"] == 11


def test_the_opening_fee_goes_to_the_costs(engine: Engine) -> None:
    up(engine)
    [cost] = rows(engine, "loan_cost")  # a fee of zero is no cost
    assert cost == {
        "id": 1, "loan_id": 1, "kind": "opening_fee", "detail": None, "on_date": "2025-01-10",
        "amount": "850.0000", "paid": "charged", "disbursement_id": None,
    }  # fmt: skip
    assert {r["opening_fee"] for r in rows(engine, "loan")} == {None}


def test_going_back_leaves_everything_as_it_was(engine: Engine) -> None:
    before = {table: rows(engine, table) for table in LOANS}
    up(engine)
    run(
        engine,
        link(None, 1, "disbursement", 0, "2025-01-10", 8, ("1", "0", "0")),
    )
    down(engine)
    with engine.connect() as c:
        assert not NEW & set(inspect(c).get_table_names())
        assert c.execute(text("PRAGMA foreign_key_check")).all() == []
    after = {table: rows(engine, table) for table in LOANS}
    before["loan"][1]["opening_fee"] = None  # it was zero
    before["loan_payment_link"] = [r for r in before["loan_payment_link"] if r["id"] != 5]
    assert after == before
    up(engine)


def test_several_charges_only_for_what_is_not_an_installment(engine: Engine) -> None:
    up(engine)
    with pytest.raises(IntegrityError):
        run(engine, link(None, 1, "installment", 1, "2025-01-31", 8, ("1", "0", "0")))
    run(engine, link(None, 1, "prepayment", 6, "2025-01-31", 8, ("1", "0", "0")))
    kept = rows(engine, "loan_payment_link")
    with pytest.raises(RuntimeError, match="several charges"):
        down(engine)
    assert rows(engine, "loan_payment_link") == kept
    assert set(inspect(engine).get_table_names()) >= NEW


@pytest.mark.parametrize(
    ("statement", "why"),
    [
        ("UPDATE loan_event SET on_date = '2025-04-15' WHERE id = 5", "date of an installment"),
        ("UPDATE loan_event SET on_date = '2025-11-29' WHERE id = 10", "date of an installment"),
        (
            "INSERT INTO loan_cost (loan_id, kind, on_date, amount) VALUES (1, 'notary',"
            " '2025-01-10', '600.0000')",
            "costs",
        ),
    ],
)
def test_it_refuses_to_go_back_when_something_would_be_lost(
    engine: Engine, statement: str, why: str
) -> None:
    up(engine)
    run(engine, statement)
    kept = {table: rows(engine, table) for table in (*LOANS, "loan_cost")}
    with pytest.raises(RuntimeError, match=why):
        down(engine)
    assert {table: rows(engine, table) for table in (*LOANS, "loan_cost")} == kept


def test_an_applied_link_without_its_prepayment_stops_it(engine: Engine) -> None:
    run(engine, "DELETE FROM loan_event WHERE id = 5")
    kept = rows(engine, "loan_payment_link")
    with pytest.raises(RuntimeError, match="not in its loan"):
        up(engine)
    assert rows(engine, "loan_payment_link") == kept
    assert not NEW & set(inspect(engine).get_table_names())


def test_deleting_a_loan_deletes_its_costs_but_not_a_disbursement_with_one(engine: Engine) -> None:
    up(engine)
    run(
        engine,
        "INSERT INTO loan_cost (loan_id, kind, on_date, amount, paid, disbursement_id)"
        " VALUES (1, 'broker', '2025-02-10', '20.0000', 'withheld', 8)",
        "INSERT INTO loan_cost_movement (movement_id, cost_id) VALUES (8, 1)",
    )
    with pytest.raises(IntegrityError):
        run(engine, "DELETE FROM loan_event WHERE id = 8")
    run(engine, "DELETE FROM loan WHERE id = 1")
    assert rows(engine, "loan_cost") == rows(engine, "loan_cost_movement") == []


BAD = [
    "UPDATE movement SET budget_month = '2025-03-02' WHERE id = 1",
    "UPDATE loan_event SET interest_charge = NULL WHERE id = 5",
    "UPDATE loan_event SET interest_charge = 'separate' WHERE id = 7",
    "UPDATE loan_event SET interest_charge = 'other' WHERE id = 5",
    "INSERT INTO loan_cost (loan_id, kind, on_date, amount) VALUES (1, 'other', '2025-01-10', '1')",
    "INSERT INTO loan_cost (loan_id, kind, on_date, amount, disbursement_id)"
    " VALUES (1, 'taxes', '2025-01-10', '1', 8)",
    "INSERT INTO advance (name, currency, state, created_at) VALUES ('A', 'EUR', 'closed', 'x')",
    "INSERT INTO advance_item (movement_id, advance_id, own_amount, closing_amount)"
    " VALUES (1, 1, '-1', '0')",
    "INSERT INTO budget_line (category_id, direction, kind, amount, origin, valid_from, created_at)"
    " VALUES (1, 'expense', 'contingency', '1', 'edited', '2025-01-01', 'x')",
    "INSERT INTO budget_line (direction, kind, amount, origin, valid_from, created_at)"
    " VALUES ('expense', 'limit', '1', 'edited', '2025-01-01', 'x')",
    "INSERT INTO budget_line (direction, kind, amount, origin, valid_from, created_at)"
    " VALUES ('expense', 'usual', '2', 'edited', '2025-02-01', 'x')",  # repeated
    "INSERT INTO budget_special (direction, month_of_year, amount, state, valid_from, created_at)"
    " VALUES ('expense', 3, '1', 'possible', '2025-01-01', 'x')",
    "INSERT INTO budget_special (category_id, direction, month_of_year, amount, state, valid_from,"
    " created_at) VALUES (1, 'expense', 13, '1', 'possible', '2025-01-01', 'x')",
    "INSERT INTO recurring_answer (direction, group_kind, group_key, currency, answer, amount,"
    " answered_on) VALUES ('expense', 'text', 'Tienda', 'EUR', 'keep', '1', '2025-01-01')",
    "INSERT INTO observation_dismissal (kind, subject, amount, created_at)"
    " VALUES ('growth', 'Tienda', '1', 'x')",
]


def test_the_checks_of_the_new_tables(engine: Engine) -> None:
    up(engine)
    run(
        engine,
        "INSERT INTO advance (id, name, currency, state, created_at)"
        " VALUES (1, 'A', 'EUR', 'open', 'x')",
        "INSERT INTO budget_line (direction, kind, amount, origin, valid_from, created_at)"
        " VALUES ('expense', 'usual', '1', 'edited', '2025-02-01', 'x')",
    )
    for statement in BAD:
        with pytest.raises(IntegrityError):
            run(engine, statement)
