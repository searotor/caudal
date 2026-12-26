"""Typed amounts in the browser: thousands are read as the page writes them, in both languages."""

from __future__ import annotations

from typing import Any

import pytest

from tests.e2e.conftest import Server, Watch, sign_in

pytestmark = [pytest.mark.slow, pytest.mark.e2e]

JSON = {"Accept": "application/json"}

READ = """([text, grouped]) => {
  const input = document.createElement("input");
  if (grouped) { input.setAttribute("data-grouped", ""); }
  return window.caudal.decimalText(input, text);
}"""

# typed text -> what is sent; a result with two points is refused by the server
CASES = {
    "es": {
        "1.234": "1234",
        "1.234,56": "1234.56",
        "1,234.56": "1.234.56",
        "500,4156": "500.4156",
        "-1.234.567,5": "-1234567.5",
        "1,234": "1.234",
        "1.5": "1.5",
        "1.2345": "1.2345",
        "0.001": "0.001",
        "0.500": "0.500",
        "12.34.567": "12.34.567",
    },
    "en": {
        "1.234": "1.234",
        "1.234,56": "1.234.56",
        "1,234.56": "1234.56",
        "500,4156": "500.4156",
        "-1,234,567.5": "-1234567.5",
        "1,234": "1234",
        "1,5": "1.5",
        "0,500": "0.500",
        "12,34,567": "12.34,567",
    },
}


@pytest.mark.parametrize("locale", sorted(CASES))
def test_how_typed_numbers_are_read(page: Any, server: Server, watch: Watch, locale: str) -> None:
    server.set_locale(locale)
    sign_in(page, server)
    page.goto("/movements")
    for typed, sent in CASES[locale].items():
        assert page.evaluate(READ, [typed, True]) == sent, typed
    assert page.evaluate(READ, ["1.234", False]) == "1.234"  # percentages: no thousands
    watch.check()


@pytest.mark.parametrize(
    ("locale", "typed", "shown"), [("es", "1.234", "1234,00"), ("en", "1,234", "1234.00")]
)
def test_a_movement_keeps_its_thousands_through_an_edit(
    page: Any, server: Server, watch: Watch, locale: str, typed: str, shown: str
) -> None:
    server.set_locale(locale)
    sign_in(page, server)
    note = f"E2E thousands {locale}"
    page.goto("/movements")
    page.click('[data-reveal-toggle][aria-controls="movement-panel"]')
    page.select_option("#mv-account", index=1)
    page.select_option("#mv-type", "contribution")
    page.fill("#mv-date", "2026-01-11")
    page.fill("#mv-amount-entry", typed)
    page.fill("#mv-description", note)
    with page.expect_navigation():
        page.click("#movement-form button[type=submit]")
    page.wait_for_load_state("networkidle")

    def stored() -> str:
        rows = page.request.get("/movements?date_from=2026-01-11&date_to=2026-01-11", headers=JSON)
        return next(r["amount"] for r in rows.json()["items"] if r["description"] == note)

    assert float(stored()) == 1234
    page.click(f"tr:has-text('{note}') [data-edit-movement]")
    assert page.input_value("#mv-amount-entry") == shown
    with page.expect_navigation():
        page.click("#movement-form button[type=submit]")
    page.wait_for_load_state("networkidle")
    assert float(stored()) == 1234
    watch.check()


def test_a_stored_three_decimal_value_is_not_read_as_thousands(
    page: Any, server: Server, watch: Watch
) -> None:
    server.set_locale("es")
    sign_in(page, server)
    page.goto("/settings")
    field = page.locator('input[name="tolerance_units"]')
    assert field.input_value() == "0,001"
    page.evaluate(
        "() => { const e = document.querySelector('input[name=\"tolerance_cash\"]');"
        " e.removeAttribute('data-localized'); e.defaultValue = '12.500';"
        " document.dispatchEvent(new CustomEvent('htmx:afterSwap')); }"
    )
    cash = page.locator('input[name="tolerance_cash"]')
    assert cash.input_value() == "12,500"
    assert (
        page.evaluate(
            "() => { const e = document.querySelector('input[name=\"tolerance_cash\"]');"
            " return window.caudal.decimalText(e, e.value); }"
        )
        == "12.500"
    )
    watch.check()


def test_the_check_with_the_bank_stores_thousands(page: Any, server: Server, watch: Watch) -> None:
    server.set_locale("es")
    sign_in(page, server)
    accounts = page.request.get("/accounts", headers=JSON).json()["accounts"]
    for account in accounts:
        page.goto(f"/accounts/{account['id']}/check")
        if page.locator("input[data-computed]").count() > 1:
            break
    # an earlier date: the server session is shared and other tests check today's figures
    page.fill("#f-as_of", "2026-01-12")
    fields = page.locator("input[data-computed]")
    fields.nth(0).fill("1.234")
    fields.nth(1).fill("500,4156")
    page.click('#bank-check button[type="submit"]')
    page.wait_for_url("**/reconciliation/*")
    lines = page.request.get(page.url, headers=JSON).json()["report"]["lines"]
    declared = sorted(float(x["declared_units"]) for x in lines if x["declared_units"] is not None)
    assert declared == [500.4156, 1234.0]
    watch.check()
