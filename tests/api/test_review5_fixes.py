"""Phase 5 reviewer findings: I2 uncategorized, I3 liquidity, I8 holder archive, m1, m2, m3, m5."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest

from app.core.calc.cashflow import add_months, month_start
from app.core.types import MovementType
from app.db import models as m
from tests.api.conftest import Harness, ha_headers

JSON = {"Accept": "application/json"}
HTML = {"Accept": "text/html,application/xhtml+xml"}


def _movement(
    account_id: int, kind: MovementType, day: date, amount: str, seq: int, **kw: Any
) -> m.Movement:
    return m.Movement(
        account_id=account_id, type=kind, trade_date=day, seq=seq, amount=Decimal(amount),
        currency="EUR", origin=m.MovementOrigin.MANUAL, **kw,
    )  # fmt: skip


@pytest.fixture
def ledger(harness: Harness) -> dict[str, int]:
    last_month = add_months(month_start(datetime.now(UTC).date()), -1).replace(day=10)
    with harness.services.factory.begin() as s:
        inst = m.Institution(name="Bank")
        s.add(inst)
        s.flush()

        def account(name: str, kind: m.AccountType, track: bool) -> m.Account:
            row = m.Account(
                institution_id=inst.id, name=name, type=kind, currency="EUR",
                cash_tracking=True, counts_as_liquidity=True, track_cashflow=track,
            )  # fmt: skip
            s.add(row)
            s.flush()
            return row

        cur = account("Current", m.AccountType.CURRENT, True)
        other = account("Other", m.AccountType.BROKERAGE, False)
        fund = m.Instrument(
            isin="QZ0000000042", name="Fund", kind="fund", asset_class="equity", currency="EUR"
        )
        s.add(fund)
        s.flush()
        rows = [
            _movement(cur.id, MovementType.WITHDRAWAL, last_month, "-10", 0),
            _movement(cur.id, MovementType.CONTRIBUTION, last_month, "20", 1),
            _movement(cur.id, MovementType.TRANSFER_OUT, last_month, "-5", 2),
            _movement(cur.id, MovementType.FEE, last_month, "-1", 3, instrument_id=fund.id),
            _movement(other.id, MovementType.WITHDRAWAL, last_month, "-7", 4),
        ]
        s.add_all(rows)
        s.flush()
        return {
            "cur": cur.id,
            "withdrawal": rows[0].id,
            "contribution": rows[1].id,
            "transfer": rows[2].id,
            "fee_instrument": rows[3].id,
            "untracked": rows[4].id,
        }


# ----------------------------------------------------------------------------- I2


def test_uncategorized_is_one_definition_for_the_filter_the_flag_and_the_warning(
    harness: Harness, ledger: dict[str, int]
) -> None:
    listing = harness.call("viewer", "GET", "/movements", headers=JSON).json()
    flags = {i["id"]: i["categorizable"] for i in listing["items"]}
    assert flags == {
        ledger["withdrawal"]: True,
        ledger["contribution"]: True,
        ledger["transfer"]: False,
        ledger["fee_instrument"]: False,
        ledger["untracked"]: False,
    }
    filtered = harness.call("viewer", "GET", "/movements?uncategorized=true", headers=JSON).json()
    assert {i["id"] for i in filtered["items"]} == {ledger["withdrawal"], ledger["contribution"]}
    assert filtered["total"] == 2
    harness.services.summary.invalidate()  # the rows were written behind the API
    summary = harness.call("viewer", "GET", "/", headers=JSON).json()
    assert summary["warnings"]["uncategorized_last_month"] == 2


# ----------------------------------------------------------------------------- I3


def test_liquidity_uses_the_horizon_setting(harness: Harness) -> None:
    with harness.services.factory.begin() as s:
        s.merge(m.Setting(key="liquidity_horizon_months", value="3"))
        s.add(
            m.PlannedItem(
                direction=m.PlannedDirection.EXPENSE, name="Rent", amount=Decimal("100"),
                currency="EUR", first_due=date(2000, 1, 1), recurrence=m.Recurrence.MONTHLY,
                tracked_from=date(2000, 1, 1), active=True,
            )
        )  # fmt: skip
    harness.services.summary.invalidate()
    data = harness.call("viewer", "GET", "/forecast/scenarios.json", headers=JSON).json()
    assert data["horizon_months"] == 3 and len(data["points"]) == 3
    summary = harness.call("viewer", "GET", "/", headers=JSON).json()
    assert Decimal(data["liquidity"]) == Decimal(summary["liquidity"])
    assert Decimal(data["planned_expenses_horizon"]) == Decimal(summary["planned_expenses_horizon"])
    assert Decimal(data["coverage"]) == Decimal(summary["coverage"])
    with harness.services.factory.begin() as s:
        s.merge(m.Setting(key="liquidity_horizon_months", value="24"))
    harness.services.summary.invalidate()
    data = harness.call("viewer", "GET", "/forecast/scenarios.json", headers=JSON).json()
    assert len(data["points"]) == 24
    assert harness.call("guest", "GET", "/forecast/scenarios.json", headers=JSON).status_code == 403
    assert harness.call("anon", "GET", "/forecast/scenarios.json", headers=JSON).status_code in {
        401,
        403,
    }


# ----------------------------------------------------------------------------- I8


def test_archiving_a_holder_retires_its_sensor(harness: Harness) -> None:
    retired: list[str] = []

    class Stub:
        def remove_holder(self, slug: str) -> None:
            retired.append(slug)

    harness.services.mqtt = Stub()  # type: ignore[assignment]
    created = harness.call(
        "admin", "POST", "/holders", json_body={"display_name": "Zoe"}, headers=JSON
    )
    hid = created.json()["id"]
    renamed = harness.call(
        "admin", "POST", f"/holders/{hid}", json_body={"display_name": "Zoe 2"}, headers=JSON
    )
    assert renamed.status_code == 200 and retired == []
    r = harness.call("admin", "POST", f"/holders/{hid}", json_body={"archived": True}, headers=JSON)
    assert r.status_code == 200 and retired == ["zoe"]
    denied = harness.call(
        "viewer", "POST", f"/holders/{hid}", json_body={"archived": True}, headers=JSON
    )
    assert denied.status_code == 403 and retired == ["zoe"]


# ----------------------------------------------------------------------------- m1


def test_non_ascii_digits_in_a_chart_reference_are_a_clean_404(harness: Harness) -> None:
    r = harness.call("viewer", "GET", "/charts/account/\u0663/series.json", headers=JSON)
    assert r.status_code == 404


# ----------------------------------------------------------------------------- m2


def test_the_old_planned_expense_urls_redirect_for_good(harness: Harness) -> None:
    client = harness.clients["viewer"]
    headers = dict(HTML)
    prefix = ""
    if harness.mode.value == "ingress":
        headers.update(ha_headers("viewer"))
        prefix = headers["X-Ingress-Path"]
    for old, new in (
        ("/planned-expenses", "/forecast/items"),
        ("/planned-expenses/7", "/forecast/items#planned-7"),
        ("/liquidity", "/forecast"),
    ):
        r = client.get(old, headers=headers, follow_redirects=False)
        assert r.status_code == 308, old
        assert r.headers["location"] == prefix + new
        assert harness.call("guest", "GET", old, headers=JSON).status_code == 403
    for gone in ("/planned-expenses", "/planned-expenses/7"):
        assert harness.call("admin", "POST", gone, headers=JSON).status_code == 404


# ----------------------------------------------------------------------------- m3


def test_browser_errors_render_the_html_page_and_the_rest_stay_json(harness: Harness) -> None:
    missing = harness.call("viewer", "GET", "/holders/999999", headers=HTML)
    assert missing.status_code == 404
    assert missing.headers["content-type"].startswith("text/html")
    assert "E_NOT_FOUND" in missing.text
    bad = harness.call("viewer", "GET", "/movements?page=0", headers=HTML)
    assert bad.status_code == 400 and bad.headers["content-type"].startswith("text/html")
    assert "E_VALIDATION" in bad.text
    for headers in (JSON, {**HTML, "HX-Request": "true"}):
        r = harness.call("viewer", "GET", "/holders/999999", headers=headers)
        assert r.status_code == 404 and r.json()["error"] == "E_NOT_FOUND"


def test_the_guest_gets_the_same_403_page_for_existing_and_missing_ids(harness: Harness) -> None:
    with harness.services.factory.begin() as s:
        holder = m.Holder(display_name="Ana", sensor_slug="ana")
        s.add(holder)
        s.flush()
        existing = holder.id
    one = harness.call("guest", "GET", f"/holders/{existing}", headers=HTML)
    two = harness.call("guest", "GET", "/holders/999999", headers=HTML)
    assert one.status_code == two.status_code == 403
    assert "<code>E_FORBIDDEN</code>" in one.text and "<code>E_FORBIDDEN</code>" in two.text
    assert "<code>E_NOT_FOUND</code>" not in two.text and "Ana" not in one.text
    assert one.headers["content-type"] == two.headers["content-type"]


# ----------------------------------------------------------------------------- m5


def test_json_numbers_are_decimals_never_floats(harness: Harness) -> None:
    body = (
        '{"direction":"expense","name":"Gym","amount":0.1,"currency":"EUR","first_due":"2030-01-01",'
        '"recurrence":"monthly"}'
    )
    headers = {**JSON, "Content-Type": "application/json"}
    r = harness.call("admin", "POST", "/forecast/items", data=body, headers=headers)
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    with harness.services.factory() as s:
        row = s.get(m.PlannedItem, pid)
        assert row is not None and row.amount == Decimal("0.1")
    for bad in (
        '{"name":"x","amount":NaN}',
        '{"name":"x","amount":Infinity}',
        '{"amount":1e999999}',
    ):
        r = harness.call("admin", "POST", "/forecast/items", data=bad, headers=headers)
        assert r.status_code == 400


# ----------------------------------------------------------------------------- frontend data


def test_pages_carry_the_currency_and_the_search_providers(harness: Harness) -> None:
    with harness.services.factory.begin() as s:
        inst = m.Institution(name="Bank")
        s.add(inst)
        fund = m.Instrument(
            isin="QZ0000000042", name="Fund", kind="fund", asset_class="equity", currency="EUR"
        )
        s.add(fund)
        s.flush()
        iid = fund.id
    accounts = harness.call("viewer", "GET", "/accounts", headers=JSON).json()
    assert accounts["currency"] == "EUR"
    projection = harness.call("viewer", "GET", "/cashflow/projection", headers=JSON).json()
    assert projection["currency"] == "EUR"
    expected = [{"id": "eodhd", "name": "EODHD"}, {"id": "yahoo", "name": "Yahoo Finance"}]
    for path in (f"/prices/{iid}", f"/instruments/{iid}"):
        data = harness.call("viewer", "GET", path, headers=JSON).json()
        assert sorted(data["search_providers"], key=lambda p: p["id"]) == expected
        assert harness.call("guest", "GET", path, headers=JSON).status_code == 403
