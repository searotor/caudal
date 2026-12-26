"""The list of pending movements, the category set in the row and «always do this». Invented
data."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from app.api.errors import FORBIDDEN_BODY
from app.db import models as m

from .conftest import Harness
from .test_category_suggestions import _book, _movement, _stored, post

JSON = {"Accept": "application/json"}
HTMX = {"HX-Request": "true"}


def _pending(h: Harness, who: str = "admin", query: str = "") -> dict[str, Any]:
    r = h.call(who, "GET", f"/movements/review{query}", headers=JSON)
    assert r.status_code == 200, r.text
    return dict(r.json())


def _other_category(h: Harness, key: str = "expense.health") -> int:
    with h.services.factory() as s:
        found = s.scalar(select(m.Category.id).where(m.Category.system_key == key))
    assert found is not None
    return found


def test_only_pending_movements_with_the_confidence_filter(harness: Harness) -> None:
    account, category, sure = _book(harness)
    unknown = _movement(harness, account, "FERRETERIA BOREAL 1")
    removed = _movement(harness, account, "BAZAR QUIMERA 9")
    post(harness, "admin", "/movements/category", {"ids": [removed], "category_id": None})

    data = _pending(harness, "viewer")
    assert {i["id"] for i in data["items"]} == {sure, unknown}
    assert (data["pending"], data["confident"], data["total"]) == (2, 1, 2)
    [shown] = _pending(harness, "admin", "?show=confident")["items"]
    assert shown["id"] == sure and shown["suggestion"]["category_id"] == category
    assert shown["suggestion"]["evidence"]["count"] == 3
    assert shown["suggestion"]["evidence"]["amount"] is True
    assert [i["id"] for i in _pending(harness, "admin", "?show=other")["items"]] == [unknown]
    for bad in ("?show=none", "?page=0", "?x=1"):
        assert harness.call("admin", "GET", f"/movements/review{bad}").status_code == 400, bad


def test_the_pages_by_role(harness: Harness) -> None:
    _account, category, pending = _book(harness)
    assign = f"/movements/review/{pending}/category"
    admin = harness.call("admin", "GET", "/movements/review").text
    assert assign in admin and f'<option value="{category}" selected>' in admin
    assert 'name="ids[]"' in admin and "BAZAR QUIMERA 7777" in admin
    viewer = harness.call("viewer", "GET", "/movements/review").text
    assert "BAZAR QUIMERA 7777" in viewer
    assert assign not in viewer and 'name="ids[]"' not in viewer
    partial = harness.call("admin", "GET", "/movements/review", headers=HTMX).text
    assert partial.lstrip().startswith('<div id="review-results"')
    assert harness.call("guest", "GET", "/movements/review").content == FORBIDDEN_BODY
    assert "/movements/review" in harness.call("admin", "GET", "/movements").text


def test_the_category_is_set_in_the_row(harness: Harness) -> None:
    account, category, pending = _book(harness)
    path = f"/movements/review/{pending}/category"
    body = {"category_id": category, "suggested": category}
    for who in ("guest", "viewer"):
        r = post(harness, who, path, body)
        assert r.status_code == 403 and r.content == FORBIDDEN_BODY, who
    assert post(harness, "admin", path, body, csrf=False).status_code == 403
    for bad in ({}, {"category_id": 0}, {"category_id": category, "x": 1}):
        assert post(harness, "admin", path, bad).status_code == 400, bad
    assert _stored(harness, pending) == (None, None, False)

    r = post(harness, "admin", path, body, headers=HTMX)
    assert r.status_code == 200, r.text
    assert r.text.lstrip().startswith('<tr class="review-done">')
    assert f"/movements/review/{pending}/rule" in r.text
    assert _stored(harness, pending) == (category, "manual", True)

    other = _movement(harness, account, "BAZAR QUIMERA 12")
    r = post(
        harness,
        "admin",
        f"/movements/review/{other}/category",
        {"category_id": _other_category(harness), "suggested": category},
        headers=HTMX,
    )
    assert r.status_code == 200
    assert _stored(harness, other) == (_other_category(harness), "manual", False)


def test_always_do_this(harness: Harness) -> None:
    account, category, pending = _book(harness)
    twin = _movement(harness, account, "BAZAR QUIMERA 4242")
    money_in = _movement(harness, account, "BAZAR QUIMERA 1", "20.00")
    kept = _movement(harness, account, "BAZAR QUIMERA PREMIUM 5555")
    health = _other_category(harness)
    r = post(
        harness,
        "admin",
        "/categories/rules",
        {"field": "description", "op": "contains", "value": "premium", "category_id": health},
    )
    assert r.status_code == 201, r.text

    opening = f"/movements/review/{pending}/rule"
    create = "/movements/review/rule"
    rule = {
        "field": "description",
        "op": "starts_with",
        "value": "bazar quimera",
        "sign": "negative",
        "category_id": category,
    }
    for path, body in ((opening, {"category_id": category}), (create, rule)):
        for who in ("guest", "viewer"):
            r = post(harness, who, path, body)
            assert r.status_code == 403 and r.content == FORBIDDEN_BODY, (who, path)
        assert post(harness, "admin", path, body, csrf=False).status_code == 403
        assert post(harness, "admin", path, body | {"x": 1}).status_code == 400

    r = post(harness, "admin", opening, {"category_id": category}, headers=JSON)
    assert r.status_code == 200, r.text
    assert r.json()["rule"] == rule | {"account_id": None}  # the number is left out
    assert r.json()["matches"] == 2  # not the income, not what an earlier rule takes
    panel = post(harness, "admin", opening, {"category_id": category}, headers=HTMX).text
    assert 'value="bazar quimera"' in panel and create in panel
    assert _stored(harness, pending) == (None, None, False)  # counting writes nothing

    r = post(harness, "admin", create, rule)
    assert r.status_code == 200 and r.json()["changed"] == 2, r.text
    for movement in (pending, twin):
        assert _stored(harness, movement) == (category, "rule", False)
    for movement in (money_in, kept):
        assert _stored(harness, movement) == (None, None, False)
    with harness.services.factory() as s:
        row = s.get(m.Movement, pending)
        assert row is not None and row.category_rule_id == r.json()["id"]


def test_a_text_of_numbers_gives_no_rule(harness: Harness) -> None:
    account, category, _pending_id = _book(harness)
    numbers = _movement(harness, account, "123456 789")
    r = post(
        harness,
        "admin",
        f"/movements/review/{numbers}/rule",
        {"category_id": category},
        headers=JSON,
    )
    assert r.status_code >= 400 and r.json()["error"] == "E_RULE_NO_TEXT", r.text


def test_without_htmx_the_row_form_goes_back_to_the_list(harness: Harness) -> None:
    _account, category, pending = _book(harness)
    r = post(
        harness,
        "admin",
        f"/movements/review/{pending}/category",
        {"category_id": category},
    )
    [redirect] = r.history
    assert redirect.status_code == 303
    assert redirect.headers["location"].endswith("/movements/review")
    # the server sees it was the suggested one, whatever the page says
    assert _stored(harness, pending) == (category, "manual", True)
    assert _pending(harness)["items"] == []


def test_the_forms_as_the_page_sends_them(harness: Harness) -> None:
    """URL-encoded, with the CSRF token as a field and empty fields left empty (HTMX)."""
    _account, category, pending = _book(harness)
    token = harness.token("admin")

    def send(path: str, fields: dict[str, str]) -> Any:
        return harness.call("admin", "POST", path, data=fields, csrf=False, headers=HTMX)

    opening = f"/movements/review/{pending}/rule"
    assert send(opening, {"category_id": str(category)}).status_code == 403
    fields = {
        "csrf_token": token,
        "field": "description",
        "op": "contains",
        "value": "quimera",
        "sign": "negative",
        "account_id": "",
        "category_id": str(category),
    }
    panel = send(opening, fields)
    assert panel.status_code == 200 and 'value="quimera"' in panel.text, panel.text
    r = send(
        f"/movements/review/{pending}/category",
        {"csrf_token": token, "category_id": str(category), "suggested": str(category)},
    )
    assert r.status_code == 200 and "review-done" in r.text, r.text
    assert _stored(harness, pending) == (category, "manual", True)
