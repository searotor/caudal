"""Categories, rules and manual assignment: service level (SPEC 5.10; phase 4b criteria 5, 5b, 8)."""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy import select

from app.cashflow.categories import (
    UNSET,
    BulkOptions,
    Categories,
    CategoryError,
    RuleInput,
)
from app.core.categorize import MAX_RULES
from app.core.textnorm import normalize_text
from app.core.types import Actor, MovementType, Role
from app.db import models as m
from tests.imports.cashflow_support import add_movements, audit_texts, category_ids, movement
from tests.imports.service_support import ADMIN, VIEWER, Env, seed
from tests.imports.test_personal import make_iban

GUEST = Actor(kind="user", id="3", role=Role.GUEST)
MT = MovementType
SENTINEL = "zqxsentinelqzx"


@pytest.fixture
def ids(env: Env) -> dict[str, int]:
    return seed(env)


@pytest.fixture
def cats(env: Env) -> dict[str, int]:
    return category_ids(env.factory)


@pytest.fixture
def svc(env: Env) -> Categories:
    return Categories(env.factory)


def code_of(call: Any, *args: Any, **kw: Any) -> str:
    with pytest.raises(CategoryError) as caught:
        call(*args, **kw)
    return caught.value.code


# ---------------------------------------------------------------- the tree


def test_the_tree_has_the_seeded_set_in_both_languages(svc: Categories) -> None:
    es = svc.tree(VIEWER, "es")
    en = svc.tree(VIEWER, "en")
    assert len(es) == len(en) == 31
    assert {c.name for c in es} != {c.name for c in en}
    by_id = {c.id: c for c in es}
    for c in es:  # depth-first: a child comes after its parent
        assert c.seeded
        if c.parent_id is not None:
            assert c.parent_id in by_id
            assert c.kind == by_id[c.parent_id].kind
    assert code_of(svc.tree, VIEWER, "fr") == "E_LOCALE"


def test_create_update_and_archive_an_own_category(svc: Categories, cats: dict[str, int]) -> None:
    housing = cats["expense.housing"]
    cid = svc.create_category("Hipoteca extra", ADMIN, parent_id=housing)
    own = next(c for c in svc.tree(VIEWER) if c.id == cid)
    assert (own.kind, own.parent_id, own.system_key, own.name) == (
        "expense", housing, None, "Hipoteca extra",
    )  # fmt: skip
    svc.update_category(cid, ADMIN, name="Hipoteca 2")
    root = svc.create_category("Ingresos varios", ADMIN, kind="income")
    svc.update_category(cid, ADMIN, parent_id=cats["expense.food"], sort_order=7)
    moved = next(c for c in svc.tree(VIEWER) if c.id == cid)
    assert (moved.parent_id, moved.sort_order, moved.name) == (
        cats["expense.food"],
        7,
        "Hipoteca 2",
    )
    assert code_of(svc.update_category, cid, ADMIN, parent_id=root) == "E_CATEGORY_KIND"
    svc.archive_category(cid, ADMIN)
    assert cid not in {c.id for c in svc.tree(VIEWER)}
    assert cid in {c.id for c in svc.tree(VIEWER, include_archived=True)}
    svc.archive_category(cid, ADMIN, archived=False)
    assert cid in {c.id for c in svc.tree(VIEWER)}


def test_two_levels_one_kind_and_unique_names(svc: Categories, cats: dict[str, int]) -> None:
    leaf = cats["expense.housing.utilities"]
    assert code_of(svc.create_category, "Nieta", ADMIN, parent_id=leaf) == "E_CATEGORY_DEPTH"
    assert (
        code_of(svc.create_category, "Mal", ADMIN, parent_id=cats["expense.food"], kind="income")
        == "E_CATEGORY_KIND"
    )
    assert code_of(svc.create_category, "Sin tipo", ADMIN) == "E_CATEGORY_KIND"
    svc.create_category("Gimnasio", ADMIN, parent_id=cats["expense.leisure"])
    # same name under the same parent (any case), and the translated name of a seeded sibling
    assert (
        code_of(svc.create_category, "GIMNASIO", ADMIN, parent_id=cats["expense.leisure"])
        == "E_CATEGORY_NAME_EXISTS"
    )
    assert (
        code_of(svc.create_category, "groceries", ADMIN, parent_id=cats["expense.food"])
        == "E_CATEGORY_NAME_EXISTS"
    )
    svc.create_category("Gimnasio", ADMIN, parent_id=cats["expense.food"])  # another parent
    for bad in ("", "   ", "x" * 61, "a\x00b", "a\nb\u202ec"):
        assert code_of(svc.create_category, bad, ADMIN, kind="expense") == "E_CATEGORY_NAME"
    assert (
        code_of(svc.create_category, "Huérfana", ADMIN, parent_id=99999) == "E_CATEGORY_NOT_FOUND"
    )


