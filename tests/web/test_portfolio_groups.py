"""Portfolio: groups by securities account and the state of the price source (0.1.0.dev10)."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from typing import Any

from app.db.models import Pricing
from app.prices.state import is_late, price_state
from tests.integration.conftest import baseline, phase4_demo  # noqa: F401 - fixtures
from tests.web.test_pages_core import _get, demo  # noqa: F401 - fixture

JSON = {"Accept": "application/json"}


def _src(**kw: Any) -> Any:
    base = {"enabled": True, "confirmed_at": "x", "consecutive_failures": 0, "last_ok_on": None}
    base |= {"provider": "yahoo"}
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
    # 1.1.2: the provider may be disabled, and an answer may bring nothing but old prices
    other = _src(last_ok_on=date(2026, 1, 2), provider="eodhd")
    own = _src(last_ok_on=date(2026, 1, 2), provider="yahoo")
    assert price_state(Pricing.AUTO, [own], providers={"eodhd"}) == "off"
    assert price_state(Pricing.AUTO, [own, other], providers={"eodhd"}) == "ok"
    assert price_state(Pricing.AUTO, [own], providers={"yahoo"}, late=True) == "late"
    failing = _src(provider="yahoo", consecutive_failures=2)
    assert price_state(Pricing.AUTO, [failing], providers={"yahoo"}, late=True) == "failing"
    # Tuesday 6 January 2026; Friday 2 is two business days before
    assert not is_late(date(2026, 1, 2), date(2026, 1, 6), 2)
    assert is_late(date(2026, 1, 2), date(2026, 1, 6), 1)
    assert not is_late(None, date(2026, 1, 6), 1)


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


def test_a_disabled_provider_is_told_in_the_list_and_in_the_summary(demo: Any) -> None:  # noqa: F811
    """1.1.2: before, the instrument stayed "Up to date" for ever."""
    from sqlalchemy import select

    from app.db import models as m
    from app.prices import settings as cfg

    factory = demo.services.factory
    data = demo.call("viewer", "GET", "/instruments", headers=JSON).json()
    ident = data["groups"][0]["rows"][0]["instrument"]["id"]
    with factory.begin() as s:
        for source in s.scalars(
            select(m.InstrumentPriceSource).where(m.InstrumentPriceSource.instrument_id == ident)
        ):
            s.delete(source)
        s.flush()
        instrument = s.get(m.Instrument, ident)
        instrument.pricing = Pricing.AUTO
        s.add(m.InstrumentPriceSource(
            instrument_id=ident, provider="yahoo", provider_symbol="QZ1.DE",
            priority=1, enabled=True, confirmed_at="2026-01-02T00:00:00Z",
            last_ok_on=date(2026, 1, 2), consecutive_failures=0,
        ))  # fmt: skip
        assert "yahoo" not in cfg.enabled_providers(s)
    demo.services.data_changed()
    off = demo.call("viewer", "GET", "/instruments?view=list&price=off", headers=JSON).json()
    assert [i["id"] for i in off["instruments"]] == [ident]
    assert "Proveedor desactivado" in _get(demo, "viewer", "/instruments?view=list&price=off").text
    assert demo.call("viewer", "GET", "/", headers=JSON).json()["warnings"]["provider_off"] == 1
    assert "su proveedor de precios está desactivado" in _get(demo, "viewer", "/").text
