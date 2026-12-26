"""Phase 8c screens against the real application with invented assets and loans."""

from __future__ import annotations

from typing import Any

import pytest
from playwright.sync_api import expect

from tests.e2e.conftest import Server, Watch, wait_js

pytestmark = [pytest.mark.slow, pytest.mark.e2e]

PAGES = (
    "/",
    "/networth",
    "/assets",
    "/assets/{asset}",
    "/loans",
    "/loans/{loan}",
    "/loans/links",
    "/loans/links?section=applied",
    "/loans/links?section=ambiguous",
    "/loans/links?section=dismissed",
    "/indices",
    "/indices/{series}",
    "/settings",
    "/settings/providers",
    "/forecast/calendar",
    "/forecast",
    "/movements",
    "/reports?tab=networth",
)


@pytest.mark.parametrize("locale", ["es", "en"])
@pytest.mark.parametrize("who", ["admin", "viewer"])
def test_wealth_pages_render_from_the_real_services(server: Server, locale: str, who: str) -> None:
    server.set_locale(locale)
    try:
        for page in PAGES:
            if who == "viewer" and page.startswith("/settings"):
                continue
            path = page.format(**server.ids)
            r: Any = server.harness.call(who, "GET", path, headers={"Accept": "text/html"})
            assert r.status_code == 200, (path, r.text[:500])
    finally:
        server.set_locale("es")


def _json(server: Server, path: str) -> Any:
    r = server.harness.call("admin", "GET", path, headers={"Accept": "application/json"})
    assert r.status_code == 200, r.text
    return r.json()


def _until(page: Any, check: Any) -> None:
    for _ in range(100):
        if check():
            return
        page.wait_for_timeout(100)
    raise AssertionError("the change did not arrive")


def test_create_an_asset_and_a_loan_from_the_forms(
    admin_page: Any, server: Server, watch: Watch
) -> None:
    page = admin_page
    page.goto("/assets")
    page.click("[aria-controls=asset-panel]")
    form = page.locator("#asset-panel form")
    form.locator("[name=name]").fill("Flow car")
    form.locator("[name=asset_class]").select_option("vehicle")
    form.locator("[name=subtype]").select_option("car")
    form.locator("[name=acquired_on]").fill("2024-01-10")
    form.locator("[name=acquisition_price]").fill("18000,50")
    form.locator("[name=model]").select_option("none")
    with page.expect_navigation():  # the form reloads the page once the asset is saved
        form.locator("button[type=submit]").click()
    _until(page, lambda: any(x["name"] == "Flow car" for x in _json(server, "/assets")["items"]))

    page.goto("/loans")
    page.click("[aria-controls=loan-panel]")
    form = page.locator("#loan-panel form")
    form.locator("[name=name]").fill("Flow loan")
    form.locator("[name=principal]").fill("12000")
    form.locator("[name=signed_on]").fill("2025-01-01")
    form.locator("[name=first_payment_on]").fill("2025-02-28")  # the end of February
    expect(form.locator("[name=month_end]")).to_be_checked()  # proposed (0.1.0.dev10)
    form.locator("[name=first_payment_on]").fill("2025-02-01")
    expect(form.locator("[name=month_end]")).not_to_be_checked()
    form.locator("[name=n_payments]").fill("48")
    form.locator("[name=initial_rate_pct]").fill("4,5")
    form.locator("[name=include_in_forecast]").uncheck()
    with page.expect_navigation():
        form.locator("button[type=submit]").click()
    _until(page, lambda: any(x["name"] == "Flow loan" for x in _json(server, "/loans")["items"]))
    loan = next(x for x in _json(server, "/loans")["items"] if x["name"] == "Flow loan")
    assert loan["include_in_forecast"] is False

    car = next(x for x in _json(server, "/assets")["items"] if x["name"] == "Flow car")
    page.goto(f"/loans/{loan['id']}")
    page.select_option("#loan-asset-0", str(car["id"]))
    with page.expect_navigation():
        page.click("#loan-assets-form button[type=submit]")
    _until(page, lambda: _json(server, f"/loans/{loan['id']}")["assets"])

    page.goto(f"/loans/{loan['id']}#tab-events")
    page.fill("#event-date", "2025-06-01")
    page.fill("#event-amount", "1000")
    # Leaving the field asks for a preview. Wait for it: after the save it would be refused.
    with page.expect_response(lambda r: r.url.endswith("/events/preview")):
        page.press("#event-amount", "Tab")
    with page.expect_navigation():
        page.click("#event-add button[type=submit]")
    _until(page, lambda: len(_json(server, f"/loans/{loan['id']}")["events"]) == 1)
    page.wait_for_load_state("networkidle")
    watch.check()


def test_accept_and_undo_a_payment_link(admin_page: Any, server: Server, watch: Watch) -> None:
    page = admin_page
    before = _json(server, "/loans/links")["counts"]
    assert before["proposals"] == 1
    page.goto("/loans/links")
    with page.expect_navigation():
        page.locator(".match-item button", has_text="Aceptar").first.click()
    _until(page, lambda: _json(server, "/loans/links")["counts"]["applied"] == 2)
    page.goto("/loans/links?section=applied")
    page.once("dialog", lambda d: d.accept())
    with page.expect_navigation():
        page.locator(".match-item button", has_text="Deshacer").last.click()
    _until(page, lambda: _json(server, "/loans/links")["counts"]["applied"] == 1)
    wait_js(page, "() => document.readyState === 'complete'")
    watch.check()