def test_seeded_categories_are_not_moved_or_deleted(svc: Categories, cats: dict[str, int]) -> None:
    salary = cats["income.salary"]
    assert (
        code_of(svc.update_category, cats["internal.own_assets"], ADMIN, name="Otra")
        == "E_CATEGORY_SYSTEM"
    )
    assert (
        code_of(svc.update_category, cats["expense.food"], ADMIN, parent_id=cats["expense.leisure"])
        == "E_CATEGORY_SYSTEM"
    )
    assert (
        code_of(svc.update_category, cats["expense.food.groceries"], ADMIN, parent_id=None)
        == "E_CATEGORY_SYSTEM"
    )
    assert code_of(svc.delete_category, salary, ADMIN) == "E_CATEGORY_INITIAL"
    svc.update_category(salary, ADMIN, sort_order=3)  # order and archive are allowed
    svc.archive_category(salary, ADMIN)
    with pytest.raises(PermissionError):
        svc.update_category(salary, VIEWER, sort_order=1)
    assert UNSET is not None


def test_a_parent_with_children_cannot_become_a_child(svc: Categories) -> None:
    parent = svc.create_category("Ocio extra", ADMIN, kind="expense")
    svc.create_category("Cine", ADMIN, parent_id=parent)
    other = svc.create_category("Otro padre", ADMIN, kind="expense")
    assert code_of(svc.update_category, parent, ADMIN, parent_id=other) == "E_CATEGORY_DEPTH"
    assert code_of(svc.update_category, other, ADMIN, parent_id=other) == "E_CATEGORY_DEPTH"


def test_archiving_cascades_and_is_refused_with_rules(
    svc: Categories, cats: dict[str, int]
) -> None:
    parent = svc.create_category("Padre", ADMIN, kind="expense")
    child = svc.create_category("Hija", ADMIN, parent_id=parent)
    rule = svc.create_rule(RuleInput("description", "contains", "hija", child), ADMIN)
    assert code_of(svc.archive_category, parent, ADMIN) == "E_CATEGORY_HAS_RULES"
    svc.delete_rule(rule, ADMIN)
    svc.archive_category(parent, ADMIN)
    assert {c.id for c in svc.tree(VIEWER, include_archived=True) if c.archived} == {parent, child}
    assert (
        code_of(svc.archive_category, child, ADMIN, archived=False) == "E_CATEGORY_PARENT_ARCHIVED"
    )
    assert (
        code_of(svc.create_rule, RuleInput("description", "contains", "x", child), ADMIN)
        == "E_CATEGORY_ARCHIVED"
    )
    assert (
        code_of(svc.create_category, "Nueva", ADMIN, parent_id=parent)
        == "E_CATEGORY_PARENT_ARCHIVED"
    )
    svc.archive_category(parent, ADMIN, archived=False)
    assert code_of(svc.archive_category, 99999, ADMIN) == "E_CATEGORY_NOT_FOUND"
    del cats


# ---------------------------------------------------------------- rules (criterion 5)


def test_rule_values_are_normalized(svc: Categories, cats: dict[str, int]) -> None:
    rid = svc.create_rule(
        RuleInput(
            "counterparty", "contains", "  Qz.*  Market+ [1]  ", cats["expense.food.groceries"]
        ),
        ADMIN,
    )
    (view,) = svc.rules(VIEWER)
    assert (view.id, view.value, view.priority, view.sign, view.active) == (
        rid, "qz.* market+ [1]", 10, "any", True,
    )  # fmt: skip


