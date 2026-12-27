"""The movements of the events of a loan in the browser (SPEC 16.3.11 and 16.3.12). Invented."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

import pytest

from tests.e2e.conftest import Server, Watch, sign_in
from tests.e2e.test_accessibility import VENDOR
from tests.e2e.test_advances import _look

pytestmark = [pytest.mark.slow, pytest.mark.e2e]


@pytest.fixture
def admin(page: Any, server: Server, watch: Watch) -> Iterator[Any]:
    """The server is shared with the other files, so the loans and movements are removed."""
    before = _made(server)
    server.set_locale("es")
    page.add_init_script(path=str(VENDOR / "axe.min.js"))
    sign_in(page, server)
    yield page
    loans, movements = (now - old for now, old in zip(_made(server), before, strict=True))
    for loan in loans:
        for event in _get(server, f"/loans/{loan}/events.json")["events"]:
            if event["state"] == "linked":
                _done(server, f"/loans/links/{event['link_id']}/undo")
        _done(server, f"/loans/{loan}/delete")
    for movement in movements:
        _done(server, f"/movements/{movement}/delete")


def _get(server: Server, path: str) -> Any:
    return server.harness.call("admin", "GET", path, headers={"Accept": "application/json"}).json()


def _made(server: Server) -> tuple[set[int], set[int]]:
    listed = _get(server, "/movements?search=inventado")["items"]
    return {x["id"] for x in _get(server, "/loans")["items"]}, {x["id"] for x in listed}


def _done(server: Server, path: str) -> None:
    r = server.harness.call("admin", "POST", path, json_body={})
    assert r.status_code == 200, (path, r.text)


def _post(server: Server, path: str, body: dict[str, Any]) -> int:
    r = server.harness.call("admin", "POST", path, json_body=body)
    assert r.status_code == 201, (path, r.text)
    return int(r.json()["id"])


def _move(server: Server, day: str, amount: str, text: str) -> None:
    body = {
        "account_id": 1, "trade_date": day, "amount": amount, "currency": "EUR",
        "type": "withdrawal" if amount.startswith("-") else "contribution", "description": text,
    }  # fmt: skip
    _post(server, "/movements", body)


def _loan(server: Server, name: str, **changes: Any) -> str:
    """Loan B of SPEC 5.13.5, signed on 2025-01-01."""
    body = {
        "name": name, "purpose": "personal", "currency": "EUR", "principal": "10000",
        "signed_on": "2025-01-01", "first_payment_on": "2025-02-01", "n_payments": 6,
        "frequency": "monthly", "system": "french", "rate_type": "fixed",
        "initial_rate_pct": "12", "charge_account_id": 1, **changes,
    }  # fmt: skip
    return f"/loans/{_post(server, '/loans', body)}"


def _open(page: Any, loan: str) -> Any:
    page.goto("about:blank")
    page.goto(f"{loan}#tab-events")
    page.wait_for_selector("#loan-events table")
    return page.locator("#loan-events tbody tr")


def test_the_disbursements(admin: Any, server: Server, watch: Watch) -> None:
    page = admin
    loan = _loan(server, "Prestamo inventado por fases", principal="91000", n_payments=60)
    rows = _open(page, loan)
    assert rows.count() == 1
    assert "Disposición inicial" in rows.inner_text()
    assert "Sin vincular" in rows.inner_text()
    _look(page, "events-none")

    for day, amount in (("2025-02-11", "17000"), ("2025-03-12", "19000"), ("2025-04-15", "23000")):
        _post(server, f"{loan}/events", {"kind": "disbursement", "on_date": day, "amount": amount})
        _move(server, day, amount, "Abono inventado")
    _move(server, "2025-01-02", "32000", "Abono inventado de la firma")
    _move(server, "2025-04-17", "23000", "Otro abono inventado")
    rows = _open(page, loan)
    assert rows.filter(has_text="Propuesta").count() == 3
    assert rows.filter(has_text="Varios posibles").count() == 1
    _look(page, "events-proposed")

    page.once("dialog", lambda d: d.accept())
    with page.expect_navigation():
        page.click("text=Vincular las 3 disposiciones propuestas")
    assert rows.locator("text=Deshacer").count() == 3
    # the doubtful one: its page shows the two, and one of them is chosen
    with page.expect_navigation():
        rows.filter(has_text="Varios posibles").locator("a.btn", has_text="Elegir").click()
    assert page.locator("#event-options .match-item").count() == 2
    _look(page, "events-doubt")
    with page.expect_navigation(url=re.compile("#tab-events$")):
        page.locator("#event-options .match-item").first.locator("text=Elegir").first.click()
    assert rows.locator("text=Deshacer").count() == 4
    _look(page, "events-linked")

    page.once("dialog", lambda d: d.accept())
    with page.expect_navigation():
        rows.last.locator("text=Deshacer").click()
    # that pair is dismissed, so the other entry is no longer in doubt
    assert rows.filter(has_text="Propuesta").count() == 1

    # the label in the list of movements leads back here
    page.goto("/movements?search=inventado+de+la+firma")
    badge = page.locator("a.badge-link", has_text="Disposición de préstamo")
    assert badge.count() == 1
    assert str(badge.get_attribute("href")).endswith(f"{loan}#tab-events")


def test_a_repayment_from_the_form_to_its_charges(admin: Any, server: Server, watch: Watch) -> None:
    page = admin
    loan = _loan(server, "Prestamo inventado B")
    _open(page, loan)
    interest = page.locator("[data-event-interest]")
    outstanding = page.locator("[data-event-outstanding]")
    assert not interest.is_visible()
    assert outstanding.is_disabled()

    # on the date of a payment there is nothing to choose; between two of them there is
    page.fill("#event-date", "2025-03-01")
    page.locator("#event-date").dispatch_event("change")
    page.wait_for_function("() => !document.querySelector('[data-event-outstanding]').disabled")
    assert not interest.is_visible()
    page.fill("#event-date", "2025-03-16")
    page.locator("#event-date").dispatch_event("change")
    interest.wait_for(state="visible")
    page.fill("#event-amount", "2000")
    page.fill("#event-fee", "20")
    page.click("#event-add [data-preview-run]")
    out = page.locator("#event-add [data-preview-out]")
    out.locator("text=020,00").wait_for()  # the expected charge, with the fee
    for figure in ("33,66", "222,92", "57,33", "23,67"):
        assert figure in out.inner_text(), figure
    _look(page, "events-form")

    # everything that is owed: it is a cancellation, whose interest is always charged at once
    outstanding.click()
    assert page.input_value("#event-amount") == "6732,79"
    assert not interest.is_visible()
    page.fill("#event-fee", "60")
    page.click("#event-add [data-preview-run]")
    page.wait_for_function(
        "() => document.querySelector('#event-add [data-preview-out]').innerText.includes('826,45')"
    )
    with page.expect_navigation():
        page.click('#event-add button[type="submit"]')
    row = page.locator("#loan-events tbody tr", has_text="Cancelación anticipada")
    assert row.count() == 1

    # its three charges, by hand: they arrived 14 days later
    for amount in ("-6732.79", "-33.66", "-60"):
        _move(server, "2025-03-30", amount, "Cargo inventado")
    with page.expect_navigation():
        row.locator("text=Elegir los cargos").click()
    submit = page.locator('#event-link-form button[type="submit"]')
    assert submit.is_disabled()
    boxes = page.locator("#event-link-form tr", has_text="Cargo inventado").locator("input")
    boxes.nth(0).check()
    boxes.nth(1).check()
    assert page.locator("[data-sum-missing]").is_visible()
    assert re.sub(r"\D", "", page.inner_text("[data-sum-rest]")) == "6000"
    _look(page, "events-choosing")
    boxes.nth(2).check()
    assert re.sub(r"\D", "", page.inner_text("[data-sum-rest]")) == "000"
    with page.expect_navigation(url=re.compile("#tab-events$")):
        submit.click()
    assert row.locator("li").count() == 3
    _look(page, "events-cancelled")


def test_the_server_says_what_was_wrong(admin: Any, server: Server, watch: Watch) -> None:
    """The most that can be typed, and that it is the initial disbursement that is linked."""
    page = admin
    watch.expected += ["/events", "/preview"]
    loan = _loan(server, "Prestamo inventado C", principal="8800")
    _move(server, "2025-01-01", "8800", "Abono inventado C")
    _open(page, loan)
    with page.expect_navigation():
        page.locator("#loan-events").locator("text=Aceptar").click()
    page.select_option("#event-kind", "disbursement")
    page.fill("#event-date", "2025-02-10")
    page.fill("#event-amount", "100")
    page.click('#event-add button[type="submit"]')
    error = page.locator("#event-add .form-error")
    error.wait_for(state="visible")
    assert "La disposición inicial está vinculada" in error.inner_text()

    # 4 000 of a loan arrive in the same period in which it is repaid: only what was owed before
    other = _loan(server, "Prestamo inventado D")
    body = {"kind": "disbursement", "on_date": "2025-03-10", "amount": "4000"}
    _post(server, f"{other}/events", body)
    _open(page, other)
    page.fill("#event-date", "2025-03-16")
    page.locator("#event-date").dispatch_event("change")
    page.wait_for_function("() => !document.querySelector('[data-event-outstanding]').disabled")
    page.locator("[data-event-outstanding]").click()
    page.click('#event-add button[type="submit"]')
    error.wait_for(state="visible")
    assert re.search(r"Como máximo puedes poner \d+,\d\d\.", error.inner_text())
