"""Figures that the server sends and a page shows again: the total of a main category, and what was
saved in a form that is opened to change it. Every name and amount is invented."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import select

from app.db import models as m
from tests.e2e.conftest import Server, Watch

pytestmark = [pytest.mark.slow, pytest.mark.e2e]
MONTH = "2025-12"
_ROWS = """() => [...document.querySelectorAll('#category-rows tr')].map(
  (r) => [r.className, ...[...r.cells].map((c) => c.textContent.trim())])"""


def _number(text: str) -> Decimal:
    return Decimal(
        text.split("\u00a0")[0].replace(".", "").replace(",", ".").replace("\u2212", "-")
    )


def test_a_main_category_counts_its_subcategories_once(
    admin_page: Any, server: Server, watch: Watch
) -> None:
    with server.harness.services.factory() as session:
        rent = session.scalar(
            select(m.Category.id).where(m.Category.system_key == "expense.housing.rent_mortgage")
        )
    body = {"account_id": 1, "trade_date": f"{MONTH}-10", "amount": "-500", "currency": "EUR",
            "type": "withdrawal", "description": "Quillfeather rent"}  # fmt: skip
    added = server.harness.call("admin", "POST", "/movements", json_body=body)
    assert added.status_code == 201, added.text
    path = f"/movements/{added.json()['id']}/category"
    r = server.harness.call("admin", "POST", path, json_body={"category_id": rent})
    assert r.status_code == 200, r.text
    got = server.harness.call(
        "admin", "GET", f"/cashflow/{MONTH}", headers={"Accept": "application/json"}
    )
    stats = got.json()["stats"]
    page = admin_page
    page.goto(f"/cashflow/{MONTH}")
    page.wait_for_selector("#category-rows .tree-toggle")
    rows = page.evaluate(_ROWS)
    main = sum((_number(r[2]) for r in rows if "tree-child" not in r[0]), Decimal(0))
    children = sum((_number(r[2]) for r in rows if "tree-child" in r[0]), Decimal(0))
    assert children > 0  # the month has expenses in subcategories
    assert main == Decimal(stats["expense"]).quantize(Decimal("0.01"))

    # an archived subcategory stays under its main category, with its name
    path = f"/categories/{rent}/archive"
    r = server.harness.call("admin", "POST", path, json_body={"archived": True})
    assert r.status_code == 200, r.text
    page.reload()
    page.wait_for_selector("#category-rows .tree-toggle")
    after = page.evaluate(_ROWS)
    r = server.harness.call("admin", "POST", path, json_body={"archived": False})
    assert r.status_code == 200, r.text
    assert after == rows
    watch.check()


def test_a_saved_portfolio_can_be_saved_again(
    admin_page: Any, server: Server, watch: Watch
) -> None:
    def post(path: str, body: dict[str, Any]) -> dict[str, Any]:
        r = server.harness.call("admin", "POST", path, json_body=body)
        assert r.status_code < 300, r.text
        return dict(r.json())

    page = admin_page
    chosen = post("/portfolios", {"name": "Stored figures"})["id"]
    page.goto(f"/portfolios/{chosen}")
    keys = page.eval_on_selector_all(
        "#positions-form input[type=checkbox]", "e => e.map(x => x.value)"
    )
    two = {k.split(":")[1]: k for k in keys}  # one position of each instrument
    first, second = sorted(two, key=int)[:2]
    post(f"/portfolios/{chosen}/positions", {"positions": [two[first], two[second]]})
    targets = [
        {"instrument_id": int(first), "target_pct": "66.67", "min_buy": "25"},
        {"instrument_id": int(second), "target_pct": "33.33"},
    ]
    post(f"/portfolios/{chosen}/targets", {"targets": targets})
    mix = [
        {"instrument_id": int(first), "weight": "60"},
        {"instrument_id": int(second), "weight": "40"},
    ]
    post("/portfolios/references", {"name": "Stored mix", "kind": "mix", "parts": mix})
    for path in (f"/portfolios/{chosen}", "/portfolios"):
        page.goto(path)
        page.wait_for_load_state("networkidle")
        wrong = page.evaluate(
            "() => [...document.querySelectorAll('main form')].flatMap((f) => ["
            "  ...[...f.elements].filter((e) => e.value && !e.checkValidity())"
            "    .map((e) => e.name + ' = ' + e.value),"
            "  ...[...f.querySelectorAll('[data-pf-part]')].some((e) => e.value)"
            "    && f.querySelector('button[type=submit]').disabled"
            "    ? [f.id + ' is disabled'] : []])"
        )
        assert wrong == [], (path, wrong)
    assert page.locator("[data-pf-part]").evaluate_all("e => e.filter(x => x.value).length") == 2
    watch.check()