def test_regex_characters_are_literal(env: Env, ids: dict[str, int], cats: dict[str, int]) -> None:
    svc = Categories(env.factory)
    a, b, c = add_movements(
        env,
        [
            {"account": ids["cash"], "day": "2024-03-01", "amount": -5, "description": "a.c shop"},
            {"account": ids["cash"], "day": "2024-03-02", "amount": -5, "description": "abc shop"},
            {"account": ids["cash"], "day": "2024-03-03", "amount": -5, "description": "xx(a|b)"},
        ],
    )
    svc.create_rule(RuleInput("description", "starts_with", "a.c", cats["expense.shopping"]), ADMIN)
    svc.create_rule(RuleInput("description", "contains", "(a|b)", cats["expense.other"]), ADMIN)
    preview = svc.bulk_preview(BulkOptions(), ADMIN)
    svc.bulk_confirm(preview, ADMIN)
    assert movement(env, a).category_id == cats["expense.shopping"]
    assert movement(env, b).category_id is None  # "a.c" is not the pattern a, any char, c
    assert movement(env, c).category_id == cats["expense.other"]


def test_rule_validation_codes(svc: Categories, cats: dict[str, int], ids: dict[str, int]) -> None:
    cat = cats["expense.shopping"]

    def make(**kw: Any) -> RuleInput:
        base: dict[str, Any] = {
            "field": "description", "op": "equals", "value": "x", "category_id": cat,
        }  # fmt: skip
        return RuleInput(**{**base, **kw})

    assert code_of(svc.create_rule, make(value=""), ADMIN) == "E_RULE_VALUE_EMPTY"
    assert code_of(svc.create_rule, make(value="  \u00a0 "), ADMIN) == "E_RULE_VALUE_EMPTY"
    assert code_of(svc.create_rule, make(value="a" * 101), ADMIN) == "E_RULE_VALUE_TOO_LONG"
    assert code_of(svc.create_rule, make(value="a" * 5000), ADMIN) == "E_RULE_VALUE_TOO_LONG"
    svc.create_rule(make(value="a" * 100), ADMIN)
    assert code_of(svc.create_rule, make(field="amount"), ADMIN) == "E_RULE_FIELD"
    assert code_of(svc.create_rule, make(op="regex"), ADMIN) == "E_RULE_OP"
    assert code_of(svc.create_rule, make(sign="both"), ADMIN) == "E_RULE_SIGN"
    assert code_of(svc.create_rule, make(priority=0), ADMIN) == "E_RULE_PRIORITY"
    assert code_of(svc.create_rule, make(priority=100_001), ADMIN) == "E_RULE_PRIORITY"
    assert code_of(svc.create_rule, make(category_id=99999), ADMIN) == "E_CATEGORY_NOT_FOUND"
    assert code_of(svc.create_rule, make(account_id=99999), ADMIN) == "E_ACCOUNT_NOT_FOUND"
    svc.create_rule(make(account_id=ids["cash"], sign="negative"), ADMIN)


def test_rule_501_is_rejected(env: Env, svc: Categories, cats: dict[str, int]) -> None:
    cat = cats["expense.shopping"]
    with env.factory.begin() as s:  # 500 rules straight in the table (fast)
        s.add_all(
            [
                m.CategoryRule(
                    priority=i + 1, field=m.RuleField.DESCRIPTION, op=m.RuleOp.EQUALS,
                    value=f"v{i}", sign=m.RuleSign.ANY, category_id=cat,
                )
                for i in range(MAX_RULES)
            ]
        )  # fmt: skip
    assert code_of(svc.create_rule, RuleInput("description", "equals", "one more", cat), ADMIN) == (
        "E_RULES_LIMIT"
    )
    svc.delete_rule(svc.rules(VIEWER)[0].id, ADMIN)
    svc.create_rule(RuleInput("description", "equals", "one more", cat), ADMIN)


