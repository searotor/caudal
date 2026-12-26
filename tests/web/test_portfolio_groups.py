"""Portfolio: groups by securities account and the state of the price source (0.1.0.dev10)."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from typing import Any

from app.api.routes.masters import price_state
from app.db.models import Pricing
from tests.integration.conftest import baseline, phase4_demo  # noqa: F401 - fixtures
from tests.web.test_pages_core import _get, demo  # noqa: F401 - fixture

JSON = {"Accept": "application/json"}


def _src(**kw: Any) -> Any:
    base = {"enabled": True, "confirmed_at": "x", "consecutive_failures": 0, "last_ok_on": None}
    return SimpleNamespace(**(base | kw))


def test_price_state() -> None:
    ok = _src(last_ok_on=date(2026, 1, 2))
    assert price_state(Pricing.MANUAL, [ok]) == "manual"
    assert price_state(Pricing.AUTO, []) == "none"
    assert price_state(Pricing.AUTO, [_src(enabled=False)]) == "none"
    assert price_state(Pricing.AUTO, [_src()]) == "pending"  # never answered
    assert price_state(Pricing.AUTO, [_src(confirmed_at=None)]) == "pending"
    assert price_state(Pricing.AUTO, [_src(consecutive_failures=2)]) == "failing"
    assert price_state(Pricing.AUTO, [_src(consecutive_failures=2), ok]) == "ok"


def test_groups_by_account_and_without_account(demo: Any) -> None:  # noqa: F811
    r = demo.call(
        "admin",
        "POST",
        "/instruments",
        json_body={
            "name": "Invented watched fund",
            "isin": "QZ0000000017",
            "kind": "fund",
            "asset_class": "equity",
            "currency": "EUR",
            "pricing": "auto",
            "watch": True,
        },
        headers=JSON,
    )
    assert r.status_code in (200, 201), r.text
    data = demo.call("viewer", "GET", "/instruments", headers=JSON).json()
    assert data["view"] == "accounts" and data["figures"]
    assert data["groups"], "the demo holds positions"
    for g in data["groups"]:
        total = sum(float(row["value_base"]) for row in g["rows"])
        assert abs(total - float(g["total_base"])) < 0.01
    assert "Invented watched fund" in [i["name"] for i in data["no_account"]]
    assert sum(data["price_counts"].values()) == len(data["instruments"])
    none = demo.call("viewer", "GET", "/instruments?price=none", headers=JSON).json()
    assert all(i["price_state"] == "none" for i in none["instruments"])
    assert len(none["instruments"]) == data["price_counts"]["none"]
    page = _get(demo, "viewer", "/instruments").text
    assert 'id="price-filter"' in page and "portfolio-group" in page
    flat = _get(demo, "viewer", "/instruments?view=list").text
    assert "portfolio-group" not in flat
    assert demo.call("viewer", "GET", "/instruments?price=bad", headers=JSON).status_code == 400
