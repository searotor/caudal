"""Securities transfers of several legs (SPEC 6.8) and the previews before saving a loan (10.3)
in a browser, with invented funds and amounts. Each state is also checked with axe."""

from __future__ import annotations

import re
from typing import Any

import pytest

from tests.e2e.conftest import Server, Watch, sign_in, wait_js
from tests.e2e.test_accessibility import VENDOR, _violations

pytestmark = [pytest.mark.slow, pytest.mark.e2e]

PROFILE = """\
schema: 1
name: Invented fund switches
kind: transactions
match:
  headers: ["Trade date", "Operation", "ISIN", "Net amount"]
file: {type: csv, encoding: utf-8, delimiter: ";"}
table: {header: {row: 1}, order: unknown}
columns:
  date: "Trade date"
  type: "Operation"
  isin: "ISIN"
  name: "Fund"
  units: "Units"
  amount: "Net amount"
formats: {date: ["%Y-%m-%d"]}
amount: {mode: by_type}
units: {mode: by_type}
types:
  rules:
    - {equals: "IN", type: transfer_in}
    - {equals: "OUT", type: transfer_out}
"""
ISINS = {  # invented, with valid check digits
    "E": "QZ0000000009", "F": "QZ0000000017", "G": "QZ0000000025", "H": "QZ0000000033",
    "K": "QZ0000000041",
}  # fmt: skip


@pytest.fixture(scope="module")
def funds(server: Server) -> dict[str, Any]:
    """An institution with one fund account, five funds and the profile of the file."""
    from app.db import models as m
    from app.imports.profile import ImportProfile

    profile = ImportProfile.from_yaml(PROFILE)
    with server.harness.services.factory.begin() as session:
        entity = m.Institution(name="Invented Fund House")
        session.add(entity)
        session.flush()
        account = m.Account(
            institution_id=entity.id, name="Switches", type=m.AccountType.FUND_ACCOUNT,
            currency="EUR", cash_tracking=False, counts_as_liquidity=False,
        )  # fmt: skip
        instruments = {
            k: m.Instrument(
                isin=v, name=f"Qz {k} Fund", kind="fund", asset_class="equity", currency="EUR"
            )
            for k, v in ISINS.items()
        }
        row = m.ImportProfile(
            name=profile.name, kind=m.ProfileKind.TRANSACTIONS, schema_version=1,
            yaml=profile.to_yaml(), sha256=profile.sha256(), status=m.ProfileStatus.VERIFIED,
        )  # fmt: skip
        session.add_all([account, row, *instruments.values()])
        session.flush()
        return {
            "account": account.id,
            "profile": row.id,
            **{k: v.id for k, v in instruments.items()},
        }


def _file() -> bytes:
    """SPEC 6.8.14, third variant: one group by the order of the file and one ambiguous leg."""
    rows = (
        ("2025-06-11", "IN", "F", "10", "1000.00"),
        ("2025-06-11", "IN", "G", "10", "500.00"),
        ("2025-06-09", "OUT", "E", "30", "1500.00"),
        ("2025-06-11", "IN", "F", "10", "1000.00"),
        ("2025-06-11", "IN", "H", "10", "492.50"),
        ("2025-06-09", "OUT", "K", "30", "1500.00"),
    )
    lines = ["Trade date;Operation;ISIN;Fund;Units;Net amount"]
    lines += [f"{d};{op};{ISINS[f]};Qz {f} Fund;{u};{a}" for d, op, f, u, a in rows]
    return "\n".join(lines).encode()


def _axe(page: Any, what: str) -> list[str]:
    page.wait_for_load_state("networkidle")
    return [f"{what}: {v}" for v in _violations(page)]


def _signed_in(page: Any, server: Server) -> None:
    page.add_init_script(path=str(VENDOR / "axe.min.js"))
    sign_in(page, server)


@pytest.mark.parametrize("width", [1280, 360])
def test_preview_cards_doubtful_confirmation_and_compose_by_hand(
    page: Any, server: Server, funds: dict[str, Any], watch: Watch, width: int
) -> None:
    page.set_viewport_size({"width": width, "height": 800})
    _signed_in(page, server)
    response = server.harness.call(
        "admin",
        "POST",
        "/import/upload",
        data={"profile_id": str(funds["profile"]), "account_id": str(funds["account"])},
        files={"file": ("switches.csv", _file(), "text/csv")},
        headers={"Accept": "application/json"},
    )
    assert response.status_code == 200, response.text
    batch = response.json()["batch_id"]
    page.goto(f"/import/{batch}")
    card = page.locator("#import-groups")
    assert card.locator("[data-groups=proposals] .group-card").count() == 1
    assert card.locator("[data-groups=ambiguous] .group-card").count() >= 2
    assert "Dudosa: diferencia del" in card.inner_text()
    failures = _axe(page, "preview with groups")

    # a doubtful option is not accepted without the explicit confirmation
    doubtful = card.locator(".match-item", has=page.locator("[data-ack]")).first
    doubtful.locator("[data-group=accept_group]").click()
    assert "dudosa" in page.inner_text("#messages")
    assert card.locator("[data-groups=accepted]").count() == 0

    card.get_by_role("button", name="Componer a mano").click()
    form = card.locator("form[data-compose]")
    form.locator("input[data-leg]").first.wait_for()
    boxes = form.locator("input[data-leg]")
    assert boxes.count() >= 2
    boxes.nth(0).check()
    boxes.nth(1).check()
    assert "Patas elegidas: 2." in form.locator("[data-compose-sum]").inner_text()
    failures += _axe(page, "compose by hand")
    assert not failures, "\n".join(failures)
    wide = page.evaluate(
        """() => { const w = window.innerWidth; const out = [];
          if (document.documentElement.scrollWidth <= w) return out;
          for (const el of document.querySelectorAll('body *')) {
            const r = el.getBoundingClientRect();
            const inWrap = el.parentElement && el.parentElement.closest('.table-wrap');
            if (r.right > w + 0.5 && r.width > 0 && !inWrap)
              out.push(el.tagName + '.' + el.className + ' ' + Math.round(r.right)); }
          return out.slice(0, 10); }"""
    )
    assert not wide, wide

    with page.expect_navigation():
        page.click("#import-groups [data-action=match-accept-all]")
    page.wait_for_selector("[data-groups=accepted]")
    page.click("[data-action=discard]")
    page.wait_for_url(re.compile(r"/import$"))
    watch.check()