def test_update_delete_and_reorder_rules(svc: Categories, cats: dict[str, int]) -> None:
    cat = cats["expense.shopping"]
    r1 = svc.create_rule(RuleInput("description", "equals", "one", cat), ADMIN)
    r2 = svc.create_rule(RuleInput("description", "equals", "two", cat), ADMIN)
    r3 = svc.create_rule(RuleInput("description", "equals", "three", cat, priority=5), ADMIN)
    assert [r.id for r in svc.rules(VIEWER)] == [r3, r1, r2]
    assert code_of(svc.reorder_rules, [r1, r2], ADMIN) == "E_RULE_REORDER"
    assert code_of(svc.reorder_rules, [r1, r2, r2], ADMIN) == "E_RULE_REORDER"
    svc.reorder_rules([r2, r3, r1], ADMIN)
    assert [(r.id, r.priority) for r in svc.rules(VIEWER)] == [(r2, 10), (r3, 20), (r1, 30)]
    svc.update_rule(r1, RuleInput("counterparty", "starts_with", " NEW ", cat, active=False), ADMIN)
    view = next(r for r in svc.rules(VIEWER) if r.id == r1)
    assert (view.field, view.op, view.value, view.active, view.priority) == (
        "counterparty", "starts_with", "new", False, 30,
    )  # fmt: skip
    svc.delete_rule(r2, ADMIN)
    assert code_of(svc.delete_rule, r2, ADMIN) == "E_RULE_NOT_FOUND"
    assert code_of(svc.update_rule, r2, RuleInput("description", "equals", "x", cat), ADMIN) == (
        "E_RULE_NOT_FOUND"
    )


# ---------------------------------------------------------------- manual assignment


def test_manual_set_clear_and_release(
    env: Env, svc: Categories, ids: dict[str, int], cats: dict[str, int]
) -> None:
    (mid,) = add_movements(
        env, [{"account": ids["cash"], "day": "2024-03-01", "amount": -9, "description": "pay"}]
    )
    rule = svc.create_rule(
        RuleInput("description", "equals", "pay", cats["expense.shopping"]), ADMIN
    )
    assert svc.set_category([mid], cats["expense.health"], ADMIN) == 1
    row = movement(env, mid)
    assert (row.category_id, row.category_source, row.category_rule_id) == (
        cats["expense.health"], m.CategorySource.MANUAL, None,
    )  # fmt: skip
    svc.set_category([mid], None, ADMIN)  # a manual removal is still manual
    row = movement(env, mid)
    assert (row.category_id, row.category_source) == (None, m.CategorySource.MANUAL)
    assert svc.release_to_rules([mid], ADMIN) == 1
    row = movement(env, mid)
    assert (row.category_id, row.category_source, row.category_rule_id) == (
        cats["expense.shopping"], m.CategorySource.RULE, rule,
    )  # fmt: skip
    svc.set_category([mid], cats["expense.health"], ADMIN)  # clears the rule id (CHECK)
    assert movement(env, mid).category_rule_id is None


def test_only_categorizable_movements_all_or_nothing(
    env: Env, svc: Categories, ids: dict[str, int], cats: dict[str, int]
) -> None:
    ok, transfer, buy, in_funds, adjust = add_movements(
        env,
        [
            {"account": ids["cash"], "day": "2024-03-01", "amount": -9},
            {"account": ids["cash"], "day": "2024-03-01", "amount": -9, "type": MT.TRANSFER_OUT},
            {"account": ids["cash"], "day": "2024-03-01", "amount": -9, "type": MT.BUY,
             "instrument_id": ids["fa"], "units": Decimal(1)},
            {"account": ids["funds"], "day": "2024-03-01", "amount": -9, "type": MT.FEE},
            {"account": ids["cash"], "day": "2024-03-01", "amount": 9, "type": MT.ADJUSTMENT},
        ],
    )  # fmt: skip
    cat = cats["expense.health"]
    for bad in (transfer, buy, in_funds, adjust):
        assert code_of(svc.set_category, [ok, bad], cat, ADMIN) == "E_NOT_CATEGORIZABLE"
        assert movement(env, ok).category_id is None  # nothing was written
    assert code_of(svc.set_category, [ok, 99999], cat, ADMIN) == "E_MOVEMENT_NOT_FOUND"
    assert code_of(svc.set_category, [], cat, ADMIN) == "E_BATCH_EMPTY"
    assert code_of(svc.set_category, [ok], 99999, ADMIN) == "E_CATEGORY_NOT_FOUND"
    assert code_of(svc.propose_rule, transfer, ADMIN) == "E_NOT_CATEGORIZABLE"
    assert svc.set_category([ok, ok], cat, ADMIN) == 1  # repeated ids count once


def test_batch_of_501_ids_is_refused_and_500_goes_through(
    env: Env, svc: Categories, ids: dict[str, int], cats: dict[str, int]
) -> None:
    many = add_movements(
        env,
        [{"account": ids["cash"], "day": "2024-03-01", "amount": -1} for _ in range(501)],
    )
    cat = cats["expense.health"]
    assert code_of(svc.set_category, many, cat, ADMIN) == "E_BATCH_TOO_LARGE"
    assert svc.set_category(many[:500], cat, ADMIN) == 500


