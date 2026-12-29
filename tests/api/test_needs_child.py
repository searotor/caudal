"""A category with subcategories is only a total (SPEC 16.2.2, criteria 2.b and 2.c): nothing new
is given to it, what it had stays, and «Por reasignar» lists it. Invented data."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Any

import pytest
from sqlalchemy import select, update

from app.api.errors import FORBIDDEN_BODY
from app.core.types import Actor, Role
from app.db import models as m
from app.reports.service import ReportQuery

from .conftest import Harness
from .test_category_edits import _code, _one, _seed, _tree
from .test_category_suggestions import _book, _created, _movement, _stored, post

JSON = {"Accept": "application/json"}
ACTOR = Actor("user", "1", Role.ADMIN)
NEEDS = (400, "E_CATEGORY_NEEDS_CHILD")


def _get(h: Harness, path: str, who: str = "admin") -> dict[str, Any]:
    r = h.call(who, "GET", path, headers=JSON)
    assert r.status_code == 200, r.text
    return dict(r.json())


def _rule(category: int, value: str = "BAZAR QUIMERA", **kw: Any) -> dict[str, Any]:
    return {"field": "description", "op": "contains", "value": value, "category_id": category, **kw}


def _item(category: int, name: str = "Prevista inventada") -> dict[str, Any]:
    return {
        "direction": "expense", "name": name, "amount": "5", "currency": "EUR",
        "first_due": "2025-01-01", "recurrence": "none", "category_id": category,
    }  # fmt: skip


def _child(h: Harness, parent: int, name: str = "Hija inventada", **kw: Any) -> int:
    body = {"name": name, "parent_id": parent, **kw}
    return _created(h, "/categories", body)


def _family(h: Harness) -> tuple[int, int, int, dict[str, int]]:
    """(account, category, pending movement, ids of a movement, a rule and an item of it)."""
    account, category, pending = _book(h)
    with h.services.factory() as s:
        moved = s.scalars(select(m.Movement.id).where(m.Movement.category_id == category)).all()
    rule = _created(h, "/categories/rules", _rule(category))
    item = _created(h, "/forecast/items", _item(category))
    return account, category, pending, {"movement": moved[0], "rule": rule, "item": item}


def test_no_way_in(harness: Harness) -> None:
    h = harness
    _account, category, pending, has = _family(h)
    _child(h, category)
    assert _one(h, category)["assignable"] is False
    review = f"/movements/review/{pending}"
    for path, body in (
        ("/movements/category", {"ids": [pending], "category_id": category}),
        (f"/movements/{pending}/category", {"category_id": category}),
        (f"{review}/category", {"category_id": category}),
        (f"{review}/rule", {"category_id": category}),
        ("/movements/review/rule", _rule(category)),
        ("/categories/rules", _rule(category)),
        (f"/categories/rules/{has['rule']}", _rule(category, "OTRO TEXTO")),
        ("/forecast/items", _item(category)),
        (f"/forecast/items/{has['item']}", _item(category, "Otro nombre")),
    ):
        assert _code(post(h, "admin", path, body)) == NEEDS, path
    assert _stored(h, pending) == (None, None, False)
    # what it had is as it was, and the rule can be turned off without choosing
    assert _stored(h, has["movement"]) == (category, "manual", False)
    off = _rule(category, active=False)
    assert post(h, "admin", f"/categories/rules/{has['rule']}", off).status_code == 200
    # archived, the subcategory does not count
    child = next(c["id"] for c in _tree(h)["categories"] if c["parent_id"] == category)
    post(h, "admin", f"/categories/{child}/archive", {})
    r = post(h, "admin", "/movements/category", {"ids": [pending], "category_id": category})
    assert r.status_code == 200, r.text


def test_the_marked_rule_leaves_its_movements_pending(ingress: Harness) -> None:
    h = ingress
    account, category, pending, has = _family(h)
    later = _seed(h, "expense.education")
    after = _created(h, "/categories/rules", _rule(later, priority=900))
    by_rule = _movement(h, account, "BAZAR QUIMERA 31")
    # both by the first rule, before it was marked
    post(h, "admin", "/movements/category/release", {"ids": [by_rule]})
    assert _stored(h, by_rule) == (category, "rule", False)
    _child(h, category)
    marks = {r["id"]: r["needs_child"] for r in _get(h, "/categories/rules")["rules"]}
    assert marks == {has["rule"]: True, after: False}
    [shown] = _get(h, "/movements/review")["items"]
    assert (shown["rule_category_id"], shown["rule_needs_child"]) == (category, True)
    assert shown["suggestion"] is None

    everything = {"only_uncategorized": False}
    preview = post(h, "admin", "/categories/rules/apply/preview", everything).json()
    assert preview["changes"] == 0
    # given back to the rules, a movement waits: the later rule does not take it
    post(h, "admin", "/movements/category/release", {"ids": [has["movement"]]})
    assert _stored(h, has["movement"]) == (None, None, False)
    assert _stored(h, by_rule) == (category, "rule", False)
    # «always do this» with a rule after it does not take them either
    r = post(h, "admin", "/movements/review/rule", _rule(later, "QUIMERA"))
    assert r.json()["changed"] == 0
    assert _stored(h, pending) == (None, None, False)


def test_it_is_neither_learned_nor_suggested(ingress: Harness) -> None:
    h = ingress
    _account, category, pending = _book(h)
    assert _get(h, "/movements")["suggestions"]["total"] == 1
    _child(h, category)
    assert _get(h, "/movements")["suggestions"]["total"] == 0
    r = post(h, "admin", "/movements/suggestions/accept", {"picks": [f"{pending}:{category}"]})
    assert _code(r) == (409, "E_SUGGESTION_STALE")
    # one shown before, accepted at the very moment the subcategory appears
    assert h.services.suggestions._apply({pending: category}, ACTOR) == 0
    assert _stored(h, pending) == (None, None, False)


def test_undoing_a_transfer_gives_back_the_category_there_was(ingress: Harness) -> None:
    h = ingress
    _account, category, _pending, has = _family(h)
    other = _created(h, "/accounts", {
        "institution_id": 1, "name": "Otra inventada", "type": "savings", "currency": "EUR",
    })  # fmt: skip
    into = _movement(h, other, "Entrada inventada", "20.00")
    # by a rule: a category set by hand says the movement is an expense, and it does not pair
    post(h, "admin", "/movements/category/release", {"ids": [has["movement"]]})
    _child(h, category)
    r = post(h, "admin", "/transfers/pair", {"first_id": has["movement"], "second_id": into})
    assert r.status_code == 200, r.text
    assert _stored(h, has["movement"])[0] is None
    with h.services.factory() as s:
        match = s.scalars(select(m.MovementMatch.id)).one()
    h.services.matches.undo(match, ACTOR)
    assert _stored(h, has["movement"]) == (category, "rule", False)


# --------------------------------------------------------------------------- first subcategory


def _of(h: Harness, has: dict[str, int]) -> tuple[int | None, ...]:
    with h.services.factory() as s:
        return (
            s.get_one(m.Movement, has["movement"]).category_id,
            s.get_one(m.CategoryRule, has["rule"]).category_id,
            s.get_one(m.PlannedItem, has["item"]).category_id,
        )


def _create(h: Harness, parent: int, existing: str) -> int:
    return _child(h, parent, existing=existing)


def _restore(h: Harness, parent: int, existing: str) -> int:
    with h.services.factory.begin() as s:
        row = m.Category(id=900, parent_id=parent, kind=m.CategoryKindEnum.EXPENSE, name="Hija",
                         sort_order=1, archived_at="2026-01-01T00:00:00.000Z")  # fmt: skip
        s.add(row)
    body = {"archived": False, "existing": existing}
    assert post(h, "admin", "/categories/900/archive", body).status_code == 200
    return 900


def _move_in(h: Harness, parent: int, existing: str) -> int:
    own = _created(h, "/categories", {"name": "Propia inventada", "kind": "expense"})
    body = {"parent_id": parent, "existing": existing}
    assert post(h, "admin", f"/categories/{own}", body).status_code == 200
    return own


@pytest.mark.parametrize("how", [_create, _restore, _move_in])
@pytest.mark.parametrize("existing", ["new", "other", "later"])
def test_the_first_subcategory_asks_what_to_do(
    ingress: Harness, how: Callable[[Harness, int, str], int], existing: str
) -> None:
    h = ingress
    _account, category, _pending, has = _family(h)
    child = how(h, category, existing)
    children = {c["id"]: c for c in _tree(h)["categories"] if c["parent_id"] == category}
    if existing == "other":
        [target] = children.keys() - {child}
        assert children[target]["name"] == "Otros"
        assert _one(h, category)["has_other"] is True
    else:
        assert children.keys() == {child}
        target = child if existing == "new" else category
    assert _of(h, has) == (target, target, target)
    with h.services.factory() as s:
        left = s.scalars(select(m.Movement.id).where(m.Movement.category_id == category)).all()
        source = s.get_one(m.Movement, has["movement"]).category_source
        audits = s.scalars(
            select(m.AuditLog.detail).where(m.AuditLog.action == "category.bulk_apply")
        ).all()
    assert len(left) == (3 if existing == "later" else 0)
    assert source is m.CategorySource.MANUAL
    assert [("Hija" in str(d), '"changed":3' in str(d)) for d in audits] == (
        [] if existing == "later" else [(False, True)]
    )
    groups = _tree(h)["reassign"]
    assert groups == (
        [{"category_id": category, "movements": 3, "rules": 1, "planned_items": 1}]
        if existing == "later"
        else []
    )


def test_only_the_first_one_moves_anything(ingress: Harness) -> None:
    h = ingress
    _account, category, _pending, has = _family(h)
    _child(h, category)
    _child(h, category, "Segunda inventada", existing="new")
    assert _of(h, has) == (category,) * 3
    r = post(h, "admin", "/categories", {"name": "X", "kind": "expense", "existing": "all"})
    assert _code(r) == (400, "E_VALIDATION")


def test_the_other_subcategory(harness: Harness) -> None:
    h = harness
    _account, category, _pending = _book(h)
    path = f"/categories/{category}/other"
    for who in ("guest", "viewer"):
        assert post(h, who, path, {}).content == FORBIDDEN_BODY
    assert _code(post(h, "admin", path, {})) == (400, "E_CATEGORY_NO_CHILDREN")
    assert _code(post(h, "admin", path, {"x": 1})) == (400, "E_VALIDATION")
    assert _code(post(h, "admin", "/categories/99999/other", {})) == (404, "E_CATEGORY_NOT_FOUND")
    _child(h, category)
    other = post(h, "admin", path, {}).json()["id"]
    assert (_one(h, other)["name"], _one(h, other)["parent_id"]) == ("Otros", category)
    # the same one again, also from the archive
    post(h, "admin", f"/categories/{other}/archive", {})
    assert _one(h, category)["has_other"] is False
    assert post(h, "admin", path, {}).json()["id"] == other
    assert _one(h, other)["archived"] is False
    # the factory one of «Seguros» is one too
    insurance = _seed(h, "expense.insurance")
    r = post(h, "admin", f"/categories/{insurance}/other", {})
    assert r.json()["id"] == _seed(h, "expense.insurance.other")


# --------------------------------------------------------------------------- reassign


def test_the_list_to_reassign(harness: Harness) -> None:
    h = harness
    account, category, _pending, has = _family(h)
    assert _get(h, "/categories/reassign")["groups"] == []
    child = _child(h, category)
    for who in ("viewer", "admin"):
        data = _get(h, "/categories/reassign", who)
        assert data["groups"] == [
            {"category_id": category, "movements": 3, "rules": 1, "planned_items": 1}
        ]
        assert (data["category_id"], data["total"], len(data["items"])) == (category, 3, 3)
        assert [r["id"] for r in data["rules"]] == [has["rule"]]
        assert [p["id"] for p in data["planned_items"]] == [has["item"]]
    assert h.call("guest", "GET", "/categories/reassign").content == FORBIDDEN_BODY
    assert h.call("viewer", "GET", "/categories/reassign").status_code == 200  # the page
    for query, n in (
        ("?search=quimera%201001", 1), ("?date_from=2025-03-05", 0), (f"?account_id={account}", 3),
        (f"?account_id={account + 1}", 0), (f"?category_id={child}", 0), ("?page=2", 0),
    ):  # fmt: skip
        assert len(_get(h, f"/categories/reassign{query}")["items"]) == n, query
    for bad in ("?x=1", "?page=0", "?category_id=0", "?date_from=ayer"):
        assert h.call("admin", "GET", f"/categories/reassign{bad}").status_code == 400, bad

    ids = [i["id"] for i in _get(h, "/categories/reassign")["items"]]
    assert post(
        h, "admin", "/movements/category", {"ids": ids, "category_id": child}
    ).status_code == 200  # fmt: skip
    data = _get(h, "/categories/reassign")
    assert data["groups"] == [
        {"category_id": category, "movements": 0, "rules": 1, "planned_items": 1}
    ]
    assert data["items"] == []


# --------------------------------------------------------------------------- reports and selector


def test_the_totals_of_the_reports_do_not_change(ingress: Harness) -> None:
    """Criterion 2.c, for each answer: 3 movements of 20.00 in the category, 60.00 always."""
    h = ingress
    _account, category, _pending = _book(h)
    query = ReportQuery(period="year", ref="2025")

    def totals() -> tuple[Any, ...]:
        breakdown = h.services.reports.breakdown(ACTOR, query)
        month = h.services.cashflow.month(date(2025, 3, 1), ACTOR)
        return (
            {r["category_id"]: r["value"] for r in breakdown["expense"]["rows"]},
            breakdown["savings"],
            h.services.reports.category(ACTOR, category, query)["total"],
            (month.stats.expense, month.stats.savings),
        )

    assert totals()[0][category] == totals()[2] == "60.00"
    before = totals()
    child = _child(h, category)  # decided later
    assert totals() == before
    post(h, "admin", f"/categories/{child}/archive", {})
    _child(h, category, "Otra inventada", existing="new")
    assert totals() == before


def test_the_data_of_the_selector(ingress: Harness) -> None:
    h = ingress
    _account, category, _pending = _book(h)
    with h.services.factory.begin() as s:  # two within the last twelve months, one before
        ids = s.scalars(select(m.Movement.id).where(m.Movement.category_id == category)).all()
        today = h.services.today()
        s.execute(update(m.Movement).values(trade_date=date(2020, 1, 1)))
        s.execute(update(m.Movement).where(m.Movement.id.in_(ids[:2])).values(trade_date=today))
    old = _created(h, "/categories", {"name": "Antigua inventada", "kind": "expense"})
    post(h, "admin", f"/categories/{old}/archive", {})
    for path in ("/movements", "/movements/review", "/interest/list", "/forecast/items"):
        lookups = _get(h, path)["lookups"]
        found = {c["id"]: c for c in lookups["categories"]}
        assert found[category] == {
            "id": category, "parent_id": None, "kind": "expense", "name": "Compras",
            "full_name": "Compras", "archived": False, "assignable": True, "recent_uses": 2,
            "system_key": "expense.shopping",
        }  # fmt: skip
        assert found[_seed(h, "expense.taxes")]["assignable"] is False
        assert found[_seed(h, "expense.taxes.taxes")]["assignable"] is True
        assert old not in found
        assert [c["id"] for c in lookups["archived_categories"]] == [old]
        assert lookups["archived_categories"][0]["assignable"] is False
    tree = {c["id"]: c for c in _tree(h)["categories"]}
    assert (tree[category]["recent_uses"], tree[category]["assignable"]) == (2, True)
