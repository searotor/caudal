"""«Accept all the units Caudal calculates» (1.0.0rc6). Invented data only."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from app.auth.modes import Mode
from app.db import models as m
from tests.api.conftest import Harness, build_harness
from tests.api.test_checks_and_attention import book, page
from tests.api.test_loan_previews import JSON, get, post


@pytest.fixture(params=[Mode.STANDALONE, Mode.INGRESS])
def h(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Harness]:
    harness = build_harness(tmp_path / "data", request.param)
    yield harness
    harness.services.engine.dispose()


def _fund(h: Harness, account: int, code: str, units: str) -> int:
    fund = post(
        h,
        "/instruments",
        {"name": f"Invented {code}", "other_code": code, "kind": "fund", "asset_class": "equity",
         "currency": "EUR"},
        status=201,
    )["id"]  # fmt: skip
    post(
        h,
        "/movements",
        {"account_id": account, "type": "buy", "instrument_id": fund, "units": units, "price": "10",
         "trade_date": (h.services.today() - timedelta(days=30)).isoformat(),
         "amount": "-50", "currency": "EUR"},
        status=201,
    )  # fmt: skip
    return int(fund)


def _book(h: Harness) -> tuple[int, int, int, int]:
    """A portfolio with two funds (10 and 3.12345678 units) and another one with its own."""
    ids = book(h)
    second = _fund(h, ids["broker"], "INV2", "3.12345678")
    institution = get(h, f"/accounts/{ids['broker']}")["institution_id"]
    other = post(
        h,
        "/accounts",
        {"institution_id": institution, "name": "Pension", "type": "pension_plan",
         "currency": "EUR"},
        status=201,
    )["id"]  # fmt: skip
    _fund(h, other, "INV3", "7")
    return ids["broker"], ids["fund"], second, int(other)


def _body(h: Harness, account: int, typed: dict[int, str] | None = None) -> dict[str, Any]:
    """What the page sends: the units on screen and what was typed."""
    figures = get(h, f"/accounts/{account}/check")["figures"]
    return {
        "as_of": h.services.today().isoformat(),
        "shown": {f"i{p['instrument_id']}": p["shown"] for p in figures["positions"]},
        "units": {f"i{i}": v for i, v in (typed or {}).items()},
    }


def _lines(h: Harness) -> dict[tuple[int, int | None], tuple[Decimal | None, bool]]:
    with h.services.factory() as s:
        rows = s.execute(
            select(m.PositionSnapshot.account_id, m.DeclaredPosition).join(
                m.DeclaredPosition, m.DeclaredPosition.snapshot_id == m.PositionSnapshot.id
            )
        ).all()
        return {
            (account, line.instrument_id): (
                line.value if line.instrument_id is None else line.units,
                line.accepted_bulk,
            )
            for account, line in rows
        }


def test_one_call_accepts_the_units_of_that_account_only(h: Harness) -> None:
    broker, first, second, _other = _book(h)
    done = post(h, f"/accounts/{broker}/check/accept", _body(h, broker))
    assert (done["accepted"], done["kept"]) == (2, 0)
    assert _lines(h) == {
        (broker, first): (Decimal(10), True),
        (broker, second): (Decimal("3.12345678"), True),
    }
    check = get(h, f"/accounts/{broker}")["check"]
    assert (check["status"], check["accepted_bulk"], check["manual"]) == ("ok", 2, True)
    assert check["as_of"] == h.services.today().isoformat()
    detail = page(h, f"/reconciliation/{done['id']}")
    assert 'id="recon-bulk"' in detail and detail.count("badge-info") == 2
    with h.services.factory() as s:
        (row,) = s.scalars(
            select(m.AuditLog).where(m.AuditLog.action == "reconciliation.accept")
        ).all()
        assert row.object_id == done["id"] and '"accepted"' in str(row.detail)


def test_typed_figures_stay_as_typed(h: Harness) -> None:
    broker, first, second, _other = _book(h)
    done = post(h, f"/accounts/{broker}/check/accept", _body(h, broker, {first: "9"}))
    assert (done["accepted"], done["kept"]) == (1, 1)
    assert _lines(h)[broker, first] == (Decimal(9), False)
    assert _lines(h)[broker, second] == (Decimal("3.12345678"), True)
    assert get(h, f"/reconciliation/{done['id']}")["typed_off"] == 1
    # saved earlier the same day, the field now empty: still the user's figure
    again = post(h, f"/accounts/{broker}/check/accept", _body(h, broker))
    assert (again["id"], again["accepted"], again["kept"]) == (done["id"], 1, 1)
    assert _lines(h)[broker, first] == (Decimal(9), False)
    # typing anew corrects it
    third = post(h, f"/accounts/{broker}/check/accept", _body(h, broker, {first: "10"}))
    assert (third["accepted"], third["kept"]) == (1, 0)
    assert _lines(h)[broker, first] == (Decimal(10), False)
    # and a normal save types every figure
    post(h, f"/accounts/{broker}/check",
         {"as_of": h.services.today().isoformat(), "units": {f"i{first}": "10"}})  # fmt: skip
    assert _lines(h) == {(broker, first): (Decimal(10), False)}


def test_cash_is_never_filled_in_and_a_typed_balance_survives(h: Harness) -> None:
    broker, _first, _second, _other = _book(h)
    institution = get(h, f"/accounts/{broker}")["institution_id"]
    account = post(
        h,
        "/accounts",
        {"institution_id": institution, "name": "Wallet", "type": "brokerage", "currency": "EUR",
         "cash_tracking": True},
        status=201,
    )["id"]  # fmt: skip
    fund = _fund(h, account, "INV4", "2")
    post(h, f"/accounts/{account}/check/accept", _body(h, account))
    assert (account, None) not in _lines(h)
    post(h, f"/accounts/{account}/check/accept", {**_body(h, account), "cash": "5.00"})
    post(h, f"/accounts/{account}/check/accept", _body(h, account))
    assert _lines(h) == {(account, None): (Decimal(5), False), (account, fund): (Decimal(2), True)}


def test_figures_that_were_not_on_screen_are_not_accepted(h: Harness) -> None:
    broker, first, _second, _other = _book(h)
    path = f"/accounts/{broker}/check/accept"
    today = h.services.today()
    body = _body(h, broker)
    stale = {**body, "shown": {**body["shown"], f"i{first}": "11"}}
    before = {**body, "as_of": (today - timedelta(days=60)).isoformat()}  # before the purchases
    for bad in (
        stale,
        before,
        {**body, "shown": {}},
        {**body, "as_of": (today + timedelta(days=1)).isoformat()},
        {**body, "units": {"i999999": "1"}},
        {**body, "units": {f"i{first}": "-1"}},
        {**body, "shown": {"x": "1"}},
        {"as_of": today.isoformat()},
    ):
        response = h.call("admin", "POST", path, json_body=bad, headers=dict(JSON))
        assert response.status_code == 400, (bad, response.text)
    assert _lines(h) == {}


def test_only_an_administrator_accepts_and_with_csrf(h: Harness) -> None:
    broker, *_ = _book(h)
    path = f"/accounts/{broker}/check/accept"
    body = _body(h, broker)
    for who in ("viewer", "guest"):
        assert h.call(who, "POST", path, json_body=body).status_code == 403
    assert h.call("admin", "POST", path, json_body=body, csrf=False).status_code == 403
    assert 'data-action="check-accept"' not in page(h, f"/accounts/{broker}/check", "viewer")
    assert _lines(h) == {}


def test_the_page_says_bank_or_broker_only_for_securities(h: Harness) -> None:
    broker, *_ = _book(h)
    cash = next(a["id"] for a in get(h, "/accounts")["accounts"] if a["name"] == "Daily")
    portfolio, money = page(h, f"/accounts/{broker}/check"), page(h, f"/accounts/{cash}/check")
    wide = ("Compare with your bank or broker", "Comparar con tu banco o broker")
    assert any(t in portfolio for t in wide) and "broker" not in money
    assert any(t in money for t in ("Compare with your bank", "Comparar con tu banco"))
    assert portfolio.count('class="check-figure"') == 3  # two funds and its own cash
    assert 'data-computed="3.12345678"' in portfolio
    assert money.count('class="check-figure"') == 1
    assert 'data-action="check-accept"' in portfolio and 'data-action="check-accept"' not in money


def test_units_that_move_while_accepting_write_nothing(
    h: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    # An import that commits between the check of the figures on screen and the write must not
    # leave units marked «accepted» that Caudal no longer computes (they are checked again once
    # the write holds the lock).
    from app.wealth.bank_check import BankCheck

    broker, first, _second, _other = _book(h)
    body = _body(h, broker)
    real = BankCheck._positions
    calls = {"n": 0}

    def moving(self: BankCheck, account_id: int, as_of: Any) -> list[dict[str, Any]]:
        calls["n"] += 1
        positions = real(self, account_id, as_of)
        if calls["n"] > 1:
            return [
                {**p, "units": Decimal(p["units"]) + 1} if p["instrument_id"] == first else p
                for p in positions
            ]
        return positions

    monkeypatch.setattr(BankCheck, "_positions", moving)
    response = h.call(
        "admin", "POST", f"/accounts/{broker}/check/accept", json_body=body, headers=dict(JSON)
    )
    assert response.status_code == 400 and "E_CHECK_CHANGED" in response.text
    assert calls["n"] == 2
    assert _lines(h) == {}