def test_propose_rule_from_a_movement(env: Env, svc: Categories, ids: dict[str, int]) -> None:
    a, b, c, d = add_movements(
        env,
        [
            {"account": ids["cash"], "day": "2024-03-01", "amount": -9,
             "description": "Card  payment 77", "counterparty": "  QZ Market  Demo "},
            {"account": ids["cash"], "day": "2024-03-01", "amount": 9,
             "description": "Refund 77"},
            {"account": ids["cash"], "day": "2024-03-01", "amount": -9,
             "description": "d" * 150},
            {"account": ids["cash"], "day": "2024-03-01", "amount": -9},
        ],
    )  # fmt: skip
    p = svc.propose_rule(a, ADMIN)
    assert (p.field, p.op, p.value, p.sign, p.account_id) == (
        "counterparty", "equals", "qz market demo", "negative", ids["cash"],
    )  # fmt: skip
    p = svc.propose_rule(a, ADMIN, field="description")
    assert (p.field, p.value) == ("description", "card payment 77")
    p = svc.propose_rule(b, ADMIN)  # no counterparty: the description
    assert (p.field, p.value, p.sign) == ("description", "refund 77", "positive")
    p = svc.propose_rule(c, ADMIN)
    assert (p.op, len(p.value)) == ("starts_with", 100)
    assert code_of(svc.propose_rule, d, ADMIN) == "E_RULE_NO_TEXT"
    assert code_of(svc.propose_rule, 99999, ADMIN) == "E_MOVEMENT_NOT_FOUND"
    with env.factory() as s:  # nothing was written
        assert s.scalars(select(m.CategoryRule)).first() is None


# ---------------------------------------------------------------- roles (criterion 8)


def test_guest_gets_forbidden_everywhere_viewer_only_reads(
    env: Env, svc: Categories, ids: dict[str, int], cats: dict[str, int]
) -> None:
    (mid,) = add_movements(env, [{"account": ids["cash"], "day": "2024-03-01", "amount": -9}])
    rid = svc.create_rule(RuleInput("description", "equals", "x", cats["expense.health"]), ADMIN)
    reads = [lambda a: svc.tree(a), lambda a: svc.rules(a)]
    writes = [
        lambda a: svc.create_category("Zeta", a, kind="expense"),
        lambda a: svc.update_category(cats["income.salary"], a, sort_order=1),
        lambda a: svc.archive_category(cats["income.salary"], a),
        lambda a: svc.create_rule(RuleInput("description", "equals", "y", cats["expense.health"]), a),
        lambda a: svc.update_rule(rid, RuleInput("description", "equals", "y", cats["expense.health"]), a),
        lambda a: svc.delete_rule(rid, a),
        lambda a: svc.reorder_rules([rid], a),
        lambda a: svc.propose_rule(mid, a),
        lambda a: svc.set_category([mid], cats["expense.health"], a),
        lambda a: svc.release_to_rules([mid], a),
        lambda a: svc.bulk_preview(BulkOptions(), a),
    ]  # fmt: skip
    for call in reads:
        with pytest.raises(PermissionError):
            call(GUEST)
        call(VIEWER)
        call(ADMIN)
    for call in writes:
        with pytest.raises(PermissionError):
            call(GUEST)
        with pytest.raises(PermissionError):
            call(VIEWER)
    assert movement(env, mid).category_id is None
    with pytest.raises(PermissionError):
        svc.bulk_confirm(svc.bulk_preview(BulkOptions(), ADMIN), VIEWER)


# ---------------------------------------------------------------- minimization (criterion 5b)


