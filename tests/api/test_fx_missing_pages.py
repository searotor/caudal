"""No page answers 500 when an exchange rate is missing (SPEC 5.3). Invented data."""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.auth.modes import Mode
from app.core.types import MovementType as T
from app.db import models as m
from app.db.models import MovementOrigin
from app.mqtt.payloads import state_value
from app.mqtt.sensors import MqttConfig
from app.mqtt.snapshot import build_snapshot
from tests.api.conftest import Harness, build_harness

TODAY = date(2026, 6, 22)
JSON = {"Accept": "application/json"}


@pytest.fixture(scope="module", params=["cash", "instrument"])
def h(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[Harness]:
    tmp: Path = tmp_path_factory.mktemp("fx")
    harness = build_harness(tmp / "data", Mode.INGRESS, app_options={"today": lambda: TODAY})
    with harness.services.factory.begin() as s:
        inst = m.Institution(name="Banco Inventado")
        holder = m.Holder(display_name="Persona Uno", sensor_slug="uno")
        s.add_all([inst, holder])
        s.flush()
        accounts = [
            m.Account(
                institution_id=inst.id,
                name=name,
                type=m.AccountType.BROKERAGE,
                currency="EUR",
                cash_tracking=True,
                counts_as_liquidity=True,
                track_cashflow=True,
            )
            for name in ("Cuenta sana", "Cuenta con dolares")
        ]
        ins = m.Instrument(
            name="Fondo Inventado",
            kind="fund",
            asset_class="equity",
            currency="USD",
            isin="QZ0000000017",
        )
        s.add_all([*accounts, ins])
        s.flush()
        for account in accounts:
            s.add(
                m.AccountHolder(account_id=account.id, holder_id=holder.id, share_pct=Decimal(100))
            )
        rows = [(accounts[0].id, T.CONTRIBUTION, "100", "EUR", None, None)]
        if request.param == "cash":
            rows.append((accounts[1].id, T.CONTRIBUTION, "50", "USD", None, None))
        else:
            rows.append((accounts[1].id, T.BUY, "-50", "USD", ins.id, Decimal(5)))
        for account_id, kind, amount, currency, instrument_id, units in rows:
            s.add(
                m.Movement(
                    account_id=account_id,
                    instrument_id=instrument_id,
                    units=units,
                    type=kind,
                    trade_date=date(2026, 5, 4),
                    amount=Decimal(amount),
                    currency=currency,
                    origin=MovementOrigin.MANUAL,
                )
            )
    # an asset and a loan in USD, through the routes, so the net worth part is covered too
    asset = {
        "name": "Casa inventada",
        "asset_class": "real_estate",
        "subtype": "home",
        "model": "none",
        "currency": "USD",
        "acquired_on": "2026-01-10",
        "acquisition_price": "1000",
    }
    created = harness.call("admin", "POST", "/assets", json_body=asset, headers=JSON)
    assert created.status_code in (200, 201), created.text
    harness.services.summary.invalidate()  # the first accesses cached an empty summary
    yield harness
    harness.services.engine.dispose()


IDS = {"month": "2026-05", "job_id": "x"}


def _get_paths(h: Harness) -> list[str]:
    paths: list[str] = []
    routes = []
    for top in h.app.routes:
        inner = getattr(top, "original_router", None)
        routes.extend(inner.routes if inner is not None else [top])
    for route in routes:
        template = getattr(route, "path", "")
        if "GET" not in (getattr(route, "methods", None) or ()) or "static" in template:
            continue
        if template.startswith("/charts/{"):
            refs = [("account", "1"), ("account", "2"), ("holder", "1"), ("instrument", "1")]
            refs += [("institution", "1"), ("asset_class", "equity")]
            paths += [f"/charts/{kind}/{ref}/series.json" for kind, ref in refs]
            continue
        paths.append(re.sub(r"\{([^}]+)\}", lambda f: IDS.get(f.group(1), "1"), template))
    return [*paths, "/accounts/2", "/export?format=xlsx"]


def test_no_get_page_fails_without_a_rate(h: Harness) -> None:
    paths = _get_paths(h)
    assert {"/", "/accounts", "/accounts/1", "/networth", "/forecast/calendar"} <= set(paths)
    failed = []
    for path in paths:
        for headers in ({}, JSON):
            status = h.call("admin", "GET", path, headers=headers).status_code
            if status >= 500:
                failed.append((path, status))
    assert not failed


def test_the_pages_say_which_currency_and_keep_the_rest(h: Harness) -> None:
    summary = h.call("admin", "GET", "/", headers=JSON).json()
    assert summary["fx_missing"] == ["USD"]
    assert Decimal(summary["net_worth"]) == 100
    assert set(summary["accounts"]) == {"1"}
    assert h.call("admin", "GET", "/accounts", headers=JSON).json()["fx_missing"] == ["USD"]
    broken = h.call("admin", "GET", "/accounts/2", headers=JSON).json()
    assert broken["fx_missing"] == ["USD"] and broken["holdings"] == []
    assert h.call("admin", "GET", "/accounts/1", headers=JSON).json()["fx_missing"] == []
    for path in ("/", "/accounts", "/accounts/2"):
        page = h.call("admin", "GET", path)
        assert page.status_code == 200 and "USD" in page.text and "alert-error" in page.text


def test_the_net_worth_screen_warns(h: Harness) -> None:
    body = h.call("admin", "GET", "/networth", headers=JSON).json()
    assert "E_FX_MISSING" in body["warnings"]


def test_the_money_sensors_are_unknown(h: Harness) -> None:
    snapshot = build_snapshot(h.services.factory, today=lambda: TODAY)
    config = MqttConfig.__new__(MqttConfig)
    object.__setattr__(config, "rounding", None)
    assert state_value("net_worth", snapshot, config) == "unknown"
    assert state_value("net_worth_uno", snapshot, config) == "unknown"


def test_denied_without_a_role(h: Harness) -> None:
    for path in ("/", "/accounts", "/accounts/2"):
        assert h.call("anon", "GET", path, headers=JSON).status_code == 403


def test_the_portfolio_opens_and_keeps_what_it_cannot_value(h: Harness) -> None:
    data = h.call("admin", "GET", "/instruments", headers=JSON).json()
    assert data["fx_error"] is not None and data["fx_error"]["code"] == "E_FX_MISSING"
    names = [i["name"] for i in data["left_out"] + data["no_account"] + data["sold"]]
    for g in data["groups"]:
        names += [r["instrument"]["name"] for r in g["rows"]]
    assert "Fondo Inventado" in names  # never lost, whatever can be valued
    page = h.call("admin", "GET", "/instruments")
    assert page.status_code == 200 and "Fondo Inventado" in page.text