def test_screen_apply_and_undo_and_the_declared_value(
    page: Any, server: Server, funds: dict[str, Any], watch: Watch
) -> None:
    bought = server.harness.call(
        "admin",
        "POST",
        "/movements",
        json_body={
            "account_id": funds["account"], "instrument_id": funds["E"], "type": "buy",
            "trade_date": "2025-08-01", "units": "30", "amount": "-1400.00", "currency": "EUR",
        },
    )  # fmt: skip
    assert bought.status_code == 201, bought.text
    for kind, fund, units, value in (
        ("transfer_out", "E", "-30", "1500.00"),
        ("transfer_in", "F", "10", "1000.00"),
        ("transfer_in", "G", "10", None),
    ):
        body = {
            "account_id": funds["account"],
            "instrument_id": funds[fund],
            "type": kind,
            "trade_date": "2025-09-01" if kind == "transfer_out" else "2025-09-03",
            "units": units,
            "amount": "0",
            "currency": "EUR",
            "price": "50",
        }
        if value:
            body["transfer_value"] = value
        r = server.harness.call("admin", "POST", "/movements", json_body=body)
        assert r.status_code == 201, r.text
    _signed_in(page, server)

    # type the value the statement gave for the leg that lacked it
    page.goto(f"/movements?account_id={funds['account']}&instrument_id={funds['G']}")
    page.click("[data-edit-movement]")
    page.fill("#mv-transfer-value", "500")
    with page.expect_navigation():
        page.click("#movement-form button[type=submit]")
    page.click("[data-edit-movement]")
    assert page.input_value("#mv-transfer-value") == "500,00"  # Spanish decimal comma
    page.click("#movement-form-reset")
    page.get_by_role("button", name="Componer traspaso").click()
    page.locator("#movement-compose input[data-leg]").first.wait_for()
    failures = _axe(page, "compose from a movement")

    screen = "/transfers/candidates?kind=security&from=2025-08-01&to=2025-10-01"
    page.goto(screen)
    assert page.locator("[data-groups=proposals] .group-card").count() == 1
    failures += _axe(page, "possible transfers, proposals")
    with page.expect_navigation():
        page.get_by_role("button", name="Aplicar", exact=True).click()
    page.goto(screen + "&section=applied")
    assert page.locator("[data-groups=applied] .group-card").count() == 1
    failures += _axe(page, "possible transfers, applied")
    page.once("dialog", lambda d: d.accept())
    with page.expect_navigation():
        page.get_by_role("button", name="Deshacer", exact=True).click()
    page.goto(screen + "&section=dismissed")
    assert page.locator("[data-groups=dismissed] .group-card").count() == 1
    failures += _axe(page, "possible transfers, dismissed")
    assert not failures, "\n".join(failures)
    watch.check()


def test_loan_previews_before_saving(page: Any, server: Server, watch: Watch) -> None:
    _signed_in(page, server)
    page.goto("/loans")
    page.click("[aria-controls=loan-panel]")
    form = page.locator("#loan-panel form")
    form.locator("[name=name]").fill("Preview loan")
    form.locator("[name=principal]").fill("12000")
    form.locator("[name=signed_on]").fill("2025-01-01")
    form.locator("[name=first_payment_on]").fill("2025-02-01")
    form.locator("[name=n_payments]").fill("48")
    form.locator("[name=initial_rate_pct]").fill("4,5")
    form.locator("[data-preview-run]").click()
    out = form.locator("[data-preview-out]")
    wait_js(page, "() => document.querySelector('#loan-panel dl') !== null")
    assert "Total de intereses" in out.inner_text()
    failures = _axe(page, "loan preview")

    loan = server.ids["loan"]
    page.goto(f"/loans/{loan}#tab-rates")
    page.fill("#rate-date", "2026-02-01")
    page.fill("#rate-value", "2,4")
    page.click("#rate-add [data-preview-run]")
    wait_js(page, "() => document.querySelector('#rate-add dl') !== null")
    assert "Tipo resultante" in page.inner_text("#rate-add [data-preview-out]")
    failures += _axe(page, "rate preview")

    page.goto(f"/loans/{loan}#tab-events")
    page.fill("#event-date", "2027-01-01")
    page.fill("#event-amount", "1000")
    page.click("#event-add [data-preview-run]")
    wait_js(page, "() => document.querySelector('#event-add dl') !== null")
    assert "Diferencia de intereses" in page.inner_text("#event-add [data-preview-out]")
    failures += _axe(page, "early repayment preview")
    assert not failures, "\n".join(failures)
    watch.check()
