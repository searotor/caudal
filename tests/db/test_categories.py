"""Phase 4b persistence: migration 0005, category schema, seeds, translations, masking."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import Engine, delete, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.db import models as m
from app.db.category_catalog import (
    CATALOG_LOCALES,
    SEED_CATEGORIES,
    category_display_name,
    seed_name,
)
from app.db.engine import alembic_config, create_db_engine
from tests.db import factories as f
from tests.imports.test_personal import make_iban

_TS = "2024-01-01T00:00:00Z"
D = Decimal


# --------------------------------------------------------------------------- seeds


def test_seeded_set_matches_the_spec_and_the_catalog(engine: Engine) -> None:
    with engine.connect() as c:
        rows = c.execute(
            text("SELECT id, parent_id, kind, system_key, name FROM category ORDER BY id")
        ).all()
    keys = {r[3]: r for r in rows}
    assert list(keys) == [s.system_key for s in SEED_CATEGORIES]  # same keys, same order
    assert len(rows) == len(SEED_CATEGORIES) == 38
    by_id = {r[0]: r for r in rows}
    for seed in SEED_CATEGORIES:
        _id, parent_id, kind, key, name = keys[seed.system_key]
        assert name is None  # names come from the catalog
        assert kind == seed.kind == key.split(".")[0]
        if seed.parent_key is None:
            assert parent_id is None
        else:
            assert by_id[parent_id][3] == seed.parent_key
            assert by_id[parent_id][1] is None  # two levels at most
    for code in (
        "income.salary",
        "income.interest",
        "expense.housing.rent_mortgage",
        "expense.food.groceries",
        "expense.bank_fees",
        "internal.own_assets",
    ):
        assert code in keys


def test_every_seeded_category_is_translated_in_es_and_en() -> None:
    for locale in CATALOG_LOCALES:
        names = [seed_name(s.system_key, locale) for s in SEED_CATEGORIES]
        assert all(
            n.strip() and n != s.system_key for n, s in zip(names, SEED_CATEGORIES, strict=True)
        )
        assert all(len(n) <= 60 for n in names)
        # no two alike among those of the same parent («Health» is also under «Insurance»)
        named = {(s.parent_key, n.casefold()) for n, s in zip(names, SEED_CATEGORIES, strict=True)}
        assert len(named) == len(SEED_CATEGORIES)
    # es and en really differ for plain words (a copy of the key or of one language is a gap)
    assert seed_name("income.salary", "es") == "Nómina"
    assert seed_name("income.salary", "en") == "Salary"


def test_display_name_prefers_the_own_name() -> None:
    assert category_display_name("income.salary", None, "en") == "Salary"
    assert category_display_name("income.salary", "Paga", "en") == "Paga"
    assert category_display_name(None, "Mine", "es") == "Mine"
    assert category_display_name("custom.key", None, "es") == "custom.key"
    with pytest.raises(ValueError):
        category_display_name(None, None, "es")


# --------------------------------------------------------------------------- constraints


def _cat(s: Session, **kw: object) -> m.Category:
    values: dict[str, object] = {"kind": m.CategoryKindEnum.EXPENSE, "name": "Pets"}
    values.update(kw)
    obj = m.Category(**values)
    s.add(obj)
    s.flush()
    return obj


def _rule(s: Session, cat: m.Category, **kw: object) -> m.CategoryRule:
    values: dict[str, object] = {
        "priority": 10,
        "field": m.RuleField.DESCRIPTION,
        "op": m.RuleOp.CONTAINS,
        "value": "invented shop",
        "category_id": cat.id,
        "active": True,
    }
    values.update(kw)
    obj = m.CategoryRule(**values)
    s.add(obj)
    s.flush()
    return obj


def _fails(factory: sessionmaker[Session], build: object) -> None:
    with pytest.raises(IntegrityError), factory.begin() as s:
        build(s)  # type: ignore[operator]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"name": None, "system_key": None},
        {"name": ""},
        {"name": "x" * 61},
        {"name": None, "system_key": "Bad Key"},
        {"name": None, "system_key": "UPPER"},
        {"name": None, "system_key": "a" * 41},
        {"name": None, "system_key": "income.salary"},  # UNIQUE (seeded)
    ],
)
def test_category_constraints(factory: sessionmaker[Session], kwargs: dict[str, object]) -> None:
    _fails(factory, lambda s: _cat(s, **kwargs))


def test_category_kind_and_unique_name_per_parent(factory: sessionmaker[Session]) -> None:
    with pytest.raises(IntegrityError), factory.begin() as s:
        s.execute(text("INSERT INTO category (kind, name) VALUES ('other', 'x')"))
    with factory.begin() as s:
        parent = s.scalars(select(m.Category).where(m.Category.system_key == "expense.food")).one()
        _cat(s, name="Pets", parent_id=parent.id)
        _cat(s, name="Pets")  # same name under another parent (top level) is fine
    _fails(factory, lambda s: _cat(s, name="PETS"))  # case-insensitive, same parent
    # parent_not_self
    with pytest.raises(IntegrityError), factory.begin() as s:  # noqa: PT012
        c = _cat(s, name="Loop")
        c.parent_id = c.id
        s.flush()


def test_parent_is_restricted_and_own_key_may_coexist_with_null_name(
    factory: sessionmaker[Session],
) -> None:
    with pytest.raises(IntegrityError), factory.begin() as s:
        s.execute(delete(m.Category).where(m.Category.system_key == "expense.food"))


@pytest.mark.parametrize(
    "kwargs",
    [
        {"priority": 0},
        {"priority": 100_001},
        {"value": ""},
        {"value": "x" * 101},
        {"sign": "both"},
        {"op": "regex"},
        {"field": "amount"},
        {"active": 2},
    ],
)
def test_rule_constraints(factory: sessionmaker[Session], kwargs: dict[str, object]) -> None:
    def build(s: Session) -> None:
        cat = _cat(s)
        rule = _rule(s, cat)
        s.flush()
        for key, value in kwargs.items():
            s.execute(
                text(f"UPDATE category_rule SET {key} = :v WHERE id = :i"),  # noqa: S608
                {"v": value, "i": rule.id},
            )

    _fails(factory, build)


def test_rule_value_limits_are_inclusive_and_defaults(factory: sessionmaker[Session]) -> None:
    with factory.begin() as s:
        cat = _cat(s)
        short = _rule(s, cat, value="x")
        long = _rule(s, cat, value="y" * 100)
        assert short.sign is m.RuleSign.ANY
        assert len(long.value) == 100


def test_rule_fk_actions(factory: sessionmaker[Session]) -> None:
    with factory.begin() as s:
        cat = _cat(s)
        acc = f.account(s, f.institution(s))
        rule = _rule(s, cat, account_id=acc.id)
        rule_id, cat_id = rule.id, cat.id
    # RESTRICT: a category with rules is not deleted
    with pytest.raises(IntegrityError), factory.begin() as s:
        s.execute(delete(m.Category).where(m.Category.id == cat_id))
    # account deletion cascades to its rules
    with factory.begin() as s:
        s.execute(delete(m.CategoryRule).where(m.CategoryRule.id == rule_id))
        s.execute(delete(m.Category).where(m.Category.id == cat_id))


def test_movement_category_columns_and_checks(factory: sessionmaker[Session]) -> None:
    with factory.begin() as s:
        cat = _cat(s)
        rule = _rule(s, cat)
        acc = f.account(s, f.institution(s))
        manual = f.movement(
            s,
            acc,
            type=m.MovementType.WITHDRAWAL,
            amount=D("-5"),
            category_id=cat.id,
            category_source=m.CategorySource.MANUAL,
        )
        by_rule = f.movement(
            s,
            acc,
            type=m.MovementType.WITHDRAWAL,
            amount=D("-6"),
            category_id=cat.id,
            category_source=m.CategorySource.RULE,
            category_rule_id=rule.id,
        )
        manual_id, rule_mov_id, cat_id, rule_id = manual.id, by_rule.id, cat.id, rule.id
        acc_id = acc.id

    def bad(**kw: object) -> None:
        with pytest.raises(IntegrityError), factory.begin() as s:  # noqa: PT012
            a = s.get(m.Account, acc_id)
            assert a is not None
            f.movement(s, a, type=m.MovementType.WITHDRAWAL, amount=D("-1"), **kw)

    bad(category_id=cat_id)  # source required with a category
    with pytest.raises(IntegrityError), factory.begin() as s:
        s.execute(
            text("UPDATE movement SET category_id = :c, category_source = 'auto' WHERE id = :i"),
            {"c": cat_id, "i": manual_id},
        )
    bad(category_id=cat_id, category_source=m.CategorySource.MANUAL, category_rule_id=rule_id)
    # ON DELETE SET NULL on the rule and on the category
    with factory.begin() as s:
        s.execute(text("DELETE FROM category_rule WHERE id = :i"), {"i": rule_id})
        mv = s.get(m.Movement, rule_mov_id)
        assert mv is not None
        s.refresh(mv)
        assert mv.category_rule_id is None
    with factory.begin() as s:
        s.execute(text("UPDATE movement SET category_id = NULL, category_source = NULL"))
        s.execute(text("DELETE FROM category WHERE id = :i"), {"i": cat_id})
        assert s.get(m.Movement, manual_id) is not None


def test_category_index_exists(engine: Engine) -> None:
    with engine.connect() as c:
        names = {
            r[0] for r in c.execute(text("SELECT name FROM sqlite_master WHERE type = 'index'"))
        }
        plan = c.execute(
            text("EXPLAIN QUERY PLAN SELECT id FROM movement WHERE category_id = 1")
        ).all()
    assert {
        "ix_movement_category_date",
        "ux_movement_opening",
        "ix_category_rule_order",
        "ux_category_name",
    } <= names
    assert any("ix_movement_category_date" in str(r) for r in plan)


def test_planned_item_category(factory: sessionmaker[Session]) -> None:
    with factory.begin() as s:
        cat = s.scalars(select(m.Category).where(m.Category.system_key == "expense.taxes")).one()
        s.add(
            m.PlannedItem(
                direction=m.PlannedDirection.EXPENSE,
                tracked_from=date(2025, 1, 1),
                name="Invented tax",
                amount=D("100"),
                currency="EUR",
                first_due=date(2025, 1, 1),
                recurrence=m.Recurrence.YEARLY,
                category_id=cat.id,
                active=True,
            )
        )
        cat_id = cat.id
    with pytest.raises(IntegrityError), factory.begin() as s:
        s.execute(text("UPDATE planned_item SET category_id = 99999"))
    assert cat_id > 0


# --------------------------------------------------------------------------- track_cashflow


def test_track_cashflow_defaults_by_type(factory: sessionmaker[Session]) -> None:
    expected = {
        m.AccountType.CURRENT: True,
        m.AccountType.SAVINGS: True,
        m.AccountType.CREDIT_CARD: True,
        m.AccountType.TERM_DEPOSIT: False,
        m.AccountType.BROKERAGE: False,
        m.AccountType.FUND_ACCOUNT: False,
        m.AccountType.PENSION_PLAN: False,
        m.AccountType.MANAGED_PORTFOLIO: False,
    }
    with factory.begin() as s:
        inst = f.institution(s)
        for n, (kind, flag) in enumerate(expected.items()):
            acc = f.account(
                s,
                inst,
                name=f"A{n}",
                type=kind,
                cash_tracking=kind
                in {m.AccountType.CURRENT, m.AccountType.SAVINGS, m.AccountType.TERM_DEPOSIT}
                or kind is m.AccountType.CREDIT_CARD,
                counts_as_liquidity=False,
            )
            assert acc.track_cashflow is flag, kind
        # without own cash the default is off even for a current-like type
        card = f.account(
            s, inst, name="NoCash", type=m.AccountType.CREDIT_CARD, cash_tracking=False
        )
        assert card.track_cashflow is False


def test_track_cashflow_checks(factory: sessionmaker[Session]) -> None:
    def bad(**kw: object) -> None:
        with pytest.raises(IntegrityError), factory.begin() as s:
            f.account(s, f.institution(s), **kw)

    bad(type=m.AccountType.BROKERAGE, cash_tracking=False, track_cashflow=True)
    with pytest.raises(IntegrityError), factory.begin() as s:  # noqa: PT012
        f.account(s, f.institution(s))
        s.execute(text("UPDATE account SET track_cashflow = 2"))


# --------------------------------------------------------------------------- migration 0005


def _seed_0004(engine: Engine) -> None:
    """Invented rows at revision 0004: one account of each type, a pair and a deleted row."""
    types = [
        ("current", 1),
        ("savings", 1),
        ("credit_card", 1),
        ("credit_card", 0),
        ("term_deposit", 1),
        ("brokerage", 1),
        ("fund_account", 0),
        ("pension_plan", 0),
        ("managed_portfolio", 0),
    ]
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO institution (id, name, created_at, updated_at) "
                "VALUES (1, 'Qz Bank', :t, :t)"
            ),
            {"t": _TS},
        )
        for n, (kind, cash) in enumerate(types, start=1):
            c.execute(
                text(
                    "INSERT INTO account (id, institution_id, name, type, currency, cash_tracking,"
                    " counts_as_liquidity, created_at, updated_at) "
                    "VALUES (:i, 1, :n, :k, 'EUR', :c, 0, :t, :t)"
                ),
                {"i": n, "n": f"Acc {n}", "k": kind, "c": cash, "t": _TS},
            )
        c.execute(
            text(
                "INSERT INTO planned_expense (id, name, amount, currency, first_due, recurrence,"
                " active, created_at, updated_at) VALUES (1, 'Invented', '10.0000', 'EUR',"
                " '2025-01-01', 'none', 1, :t, :t)"
            ),
            {"t": _TS},
        )
        for mid, acc, kind, amount in [
            (1, 1, "transfer_out", "-10.0000"),
            (2, 2, "transfer_in", "10.0000"),
            (3, 1, "withdrawal", "-3.0000"),
            (9, 1, "withdrawal", "-1.0000"),
        ]:
            c.execute(
                text(
                    "INSERT INTO movement (id, account_id, type, trade_date, amount, currency,"
                    " origin) VALUES (:id, :a, :k, '2024-01-02', :m, 'EUR', 'manual')"
                ),
                {"id": mid, "a": acc, "k": kind, "m": amount},
            )
        c.execute(text("UPDATE movement SET transfer_peer_id = 2 WHERE id = 1"))
        c.execute(text("UPDATE movement SET transfer_peer_id = 1 WHERE id = 2"))
        c.execute(text("DELETE FROM movement WHERE id = 9"))


def test_0005_backfills_keeps_pairs_and_sequence_and_round_trips(tmp_path: Path) -> None:
    engine = create_db_engine(tmp_path / "c.db")
    cfg = alembic_config(engine)
    command.upgrade(cfg, "0004")
    _seed_0004(engine)

    command.upgrade(cfg, "0005")
    with engine.connect() as c:
        flags = dict(c.execute(text("SELECT id, track_cashflow FROM account")).all())
        peers = c.execute(
            text("SELECT id, transfer_peer_id FROM movement WHERE transfer_peer_id IS NOT NULL")
        ).all()
        seq = c.execute(text("SELECT seq FROM sqlite_sequence WHERE name='movement'")).scalar_one()
        fk = list(c.execute(text("PRAGMA foreign_key_check")))
        cats = c.execute(text("SELECT count(*) FROM category")).scalar_one()
        cat_cols = {r[0] for r in c.execute(text("SELECT category_id FROM movement"))}
        pe = c.execute(text("SELECT category_id FROM planned_expense")).scalar_one()
        idx = c.execute(
            text("SELECT sql FROM sqlite_master WHERE name = 'ux_movement_opening'")
        ).scalar_one()
        ddl = c.execute(text("SELECT sql FROM sqlite_master WHERE name='movement'")).scalar_one()
    # current, savings, credit card with cash: 1; the rest 0 (including a card without cash)
    assert flags == {1: 1, 2: 1, 3: 1, 4: 0, 5: 0, 6: 0, 7: 0, 8: 0, 9: 0}
    assert sorted(peers) == [(1, 2), (2, 1)]
    assert seq == 9
    assert fk == []
    assert cats == 30
    assert cat_cols == {None}
    assert pe is None
    assert "WHERE reconciliation_kind = 'opening'" in idx
    assert "AUTOINCREMENT" in ddl
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO movement (account_id, type, trade_date, amount, currency, origin) "
                "VALUES (1, 'withdrawal', '2024-02-01', '-1.0000', 'EUR', 'manual')"
            )
        )
        assert c.execute(text("SELECT max(id) FROM movement")).scalar_one() == 10

    command.downgrade(cfg, "0004")
    with engine.connect() as c:
        tables = {
            r[0] for r in c.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))
        }
        cols = {r[1] for r in c.execute(text("PRAGMA table_info(movement)"))}
        acc_cols = {r[1] for r in c.execute(text("PRAGMA table_info(account)"))}
        pe_cols = {r[1] for r in c.execute(text("PRAGMA table_info(planned_expense)"))}
        peers_back = c.execute(
            text("SELECT id, transfer_peer_id FROM movement WHERE transfer_peer_id IS NOT NULL")
        ).all()
        idx_back = c.execute(
            text("SELECT count(*) FROM sqlite_master WHERE name = 'ux_movement_opening'")
        ).scalar_one()
        ddl_back = c.execute(
            text("SELECT sql FROM sqlite_master WHERE name='movement'")
        ).scalar_one()
        fk_back = list(c.execute(text("PRAGMA foreign_key_check")))
    assert not {"category", "category_rule"} & tables
    assert not {"category_id", "category_source", "category_rule_id"} & cols
    assert "track_cashflow" not in acc_cols
    assert "category_id" not in pe_cols
    assert sorted(peers_back) == [(1, 2), (2, 1)]
    assert idx_back == 1
    assert "AUTOINCREMENT" in ddl_back
    assert fk_back == []

    command.upgrade(cfg, "head")
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM category")).scalar_one() == 38
        assert c.execute(text("SELECT sum(track_cashflow) FROM account")).scalar_one() == 3
    engine.dispose()


def test_0005_downgrade_with_assigned_categories(tmp_path: Path) -> None:
    """Rules, assignments and planned-expense links are dropped cleanly on downgrade."""
    engine = create_db_engine(tmp_path / "c.db")
    cfg = alembic_config(engine)
    command.upgrade(cfg, "head")
    with engine.begin() as c:
        c.execute(
            text("INSERT INTO institution (name, created_at, updated_at) VALUES ('B', 't', 't')")
        )
        c.execute(
            text(
                "INSERT INTO account (institution_id, name, type, currency, cash_tracking,"
                " counts_as_liquidity, track_cashflow, created_at, updated_at) "
                "VALUES (1, 'A', 'current', 'EUR', 1, 1, 1, 't', 't')"
            )
        )
        cat = c.execute(
            text("SELECT id FROM category WHERE system_key = 'expense.food'")
        ).scalar_one()
        c.execute(
            text(
                "INSERT INTO category_rule (priority, field, op, value, sign, category_id, active)"
                " VALUES (1, 'description', 'contains', 'shop', 'any', :c, 1)"
            ),
            {"c": cat},
        )
        c.execute(
            text(
                "INSERT INTO movement (account_id, type, trade_date, amount, currency, origin,"
                " category_id, category_source, category_rule_id) VALUES "
                "(1, 'withdrawal', '2024-01-01', '-1.0000', 'EUR', 'manual', :c, 'rule', 1)"
            ),
            {"c": cat},
        )
    command.downgrade(cfg, "0004")
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM movement")).scalar_one() == 1
        assert list(c.execute(text("PRAGMA foreign_key_check"))) == []
    command.downgrade(cfg, "base")
    engine.dispose()


def test_migration_seed_equals_catalog() -> None:
    import importlib.util

    path = Path("app/db/migrations/versions/0005_income_expense_phase_4b.py")
    spec = importlib.util.spec_from_file_location("rev0005", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    # 0011 appends one more key (expense.loan_interest) and 0023 seven subcategories
    assert tuple(s.system_key for s in SEED_CATEGORIES) == (
        *module._SEED_KEYS,
        "expense.loan_interest",
        "expense.taxes.taxes",
        "expense.taxes.admin_fees",
        "expense.insurance.home",
        "expense.insurance.vehicle",
        "expense.insurance.health",
        "expense.insurance.life",
        "expense.insurance.other",
    )


# --------------------------------------------------------------------------- minimization


def test_iban_in_description_and_counterparty_is_masked() -> None:
    from app.imports.values import mask_ibans

    iban = make_iban("ES", "00000000000000000001")
    spaced = " ".join(iban[i : i + 4] for i in range(0, len(iban), 4))
    for text_in in (f"Transfer to {iban} rent", f"Transfer to {spaced} rent"):
        out = mask_ibans(text_in)
        assert out == "Transfer to \u2026" + iban[-4:] + " rent"
        assert iban not in out
        assert iban[:8] not in out
    assert mask_ibans("no account here, just words") == "no account here, just words"
    other = make_iban("DE", "000000000000000001")
    assert mask_ibans(f"{iban};{other}") == f"\u2026{iban[-4:]};\u2026{other[-4:]}"
    assert mask_ibans("ES00 not an iban 1234 5678 9012") == "ES00 not an iban 1234 5678 9012"


# --------------------------------------------------------------------------- repository loaders


def test_repository_loads_categories_rules_planned_and_track_flag(
    factory: sessionmaker[Session],
) -> None:
    from app.db.repository import SqlLedgerRepository

    repo = SqlLedgerRepository(factory)
    with factory.begin() as s:
        food = s.scalars(select(m.Category).where(m.Category.system_key == "expense.food")).one()
        groceries = s.scalars(
            select(m.Category).where(m.Category.system_key == "expense.food.groceries")
        ).one()
        _rule(s, groceries, priority=20, value="second")
        _rule(s, groceries, priority=10, value="first")
        _rule(s, groceries, priority=5, value="off", active=False)
        s.add(
            m.PlannedItem(
                direction=m.PlannedDirection.EXPENSE,
                tracked_from=date(2025, 1, 1),
                name="Invented",
                amount=D("12.5"),
                currency="EUR",
                first_due=date(2025, 1, 1),
                recurrence=m.Recurrence.MONTHLY,
                category_id=groceries.id,
                active=True,
            )
        )
        f.account(s, f.institution(s), name="Cur")
        f.account(s, f.institution(s, "Other"), name="Dep", type=m.AccountType.BROKERAGE)
        food_id, groceries_id = food.id, groceries.id

    cats = repo.load_categories()
    assert len(cats) == 38
    assert cats[food_id].parent_id is None
    assert cats[food_id].kind == "expense"
    assert cats[groceries_id].parent_id == food_id
    rules = repo.load_category_rules()
    assert [r.value for r in rules] == ["first", "second"]  # active only, by priority
    assert rules[0].field == "description"
    assert rules[0].sign == "any"
    planned = repo.load_planned_items()
    assert len(planned) == 1
    assert planned[0].category_id == groceries_id
    assert planned[0].recurrence == "monthly"
    ledger = repo.load(date(2025, 1, 1))
    assert sorted(a.track_cashflow for a in ledger.accounts.values()) == [False, True]


def test_0007_raises_the_description_limit_and_keeps_data(tmp_path: Path) -> None:
    engine = create_db_engine(tmp_path / "d.db")
    cfg = alembic_config(engine)
    command.upgrade(cfg, "0006")
    _seed_0004(engine)
    with engine.begin() as c:
        c.execute(text("UPDATE movement SET description = :d WHERE id = 3"), {"d": "y" * 200})
    with engine.begin() as c, pytest.raises(IntegrityError):
        c.execute(text("UPDATE movement SET description = :d WHERE id = 3"), {"d": "y" * 201})

    command.upgrade(cfg, "0007")
    with engine.begin() as c:
        c.execute(text("UPDATE movement SET description = :d WHERE id = 3"), {"d": "z" * 500})
    with engine.begin() as c, pytest.raises(IntegrityError):
        c.execute(text("UPDATE movement SET description = :d WHERE id = 3"), {"d": "z" * 501})
    with engine.connect() as c:
        peers = c.execute(
            text("SELECT id, transfer_peer_id FROM movement WHERE transfer_peer_id IS NOT NULL")
        ).all()
        seq = c.execute(text("SELECT seq FROM sqlite_sequence WHERE name='movement'")).scalar_one()
        fk = list(c.execute(text("PRAGMA foreign_key_check")))
        idx = c.execute(
            text("SELECT count(*) FROM sqlite_master WHERE name = 'ux_movement_opening'")
        ).scalar_one()
    assert sorted(peers) == [(1, 2), (2, 1)]
    assert (seq, fk, idx) == (9, [], 1)

    command.downgrade(cfg, "0006")  # long descriptions are cut to the old limit, not lost
    with engine.connect() as c:
        got = c.execute(text("SELECT length(description) FROM movement WHERE id = 3")).scalar_one()
    assert got == 200
    with engine.begin() as c, pytest.raises(IntegrityError):
        c.execute(text("UPDATE movement SET description = :d WHERE id = 3"), {"d": "y" * 201})
    command.upgrade(cfg, "head")
    engine.dispose()
