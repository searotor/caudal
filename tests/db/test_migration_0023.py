"""Migration 0023 (SPEC 16.2.1): columns, tables and every case of the new subcategories."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from sqlalchemy import Connection, Engine, inspect, text
from sqlalchemy.exc import IntegrityError

from app.db.engine import alembic_config, create_db_engine

TABLES = {"counterparty_group", "counterparty_group_key", "counterparty_dismissal"}
CHILDREN = (
    "expense.taxes.taxes",
    "expense.taxes.admin_fees",
    "expense.insurance.home",
    "expense.insurance.vehicle",
    "expense.insurance.health",
    "expense.insurance.life",
    "expense.insurance.other",
)
NOW = "2026-01-01T00:00:00.000Z"


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    built = create_db_engine(tmp_path / "m.db")
    command.upgrade(alembic_config(built), "0022")
    yield built
    built.dispose()


def up(engine: Engine) -> None:
    command.upgrade(alembic_config(engine), "0023")


def down(engine: Engine) -> None:
    command.downgrade(alembic_config(engine), "0022")


def key_id(c: Connection, key: str) -> int:
    return int(
        c.execute(text("SELECT id FROM category WHERE system_key = :k"), {"k": key}).scalar_one()
    )


def own(c: Connection, name: str, parent: str | None = None, *, archived: bool = False) -> int:
    parent_id = None if parent is None else key_id(c, parent)
    c.execute(
        text(
            "INSERT INTO category (parent_id, kind, name, sort_order, archived_at)"
            " VALUES (:p, 'expense', :n, 500, :a)"
        ),
        {"p": parent_id, "n": name, "a": NOW if archived else None},
    )
    return int(c.execute(text("SELECT max(id) FROM category")).scalar_one())


def categories(engine: Engine) -> list[tuple[Any, ...]]:
    with engine.connect() as c:
        return [
            tuple(r)
            for r in c.execute(
                text(
                    "SELECT id, parent_id, kind, system_key, name, sort_order, archived_at"
                    " FROM category ORDER BY id"
                )
            )
        ]


def row(engine: Engine, cid: int) -> Any:
    with engine.connect() as c:
        return c.execute(
            text("SELECT system_key, name, archived_at FROM category WHERE id = :i"), {"i": cid}
        ).one_or_none()


def by_key(engine: Engine, key: str) -> Any:
    with engine.connect() as c:
        return row(engine, key_id(c, key))


def use(c: Connection, *ids: int) -> None:
    """A movement, a rule and a planned item in each category."""
    c.execute(
        text("INSERT INTO institution (id, name, created_at, updated_at) VALUES (1, 'I', 't', 't')")
    )
    c.execute(
        text(
            "INSERT INTO account (id, institution_id, name, type, currency, cash_tracking,"
            " counts_as_liquidity, track_cashflow, created_at, updated_at)"
            " VALUES (1, 1, 'A', 'current', 'EUR', 1, 1, 1, 't', 't')"
        )
    )
    for cid in ids:
        c.execute(
            text(
                "INSERT INTO category_rule (priority, field, op, value, sign, category_id, active)"
                " VALUES (:c, 'description', 'contains', 'shop', 'any', :c, 1)"
            ),
            {"c": cid},
        )
        c.execute(
            text(
                "INSERT INTO movement (account_id, type, trade_date, amount, currency, origin,"
                " category_id, category_source) VALUES"
                " (1, 'withdrawal', '2024-01-01', '-1.0000', 'EUR', 'manual', :c, 'manual')"
            ),
            {"c": cid},
        )
        c.execute(
            text(
                "INSERT INTO planned_item (direction, name, amount, currency, first_due,"
                " recurrence, months, tracked_from, active, created_at, updated_at, category_id)"
                " VALUES ('expense', 'Invented', '5.0000', 'EUR', '2025-06-01', 'monthly', NULL,"
                " '2025-06-01', 1, 't', 't', :c)"
            ),
            {"c": cid},
        )


def usage(engine: Engine) -> dict[str, list[tuple[Any, ...]]]:
    with engine.connect() as c:
        return {
            t: [tuple(r) for r in c.execute(text(f"SELECT id, category_id FROM {t} ORDER BY id"))]  # noqa: S608
            for t in ("movement", "category_rule", "planned_item")
        }


def test_columns_and_tables_go_up_and_down(engine: Engine) -> None:
    with engine.begin() as c:
        use(c, key_id(c, "expense.taxes"), key_id(c, "expense.insurance"))
    tables = set(inspect(engine).get_table_names())
    columns = {x["name"] for x in inspect(engine).get_columns("movement")}
    indexes = {str(x["name"]) for x in inspect(engine).get_indexes("movement")}
    seeds, used = categories(engine), usage(engine)
    up(engine)
    assert set(inspect(engine).get_table_names()) - tables == TABLES
    assert {x["name"] for x in inspect(engine).get_columns("movement")} - columns == {
        "note",
        "extraordinary",
    }
    assert {str(x["name"]) for x in inspect(engine).get_indexes("movement")} == indexes
    after = categories(engine)
    assert after[: len(seeds)] == seeds  # none moves, none changes
    assert [r[3] for r in after[len(seeds) :]] == list(CHILDREN)
    orders = [r[5] for r in after]
    assert orders[len(seeds) :] == list(range(max(orders[: len(seeds)]) + 1, max(orders) + 1))
    assert usage(engine) == used
    down(engine)
    assert set(inspect(engine).get_table_names()) == tables
    assert {x["name"] for x in inspect(engine).get_columns("movement")} == columns
    assert categories(engine) == seeds
    assert usage(engine) == used
    up(engine)
    with engine.connect() as c:
        assert list(c.execute(text("PRAGMA foreign_key_check"))) == []


@pytest.mark.parametrize(
    ("column", "good", "bad"),
    [
        ("note", ("x", "x" * 500, None), ("", "x" * 501)),
        ("extraordinary", ("yes", "no", None), ("", "YES", "1")),
    ],
)
def test_checks_of_the_columns(
    engine: Engine, column: str, good: tuple[str | None, ...], bad: tuple[str, ...]
) -> None:
    with engine.begin() as c:
        use(c, key_id(c, "expense.food"))
    up(engine)
    update = text(f"UPDATE movement SET {column} = :v")  # noqa: S608
    with engine.begin() as c:
        for value in good:
            c.execute(update, {"v": value})
    for value in bad:
        with engine.connect() as c, pytest.raises(IntegrityError):
            c.execute(update, {"v": value})


def test_checks_of_the_tables(engine: Engine) -> None:
    up(engine)
    a, b = "a" * 64, "b" * 64
    group = "INSERT INTO counterparty_group (id, name, created_at) VALUES (:i, :n, '2026-01-01')"
    key = "INSERT INTO counterparty_group_key VALUES (:k, :g)"
    pair = "INSERT INTO counterparty_dismissal VALUES (:a, :b, '2026-01-01')"
    with engine.begin() as c:
        c.execute(text(group), {"i": 1, "n": "Shop"})
        c.execute(text(key), {"k": a, "g": 1})
        c.execute(text(pair), {"a": a, "b": b})
    bad: list[tuple[str, dict[str, Any]]] = [
        (group, {"i": 2, "n": ""}),
        (group, {"i": 2, "n": "x" * 121}),
        (key, {"k": a, "g": 1}),  # a text is in one group only
        (key, {"k": "A" * 64, "g": 1}),
        (key, {"k": b, "g": 9}),
        (pair, {"a": a, "b": b}),
        (pair, {"a": b, "b": a}),
        (pair, {"a": a, "b": a}),
        (pair, {"a": a, "b": "b" * 63}),
    ]
    for statement, values in bad:
        with engine.connect() as c, pytest.raises(IntegrityError):
            c.execute(text(statement), values)
    with engine.begin() as c:
        c.execute(text("DELETE FROM counterparty_group"))
        assert c.execute(text("SELECT count(*) FROM counterparty_group_key")).scalar_one() == 0


@pytest.mark.parametrize(
    ("parent", "name", "key"),
    [
        ("expense.taxes", "Impuestos", "expense.taxes.taxes"),
        ("expense.taxes", "TAXES", "expense.taxes.taxes"),
        ("expense.taxes", "tasas  administrativas", "expense.taxes.admin_fees"),
        ("expense.insurance", "vehiculo", "expense.insurance.vehicle"),
        ("expense.insurance", "VEHÍCULO", "expense.insurance.vehicle"),
        ("expense.insurance", "Other", "expense.insurance.other"),
    ],
)
@pytest.mark.parametrize("archived", [False, True])
def test_an_own_subcategory_with_that_name_is_adopted(
    engine: Engine, parent: str, name: str, key: str, archived: bool
) -> None:
    with engine.begin() as c:
        cid = own(c, name, parent, archived=archived)
        use(c, cid)
    before, used = categories(engine), usage(engine)
    up(engine)
    assert row(engine, cid) == (key, name, NOW if archived else None)
    assert len(categories(engine)) == len(before) + len(CHILDREN) - 1
    assert usage(engine) == used
    down(engine)
    assert categories(engine) == before
    assert usage(engine) == used


def test_the_active_one_is_preferred_then_the_oldest(engine: Engine) -> None:
    with engine.begin() as c:
        archived = own(c, "Vehículo", "expense.insurance", archived=True)
        active = own(c, "Vehicle", "expense.insurance")
        later = own(c, "vehiculo", "expense.insurance")
    up(engine)
    assert row(engine, active)[0] == "expense.insurance.vehicle"
    assert row(engine, archived)[0] is None
    assert row(engine, later)[0] is None


def test_the_same_name_elsewhere_is_not_adopted(engine: Engine) -> None:
    with engine.begin() as c:
        top = own(c, "Vehículo")
        other = own(c, "Vehículo", "expense.food")
    up(engine)
    assert row(engine, top)[0] is None
    assert row(engine, other)[0] is None
    assert by_key(engine, "expense.insurance.vehicle") == ("expense.insurance.vehicle", None, None)


def test_a_renamed_parent_keeps_its_name(engine: Engine) -> None:
    with engine.begin() as c:
        c.execute(text("UPDATE category SET name = 'Fisco' WHERE system_key = 'expense.taxes'"))
        own(c, "Impuestos y tasas")
    before = categories(engine)
    up(engine)
    assert by_key(engine, "expense.taxes")[1] == "Fisco"
    down(engine)
    assert categories(engine) == before


@pytest.mark.parametrize(
    ("taken", "expected"),
    [
        (("Impuestos y tasas",), "Impuestos"),
        (("impuestos y TASAS", "Impuestos"), "Impuestos (2)"),
        (("Impuestos y tasas", "impuestos", "Impuestos (2)"), "Impuestos (3)"),
        (("Taxes and fees",), "Taxes"),
    ],
)
def test_the_seed_keeps_its_old_name_if_another_has_the_new_one(
    engine: Engine, taken: tuple[str, ...], expected: str
) -> None:
    with engine.begin() as c:
        ids = [own(c, name) for name in taken]
    up(engine)
    assert by_key(engine, "expense.taxes") == ("expense.taxes", expected, None)
    assert [row(engine, i)[1] for i in ids] == list(taken)


def test_under_an_archived_parent_they_are_born_archived(engine: Engine) -> None:
    with engine.begin() as c:
        c.execute(
            text("UPDATE category SET archived_at = :n WHERE system_key = 'expense.insurance'"),
            {"n": NOW},
        )
    up(engine)
    for key in CHILDREN:
        assert by_key(engine, key)[2] == (NOW if key.startswith("expense.insurance") else None)


def test_the_id_of_a_deleted_category_is_not_used_again(engine: Engine) -> None:
    last = categories(engine)[-1][0]
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO audit_log (at, actor_kind, action, object_type, object_id, outcome)"
                " VALUES (:n, 'system', 'category.delete', 'category', :i, 'ok')"
            ),
            {"n": NOW, "i": last + 3},
        )
    up(engine)
    assert min(r[0] for r in categories(engine) if r[0] > last) == last + 4


def test_downgrade_keeps_what_is_used_or_renamed(engine: Engine) -> None:
    before = categories(engine)
    up(engine)
    with engine.begin() as c:
        used = key_id(c, "expense.insurance.home")
        renamed = key_id(c, "expense.insurance.life")
        use(c, used)
        c.execute(text("UPDATE category SET name = 'Vida y más' WHERE id = :i"), {"i": renamed})
    assigned = usage(engine)
    down(engine)
    assert row(engine, used) == (None, "Hogar", None)
    assert row(engine, renamed) == (None, "Vida y más", None)
    assert len(categories(engine)) == len(before) + 2
    assert usage(engine) == assigned
    up(engine)  # and going up again adopts the used one
    assert row(engine, used)[0] == "expense.insurance.home"
    with engine.connect() as c:
        assert list(c.execute(text("PRAGMA foreign_key_check"))) == []