def test_no_text_reaches_logs_or_audit(
    env: Env,
    svc: Categories,
    ids: dict[str, int],
    cats: dict[str, int],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    name = f"Cat {SENTINEL}"
    cid = svc.create_category(name, ADMIN, kind="expense")
    svc.update_category(cid, ADMIN, name=f"Cat {SENTINEL} 2")
    rid = svc.create_rule(RuleInput("description", "contains", f"desc {SENTINEL}", cid), ADMIN)
    (mid,) = add_movements(
        env,
        [
            {"account": ids["cash"], "day": "2024-03-01", "amount": -9,
             "description": f"desc {SENTINEL}", "counterparty": f"cp {SENTINEL}"},
        ],
    )  # fmt: skip
    svc.bulk_confirm(svc.bulk_preview(BulkOptions(), ADMIN), ADMIN)
    assert movement(env, mid).category_id == cid
    svc.set_category([mid], cats["expense.health"], ADMIN)
    svc.release_to_rules([mid], ADMIN)
    svc.propose_rule(mid, ADMIN)
    svc.update_rule(rid, RuleInput("description", "contains", f"other {SENTINEL}", cid), ADMIN)
    svc.delete_rule(rid, ADMIN)
    with pytest.raises(CategoryError) as err:
        svc.create_rule(RuleInput("description", "contains", SENTINEL * 20, cid), ADMIN)
    assert SENTINEL not in str(err.value)
    assert SENTINEL not in audit_texts(env).lower()
    assert SENTINEL not in caplog.text.lower()
    assert any(r.action == "category.bulk_apply" for r in _audit_rows(env))


def _audit_rows(env: Env) -> list[m.AuditLog]:
    with env.factory() as s:
        return list(s.scalars(select(m.AuditLog)))


@settings(
    max_examples=150,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(value=st.text(max_size=300), name=st.text(max_size=90))
def test_fuzz_any_text_is_accepted_normalized_or_refused_with_a_closed_code(
    svc: Categories, cats: dict[str, int], value: str, name: str
) -> None:
    """Hostile rule values and category names: stored normalized and bounded, or a closed code."""
    refused: CategoryError | None = None
    try:
        rid = svc.create_rule(
            RuleInput("description", "contains", value, cats["expense.other"]), ADMIN
        )
    except CategoryError as error:
        refused = error
    if refused is not None:
        assert refused.code in {
            "E_RULE_VALUE_EMPTY",
            "E_RULE_VALUE_TOO_LONG",
            "E_RULE_VALUE_CHARS",
            "E_RULE_VALUE_PERSONAL",
        }
    else:
        stored = next(r for r in svc.rules(VIEWER) if r.id == rid)
        assert stored.value == normalize_text(value)
        assert 0 < len(stored.value) <= 100
        svc.delete_rule(rid, ADMIN)
    refused = None
    try:
        cid = svc.create_category(name, ADMIN, kind="expense")
    except CategoryError as error:
        refused = error
    if refused is not None:
        assert refused.code in {"E_CATEGORY_NAME", "E_CATEGORY_NAME_EXISTS"}
    else:
        own = next(c for c in svc.tree(VIEWER) if c.id == cid)
        assert own.name == own.name.strip()
        assert 0 < len(own.name) <= 60
        assert "\n" not in own.name
        svc.archive_category(cid, ADMIN)


# ---------------------------------------------------------------- phase 4b close (review fixes)


@pytest.mark.parametrize("bad", ["\x00", "ab\x07cd", "a\u202ebc", "zero\u200bwidth", "\x7f"])
def test_a_rule_value_with_control_or_format_characters_is_refused(
    svc: Categories, cats: dict[str, int], bad: str
) -> None:
    """F4b-B2: Unicode Cc and Cf never reach the database (a NUL used to fail its CHECK)."""
    data = RuleInput("description", "contains", bad, cats["expense.other"])
    assert code_of(svc.create_rule, data, ADMIN) == "E_RULE_VALUE_CHARS"
    rid = svc.create_rule(
        RuleInput("description", "contains", "fine", cats["expense.other"]), ADMIN
    )
    assert code_of(svc.update_rule, rid, data, ADMIN) == "E_RULE_VALUE_CHARS"
    assert [r.value for r in svc.rules(VIEWER)] == ["fine"]


def test_a_rule_value_holding_an_iban_is_refused(svc: Categories, cats: dict[str, int]) -> None:
    """F4b-B3: an IBAN (any spacing, any case) is a third party's data and never matches."""
    iban = make_iban("ES", "0" * 19 + "7")  # invented, built at run time
    spaced = " ".join(iban[i : i + 4] for i in range(0, len(iban), 4))
    for value in (iban, spaced, iban.lower(), f"pago a {spaced} ok"):
        data = RuleInput("counterparty", "contains", value, cats["expense.other"])
        assert code_of(svc.create_rule, data, ADMIN) == "E_RULE_VALUE_PERSONAL"
    assert svc.rules(VIEWER) == []
    ok = RuleInput("counterparty", "contains", "es91 not an iban", cats["expense.other"])
    svc.create_rule(ok, ADMIN)


def test_the_logs_carry_real_event_codes_and_ids(
    svc: Categories, cats: dict[str, int], caplog: pytest.LogCaptureFixture
) -> None:
    """F4b-B1: ``category.create`` with ``category_id``, not renamed events with aliases."""
    caplog.set_level(logging.INFO)
    cid = svc.create_category("Una propia", ADMIN, kind="expense")
    rid = svc.create_rule(RuleInput("description", "contains", "x1", cid), ADMIN)
    svc.update_rule(rid, RuleInput("description", "contains", "x2", cid), ADMIN)
    svc.delete_rule(rid, ADMIN)
    svc.update_category(cid, ADMIN, sort_order=3)
    svc.archive_category(cid, ADMIN)
    messages = [r.getMessage() for r in caplog.records if r.name == "caudal.categories"]
    assert messages == [
        "category.create",
        "category_rule.create",
        "category_rule.update",
        "category_rule.delete",
        "category.update",
        "category.archive",
    ]
    fields = [
        getattr(r, "caudal_fields", None) for r in caplog.records if r.name == "caudal.categories"
    ]
    assert fields == [
        {"category_id": cid},
        {"rule_id": rid},
        {"rule_id": rid},
        {"rule_id": rid},
        {"category_id": cid},
        {"category_id": cid},
    ]


def test_reorder_and_names_and_other_inputs_are_bounded(
    svc: Categories, cats: dict[str, int]
) -> None:
    """F4b-I2."""
    assert code_of(svc.reorder_rules, list(range(1, 502)), ADMIN) == "E_RULE_REORDER"
    assert code_of(svc.create_category, "x" * 10_000, ADMIN, kind="expense") == "E_CATEGORY_NAME"
    assert code_of(svc.create_category, "x" * 241, ADMIN, kind="expense") == "E_CATEGORY_NAME"
    # 61 characters that NFC would not shorten are still too long
    assert code_of(svc.create_category, "y" * 61, ADMIN, kind="expense") == "E_CATEGORY_NAME"


def test_propose_rule_from_a_zero_amount_has_its_own_code(
    env: Env, svc: Categories, ids: dict[str, int]
) -> None:
    (zero,) = add_movements(
        env,
        [{"account": ids["cash"], "day": "2024-03-01", "amount": 0, "counterparty": "Qz Shop"}],
    )
    assert code_of(svc.propose_rule, zero, ADMIN) == "E_RULE_ZERO_AMOUNT"


def test_the_errors_of_the_services_are_not_import_errors() -> None:
    from app.cashflow.errors import CashflowDomainError
    from app.cashflow.service import CashflowParamError, CashflowServiceError
    from app.imports.types import ImportError_

    for cls in (CategoryError, CashflowServiceError, CashflowParamError):
        assert issubclass(cls, CashflowDomainError)
        assert not issubclass(cls, ImportError_)
    assert CashflowDomainError("E_X", "field").code == "E_X"


def test_seeded_income_and_expense_categories_can_be_renamed(
    env: Env, svc: Categories, cats: dict[str, int]
) -> None:
    """0.1.0.dev10: the key stays, so rules and movements keep pointing at it."""
    food = cats["expense.food"]
    names = {c.id: c for c in svc.tree(ADMIN, locale="es")}
    shown = names[food].name
    svc.update_category(food, ADMIN, name=shown, parent_id=None, sort_order=4)  # the form as is
    svc.update_category(food, ADMIN, name="Comida y bebida")
    renamed = {c.id: c for c in svc.tree(ADMIN, locale="en")}[food]
    assert renamed.name == "Comida y bebida" and renamed.system_key == "expense.food"
    svc.update_category(food, ADMIN, name="Food")  # the English catalog name: translated again
    assert {c.id: c for c in svc.tree(ADMIN, locale="es")}[food].name == shown
    own = cats["internal.own_assets"]
    internal = {c.id: c for c in svc.tree(ADMIN, locale="es")}[own]
    svc.update_category(own, ADMIN, name=internal.name, sort_order=2)  # unchanged: allowed
