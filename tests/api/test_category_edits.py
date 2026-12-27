"""Moving, protecting and deleting categories as the screen does it (1.0.1). Invented data."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import select

from app.db import models as m
from app.db.types import utc_now_text

from .conftest import Harness
from .test_category_suggestions import _book, _created, post

JSON = {"Accept": "application/json"}


def _seed(h: Harness, key: str) -> int:
    with h.services.factory() as s:
        found = s.scalar(select(m.Category.id).where(m.Category.system_key == key))
    assert found is not None
    return found


def _tree(h: Harness, query: str = "", who: str = "admin") -> dict[str, Any]:
    r = h.call(who, "GET", f"/categories{query}", headers=JSON)
    assert r.status_code == 200, r.text
    return dict(r.json())


def _one(h: Harness, category: int) -> dict[str, Any]:
    return next(c for c in _tree(h, "?archived=true")["categories"] if c["id"] == category)


def _code(r: Any) -> tuple[int, str]:
    return r.status_code, r.json()["error"]


def test_move_into_another_with_every_field_of_the_form(ingress: Harness) -> None:
    """The form sends the name and the order next to the parent: 1.0.0 refused it always."""
    h = ingress
    parent = _created(h, "/categories", {"name": "Casa inventada", "kind": "expense"})
    child = _created(h, "/categories", {"name": "Otros inventados", "kind": "expense"})
    form = {"name": "Otros inventados", "parent_id": str(parent), "sort_order": "3"}
    r = post(h, "admin", f"/categories/{child}", form)
    assert r.status_code == 200, r.text
    moved = _one(h, child)
    assert (
        moved["parent_id"] == parent and moved["full_name"] == "Casa inventada › Otros inventados"
    )
    r = post(h, "admin", f"/categories/{child}", {**form, "parent_id": ""})
    assert r.status_code == 200, r.text
    assert _one(h, child)["parent_id"] is None
    for bad in ("x", "0", "-1"):
        r = post(h, "admin", f"/categories/{child}", {**form, "parent_id": bad})
        assert r.status_code == 400, bad


def test_the_categories_of_caudal_are_not_archived(ingress: Harness) -> None:
    h = ingress
    for key in (
        "expense.taxes",
        "expense.bank_fees",
        "expense.loan_interest",
        "income.interest",
    ):
        category = _seed(h, key)
        assert _one(h, category)["in_use_by_caudal"] is True, key
        r = post(h, "admin", f"/categories/{category}/archive", {})
        assert _code(r) == (409, "E_CATEGORY_IN_USE_BY_CAUDAL"), key
    taxes = _seed(h, "expense.taxes")
    assert post(h, "admin", f"/categories/{taxes}", {"name": "Tributos"}).status_code == 200
    _created(h, "/categories", {"name": "Tasas", "kind": "expense", "parent_id": taxes})
    # one archived with 1.0.0 is shown to be restored
    with h.services.factory.begin() as s:
        row = s.get(m.Category, _seed(h, "income.interest"))
        assert row is not None
        row.archived_at = utc_now_text()
    page = h.call("admin", "GET", "/categories", headers={"Accept": "text/html"}).text
    interest = _seed(h, "income.interest")
    assert f'data-id="{interest}" data-archived="false"' in page
    assert [c["id"] for c in _tree(h)["archived_in_use"]] == [interest]


def test_the_factory_name_of_a_renamed_category_asks_first(ingress: Harness) -> None:
    h = ingress
    taxes = _seed(h, "expense.taxes")
    assert post(h, "admin", f"/categories/{taxes}", {"name": "Tributos"}).status_code == 200
    new = {"name": "impuestos y tasas", "kind": "expense"}
    assert _code(post(h, "admin", "/categories", new)) == (409, "E_CATEGORY_FACTORY_NAME")
    another = _created(h, "/categories", {**new, "allow_factory_name": True, "allow_similar": True})
    # and the original cannot take its name back while the other one has it
    r = post(h, "admin", f"/categories/{taxes}", {"name": "Impuestos y tasas"})
    assert _code(r) == (409, "E_CATEGORY_NAME_EXISTS")
    assert post(h, "admin", f"/categories/{another}/delete", {}).status_code == 200
    assert (
        post(h, "admin", f"/categories/{taxes}", {"name": "Impuestos y tasas"}).status_code == 200
    )


def test_delete_only_an_own_one_without_uses(ingress: Harness) -> None:
    h = ingress
    account, _category, pending = _book(h)
    own = _created(h, "/categories", {"name": "Creada por error", "kind": "expense"})
    assert h.call("viewer", "POST", f"/categories/{own}/delete", json_body={}).status_code == 403
    food = _seed(h, "expense.food")
    assert _code(post(h, "admin", f"/categories/{food}/delete", {})) == (409, "E_CATEGORY_INITIAL")
    child = _created(h, "/categories", {"name": "Hija", "kind": "expense", "parent_id": own})
    refused = (409, "E_CATEGORY_USED")
    assert _code(post(h, "admin", f"/categories/{own}/delete", {})) == refused
    r = post(h, "admin", "/movements/category", {"ids": [pending], "category_id": child})
    assert r.status_code == 200
    assert _code(post(h, "admin", f"/categories/{child}/delete", {})) == refused
    assert _tree(h)["uses"][str(child)]["movements"] == 1
    assert "uses" not in _tree(h, who="viewer")
    post(h, "admin", "/movements/category", {"ids": [pending], "category_id": None})
    rule = {"field": "description", "op": "contains", "value": "QZX", "category_id": child}
    rid = _created(h, "/categories/rules", rule)
    assert _code(post(h, "admin", f"/categories/{child}/delete", {})) == refused
    post(h, "admin", f"/categories/rules/{rid}/delete", {})
    item = {
        "direction": "expense", "name": "Prevista", "amount": "5", "currency": "EUR",
        "first_due": "2025-01-01", "recurrence": "none", "category_id": child,
    }  # fmt: skip
    planned = _created(h, "/forecast/items", item)
    assert _code(post(h, "admin", f"/categories/{child}/delete", {})) == refused
    post(h, "admin", f"/forecast/items/{planned}/delete", {})
    assert post(h, "admin", f"/categories/{child}/archive", {}).status_code == 200
    for category in (child, own):  # an archived one too
        assert post(h, "admin", f"/categories/{category}/delete", {}).status_code == 200
    assert _code(post(h, "admin", f"/categories/{own}/delete", {})) == (404, "E_CATEGORY_NOT_FOUND")
    # the id is not used again: a saved link or an old proposal must not point to another one
    again = _created(h, "/categories", {"name": "Otra más", "kind": "expense"})
    assert again > max(own, child)
    assert account


@pytest.mark.parametrize(
    "path", ["/movements", "/movements/review", "/forecast/items", "/reports?tab=category"]
)
def test_selectors_show_the_full_name(ingress: Harness, path: str) -> None:
    h = ingress
    _book(h)
    parent = _created(h, "/categories", {"name": "Vivienda inventada", "kind": "expense"})
    _created(h, "/categories", {"name": "Otros", "kind": "expense", "parent_id": parent})
    page = h.call("admin", "GET", path, headers={"Accept": "text/html"}).text
    assert ">Vivienda inventada › Otros</option>" in page, path
