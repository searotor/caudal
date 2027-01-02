"""Checking a portfolio with the bank, accounts by kind, the pending tray and the optional
opening step (RC2). Invented data only."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from app.api.routes.reconciliation_routes import _UNITS, CheckBody
from app.auth.modes import Mode
from app.db import models as m
from app.wealth.bank_check import is_overdue
from tests.api.conftest import Harness, build_harness
from tests.api.test_loan_previews import JSON, get, post


@pytest.fixture
def h(tmp_path: Path) -> Iterator[Harness]:
    # a fixed day: what the Summary looks at depends on the day of the month
    harness = build_harness(
        tmp_path / "data", Mode.STANDALONE, app_options={"today": lambda: date(2026, 1, 20)}
    )
    yield harness
    harness.services.engine.dispose()


def page(h: Harness, path: str, who: str = "admin") -> str:
    response = h.call(who, "GET", path, headers={"Accept": "text/html"})
    assert response.status_code == 200, (path, response.status_code, response.text[:400])
    return str(response.text)


def book(h: Harness) -> dict[str, int]:
    """A cash account and a portfolio with one fund, bought a while ago."""
    today = h.services.today()
    day = (today - timedelta(days=40)).isoformat()
    bank = post(h, "/institutions", {"name": "Invented Bank"}, status=201)["id"]

    def account(name: str, kind: str) -> int:
        body = {"institution_id": bank, "name": name, "type": kind, "currency": "EUR"}
        return int(post(h, "/accounts", body, status=201)["id"])

    cash = account("Daily", "current")
    broker = account("Index funds", "brokerage")
    fund = post(
        h,
        "/instruments",
        {"name": "Invented fund", "other_code": "INV1", "kind": "fund", "asset_class": "equity",
         "currency": "EUR"},
        status=201,
    )["id"]  # fmt: skip
    post(
        h,
        "/movements",
        {"account_id": cash, "type": "contribution", "trade_date": day, "amount": "500",
         "currency": "EUR", "description": "Invented salary"},
        status=201,
    )  # fmt: skip
    post(
        h,
        "/movements",
        {"account_id": broker, "type": "buy", "instrument_id": fund, "trade_date": day,
         "units": "10", "price": "100", "amount": "-1000", "currency": "EUR"},
        status=201,
    )  # fmt: skip
    return {"cash": cash, "broker": broker, "fund": int(fund)}


def test_accounts_are_split_into_cash_and_securities(h: Harness) -> None:
    ids = book(h)
    (group,) = get(h, "/accounts")["groups"]
    assert [s["kind"] for s in group["sections"]] == ["cash", "securities"]
    assert [[a["id"] for a in s["accounts"]] for s in group["sections"]] == [
        [ids["cash"]],
        [ids["broker"]],
    ]
    assert Decimal(group["sections"][0]["value"]) == Decimal(500)
    institution = get(h, f"/accounts/{ids['cash']}")["institution_id"]
    for path in ("/accounts", f"/institutions/{institution}"):
        text = page(h, path)
        assert "Cash accounts" in text or "Cuentas de efectivo" in text
        assert "Securities accounts" in text or "Cuentas de valores" in text


def test_the_page_of_a_portfolio_shows_the_figures_of_the_portfolios_page(h: Harness) -> None:
    ids = book(h)
    own = get(h, f"/accounts/{ids['broker']}")["totals"]
    all_of_them = get(h, "/instruments")["totals"]
    assert own == all_of_them
    assert Decimal(own["cost"]) == Decimal(1000)
    assert 'id="account-totals"' in page(h, f"/accounts/{ids['broker']}")
    assert get(h, f"/accounts/{ids['cash']}")["totals"] is None


def test_figures_typed_from_the_bank_are_compared_and_recorded(h: Harness) -> None:
    ids = book(h)
    path = f"/accounts/{ids['broker']}/check"
    assert get(h, f"/accounts/{ids['broker']}")["check"]["as_of"] is None
    assert f'name="units.i{ids["fund"]}"' in page(h, path)
    today = h.services.today().isoformat()

    first = post(h, path, {"as_of": today, "units": {f"i{ids['fund']}": "9"}})
    check = get(h, f"/accounts/{ids['broker']}")["check"]
    assert (check["status"], check["units_off"], check["manual"]) == ("diff", 1, True)
    again = post(h, path, {"as_of": today, "units": {f"i{ids['fund']}": "10"}})
    assert again["id"] == first["id"]  # the same day replaces the figures
    check = get(h, f"/accounts/{ids['broker']}")["check"]
    assert (check["status"], check["units_off"], check["overdue"]) == ("ok", 0, False)

    post(h, f"/accounts/{ids['cash']}/check", {"as_of": today, "cash": "512.00"})
    (difference,) = get(h, f"/accounts/{ids['cash']}")["check"]["cash"]
    assert Decimal(difference["amount"]) == Decimal(12)


def test_the_cash_caudal_computes_is_shown_and_compared(h: Harness) -> None:
    ids = book(h)
    path = f"/accounts/{ids['cash']}/check"
    today = h.services.today().isoformat()
    computed = Decimal(get(h, path)["figures"]["cash"])
    assert computed == Decimal(500)
    assert "500" in page(h, path).split('id="f-cash-help"')[1][:200]

    post(h, path, {"as_of": today, "cash": "500.00"})
    check = get(h, f"/accounts/{ids['cash']}")["check"]
    assert (check["status"], check["cash"]) == ("ok", [])
    post(h, path, {"as_of": today, "cash": "480.00"})
    (difference,) = get(h, f"/accounts/{ids['cash']}")["check"]["cash"]
    assert (difference["currency"], Decimal(difference["amount"])) == ("EUR", Decimal(-20))


def test_only_an_administrator_records_and_bad_figures_are_refused(h: Harness) -> None:
    ids = book(h)
    path = f"/accounts/{ids['broker']}/check"
    today = h.services.today()
    body = {"as_of": today.isoformat(), "units": {f"i{ids['fund']}": "10"}}
    assert h.call("viewer", "POST", path, json_body=body).status_code == 403
    assert h.call("viewer", "GET", path).status_code == 200
    assert h.call("guest", "GET", path).status_code == 403
    for bad in (
        {"as_of": today.isoformat()},
        {"as_of": (today + timedelta(days=1)).isoformat(), "units": {f"i{ids['fund']}": "1"}},
        {"as_of": today.isoformat(), "units": {"i999999": "1"}},
        {"as_of": today.isoformat(), "units": {f"i{ids['fund']}": "-1"}},
        {"as_of": today.isoformat(), "cash": "1e9"},
    ):
        response = h.call("admin", "POST", path, json_body=bad, headers=dict(JSON))
        assert response.status_code == 400, (bad, response.text)
    with h.services.factory() as session:
        assert session.query(m.PositionSnapshot).count() == 0


@settings(max_examples=200, deadline=None)
@given(st.text(max_size=60), st.text(max_size=60))
def test_typed_figures_never_break_the_reader(cash: str, units: str) -> None:
    try:
        body = CheckBody(as_of=date(2025, 1, 1), cash=cash, units={"i1": units})
    except ValidationError:
        return
    assert body.cash is not None and Decimal(body.cash).is_finite()
    if _UNITS.fullmatch(units):
        assert Decimal(units) >= 0


def test_internal_review_finds_duplicates_and_keeps_quiet_otherwise(h: Harness) -> None:
    ids = book(h)
    findings = h.call("admin", "GET", f"/accounts/{ids['broker']}/check", headers=dict(JSON))
    counts = {f["code"]: f["count"] for f in findings.json()["findings"]}
    assert counts["negative_units"] == counts["duplicates"] == counts["statement"] == 0
    assert counts["stored_values"] == 0


def test_reminder_is_configurable(h: Harness) -> None:
    assert is_overdue(None, date(2026, 5, 1), 3)
    assert not is_overdue(None, date(2026, 5, 1), 0)
    assert not is_overdue(date(2026, 2, 1), date(2026, 5, 1), 3)
    assert is_overdue(date(2026, 1, 31), date(2026, 5, 1), 3)
    ids = book(h)
    assert get(h, "/")["attention"]["unchecked"] == 1
    post(h, "/settings", {"bank_check_months": "0"})
    assert get(h, "/")["attention"]["unchecked"] == 0
    assert get(h, f"/accounts/{ids['broker']}")["check"]["overdue"] is False


def test_summary_says_what_is_pending_and_which_savings_may_change(h: Harness) -> None:
    book(h)
    attention = get(h, "/")["attention"]
    assert attention["uncategorized"] == 1
    assert attention["months"], "the month of the uncategorised movement"
    text = page(h, "/")
    assert 'id="pending-tray"' in text
    assert "uncategorized=true&amp;from=" in text


def test_the_opening_position_can_be_declared_not_needed(h: Harness) -> None:
    assert get(h, "/welcome")["steps"]["opening"]["skipped"] is False
    assert 'name="opening_step_skipped" value="true"' in page(h, "/welcome")
    post(h, "/settings", {"opening_step_skipped": "true"})
    assert get(h, "/welcome")["steps"]["opening"]["skipped"] is True
    assert 'name="opening_step_skipped" value="false"' in page(h, "/welcome")
