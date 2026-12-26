"""Learned category suggestions over HTTP: who sees them, who accepts them. Invented data."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import select

from app.api.errors import FORBIDDEN_BODY
from app.db import models as m
from app.db.engine import categorisation_generation

from .conftest import Harness


def post(h: Harness, who: str, path: str, body: Any, **kw: Any) -> Any:
    return h.call(who, "POST", path, json_body=body, **kw)


def _created(h: Harness, path: str, body: Any) -> int:
    r = post(h, "admin", path, body)
    assert r.status_code == 201, r.text
    return int(r.json()["id"])


def _movement(h: Harness, account: int, text: str, amount: str = "-20.00") -> int:
    return _created(
        h,
        "/movements",
        {
            "account_id": account,
            "type": "contribution" if not amount.startswith("-") else "withdrawal",
            "trade_date": "2025-03-04",
            "amount": amount,
            "description": text,
        },
    )


def _book(h: Harness) -> tuple[int, int, int]:
    """Three movements of a shop filed by hand and one without category."""
    institution = _created(h, "/institutions", {"name": "Banco Inventado"})
    account = _created(
        h,
        "/accounts",
        {
            "institution_id": institution,
            "name": "Cuenta de prueba",
            "type": "current",
            "currency": "EUR",
        },
    )
    with h.services.factory() as s:
        category = s.scalar(
            select(m.Category.id).where(m.Category.system_key == "expense.shopping")
        )
    assert category is not None
    ids = [_movement(h, account, f"BAZAR QUIMERA {i}00{i}") for i in range(3)]
    r = post(h, "admin", "/movements/category", {"ids": ids, "category_id": category})
    assert r.status_code == 200, r.text
    return account, category, _movement(h, account, "BAZAR QUIMERA 7777")


def _listed(h: Harness, who: str, movement: int) -> dict[str, Any]:
    r = h.call(who, "GET", "/movements", headers={"Accept": "application/json"})
    assert r.status_code == 200
    return next(i for i in r.json()["items"] if i["id"] == movement)


def _stored(h: Harness, movement: int) -> tuple[int | None, str | None, bool]:
    with h.services.factory() as s:
        row = s.get(m.Movement, movement)
        assert row is not None
        source = None if row.category_source is None else row.category_source.value
        return row.category_id, source, row.category_suggested


def test_viewer_sees_admin_accepts_guest_and_csrf_are_refused(harness: Harness) -> None:
    _account, category, pending = _book(harness)
    for who in ("admin", "viewer"):
        shown = _listed(harness, who, pending)["suggestion"]
        assert shown["category_id"] == category and shown["percent"] >= 60
    page = harness.call("viewer", "GET", "/movements").text
    assert "BAZAR" in page and f"{pending}:{category}" not in page  # no accept controls
    assert f"{pending}:{category}" in harness.call("admin", "GET", "/movements").text

    assert harness.call("guest", "GET", "/movements").content == FORBIDDEN_BODY
    pick = {"picks": [f"{pending}:{category}"]}
    for path, body in (
        ("/movements/suggestions/accept", pick),
        ("/movements/suggestions/accept-all", {}),
    ):
        for who in ("guest", "viewer"):
            r = post(harness, who, path, body)
            assert r.status_code == 403 and r.content == FORBIDDEN_BODY, (who, path)
        assert post(harness, "admin", path, body, csrf=False).status_code == 403
    assert _stored(harness, pending) == (None, None, False)

    r = post(harness, "admin", "/movements/suggestions/accept", pick)
    assert r.status_code == 200 and r.json()["changed"] == 1, r.text
    assert _stored(harness, pending) == (category, "manual", True)
    assert _listed(harness, "viewer", pending)["suggestion"] is None
    with harness.services.factory() as s:
        audit = s.scalars(select(m.AuditLog).where(m.AuditLog.action == "movement.update"))
        assert any("category_suggested" in str(a.detail) for a in audit)

    # confirming it by hand makes it an ordinary manual category
    post(harness, "admin", "/movements/category", {"ids": [pending], "category_id": category})
    assert _stored(harness, pending) == (category, "manual", False)


def test_stale_or_invalid_picks_change_nothing(harness: Harness) -> None:
    _account, category, pending = _book(harness)
    path = "/movements/suggestions/accept"
    r = post(harness, "admin", path, {"picks": [f"{pending}:{category + 1}"]})
    assert r.status_code == 409 and r.json()["error"] == "E_SUGGESTION_STALE"
    for body in ({}, {"picks": []}, {"picks": ["1;2"]}, {"picks": ["1:2"], "x": 1}):
        assert post(harness, "admin", path, body).status_code == 400, body
    assert post(harness, "admin", path + "-all", {"x": 1}).status_code == 400
    assert _stored(harness, pending) == (None, None, False)


def test_accept_all_only_takes_the_confident_ones(harness: Harness) -> None:
    account, category, pending = _book(harness)
    unknown = _movement(harness, account, "FERRETERIA BOREAL 1")
    money_in = _movement(harness, account, "BAZAR QUIMERA 8", "20.00")
    removed = _movement(harness, account, "BAZAR QUIMERA 9")
    post(harness, "admin", "/movements/category", {"ids": [removed], "category_id": None})
    data = harness.call("admin", "GET", "/movements", headers={"Accept": "application/json"}).json()
    assert data["suggestions"] == {"total": 1, "confident": 1}
    r = post(harness, "admin", "/movements/suggestions/accept-all", {})
    assert r.status_code == 200 and r.json()["changed"] == 1
    assert _stored(harness, pending) == (category, "manual", True)
    for untouched in (unknown, money_in):
        assert _stored(harness, untouched) == (None, None, False)
    assert _stored(harness, removed) == (None, "manual", False)


def test_a_matching_rule_keeps_priority(harness: Harness) -> None:
    _account, _category, pending = _book(harness)
    with harness.services.factory() as s:
        other = s.scalar(select(m.Category.id).where(m.Category.system_key == "expense.health"))
    r = post(
        harness,
        "admin",
        "/categories/rules",
        {"field": "description", "op": "contains", "value": "quimera", "category_id": other},
    )
    assert r.status_code == 201, r.text
    assert _listed(harness, "admin", pending)["suggestion"] is None


def test_the_setting_turns_suggestions_off(harness: Harness) -> None:
    _account, category, pending = _book(harness)
    r = post(harness, "admin", "/settings", {"category_suggestions": "false"})
    assert r.status_code == 200, r.text
    assert _listed(harness, "admin", pending)["suggestion"] is None
    r = post(
        harness, "admin", "/movements/suggestions/accept", {"picks": [f"{pending}:{category}"]}
    )
    assert r.status_code == 409 and r.json()["error"] == "E_SUGGESTIONS_OFF"
    r = post(harness, "admin", "/movements/suggestions/accept-all", {})
    assert r.status_code == 409
    assert post(harness, "admin", "/settings", {"category_suggestions": "true"}).status_code == 200
    assert _listed(harness, "admin", pending)["suggestion"] is not None


def _months_back(n: int) -> str:
    """The fifth of the month ``n`` months before today."""
    today = datetime.now(UTC).date()
    year, month = divmod(today.year * 12 + today.month - 1 - n, 12)
    return date(year, month + 1, 5).isoformat()


def test_a_recurring_proposal_carries_the_learned_category(harness: Harness) -> None:
    account, category, _pending = _book(harness)
    for n in (1, 2, 3):
        _created(
            harness,
            "/movements",
            {
                "account_id": account,
                "type": "withdrawal",
                "trade_date": _months_back(n),
                "amount": "-31.00",
                "description": f"BAZAR QUIMERA CUOTA {n}555{n}",
            },
        )

    def proposals() -> list[dict[str, Any]]:
        r = harness.call(
            "viewer", "GET", "/forecast/proposals", headers={"Accept": "application/json"}
        )
        assert r.status_code == 200, r.text
        return list(r.json()["proposals"])

    [found] = proposals()
    assert found["category_id"] == category and found["category_percent"] >= 60
    assert found["name"] == "BAZAR QUIMERA CUOTA"
    page = harness.call("viewer", "GET", "/forecast/proposals").text
    assert f"({found['category_percent']} %)" in page  # whatever the language of the page
    listed = harness.call("viewer", "GET", found["href"], headers={"Accept": "application/json"})
    assert listed.json()["total"] == 3

    post(harness, "admin", "/settings", {"category_suggestions": "false"})
    assert proposals()[0]["category_id"] is None
    post(harness, "admin", "/settings", {"category_suggestions": "true"})

    form = {k: found[k] for k in ("direction", "group_kind", "group_key", "rule", "name")} | {
        "amount_kind": found["amount_kind"],
        "amount": found["expected"],
        "currency": found["currency"],
        "first_due": found["first_due"],
        "recurrence": found["recurrence"],
        "category_id": category,
    }
    r = post(harness, "admin", "/forecast/proposals/accept", form)
    assert r.status_code == 201, r.text
    assert proposals() == []
    with harness.services.factory() as s:
        stored = s.scalars(select(m.PlannedItem)).one()
        assert (stored.category_id, stored.counterparty_key) == (category, found["group_key"])


def test_only_writes_that_matter_retrain(harness: Harness) -> None:
    _account, category, pending = _book(harness)
    assert _listed(harness, "admin", pending)["suggestion"] is not None
    before = categorisation_generation()
    # an unrelated setting, and the bookkeeping of sessions and logins, keep the model
    assert post(harness, "admin", "/settings", {"stale_price_days": 6}).status_code == 200
    assert categorisation_generation() == before
    post(harness, "admin", "/movements/category", {"ids": [pending], "category_id": category})
    assert categorisation_generation() > before
    before = categorisation_generation()
    assert post(harness, "admin", "/settings", {"category_suggestions": "false"}).status_code == 200
    assert categorisation_generation() > before
