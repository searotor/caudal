"""The budget of the month in the browser: the first review, the month under way, a finished one
and a household with two months of data. Every name and amount is invented."""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Iterator
from datetime import date
from typing import Any

import pytest

from app.auth.modes import Mode
from tests.api.conftest import build_harness
from tests.e2e.conftest import Server, Watch, _free_port, sign_in
from tests.e2e.test_accessibility import VENDOR, _violations

pytestmark = [pytest.mark.slow, pytest.mark.e2e]
WIDTHS = (390, 820, 1280, 1920)
_SIDEWAYS = """() => {
  const page = document.documentElement;
  return page.scrollWidth > page.clientWidth + 1;
}"""


def _look(page: Any, name: str) -> None:
    """Every width without scrolling sideways, no accessibility violation, and a capture."""
    folder = os.environ.get("CAUDAL_SHOTS")
    for width in WIDTHS:
        page.set_viewport_size({"width": width, "height": 900})
        page.wait_for_timeout(150)
        assert not page.evaluate(_SIDEWAYS), (name, width)
        page.evaluate("() => window.scrollTo(0, 0)")
        if folder and width != 1920:  # only to look at them
            page.screenshot(path=f"{folder}/{name}-{width}.png", full_page=True)
    assert _violations(page) == [], name


def _signed_in(page: Any, server: Server, locale: str = "es") -> Any:
    server.set_locale(locale)
    page.add_init_script(path=str(VENDOR / "axe.min.js"))
    sign_in(page, server)
    return page


def test_from_the_proposal_to_the_month(page: Any, server: Server, watch: Watch) -> None:
    _signed_in(page, server)
    page.goto("/budget")
    _look(page, "first-time")
    page.locator("#budget-accept button[type=submit]").click()
    page.wait_for_selector("#budget-expense")
    _look(page, "month")
    page.goto("/budget/2025-12")
    _look(page, "finished-month")
    page.locator("#budget-expense .budget-line-head a").first.click()
    page.wait_for_selector("#category-movements")
    _look(page, "category")
    page.goto("/")
    assert page.locator("#budget-month").is_visible()
    # a movement can count for another month, from its edit form
    page.goto("/movements")
    page.locator("button[data-edit-movement]").first.click()
    page.fill("#mv-budget-month", "2025-11")
    with page.expect_navigation():
        page.locator("#movement-budget-form button[type=submit]").click()
    assert page.locator("button[data-edit-movement][data-budget-month='2025-11']").count() == 1
    watch.check()


@pytest.fixture
def young(tmp_path: Any) -> Iterator[Server]:
    """November and December 2025 only: a salary, a rent and some shopping."""
    import uvicorn

    h = build_harness(
        tmp_path / "data", Mode.STANDALONE, app_options={"today": lambda: date(2026, 1, 15)}
    )

    def post(path: str, body: dict[str, Any]) -> Any:
        r = h.call("admin", "POST", path, json_body=body)
        assert r.status_code == 201, (path, r.text)
        return r.json()

    bank = post("/institutions", {"name": "Sample Bank"})["id"]
    account = post(
        "/accounts",
        {"institution_id": bank, "name": "Sample account", "currency": "EUR", "type": "current"},
    )["id"]
    for day, amount, text in (
        ("2025-11-28", "2100", "Sample Employer"),
        ("2025-12-28", "2100", "Sample Employer"),
        ("2025-11-02", "-700", "Sample Landlord"),
        ("2025-12-02", "-700", "Sample Landlord"),
        ("2025-11-09", "-180", "Sample Market"),
        ("2025-12-11", "-220", "Sample Market"),
        ("2026-01-02", "-700", "Sample Landlord"),
        ("2026-01-08", "-90", "Sample Market"),
    ):
        post(
            "/movements",
            {
                "account_id": account,
                "trade_date": day,
                "amount": amount,
                "currency": "EUR",
                "type": "withdrawal" if amount.startswith("-") else "contribution",
                "counterparty": text,
            },
        )
    port = _free_port()
    uvi = uvicorn.Server(
        uvicorn.Config(h.app, host="127.0.0.1", port=port, log_config=None, access_log=False)
    )
    thread = threading.Thread(target=uvi.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 30
    while not uvi.started and time.monotonic() < deadline:
        time.sleep(0.05)
    assert uvi.started, "the server did not start"
    yield Server(h, f"http://127.0.0.1:{port}", tmp_path)
    uvi.should_exit = True
    thread.join(timeout=10)
    h.services.engine.dispose()


def test_a_household_with_two_months(chromium: Any, young: Server, watch: Watch) -> None:
    from tests.e2e.conftest import attach

    context = chromium.new_context(base_url=young.url)
    page = context.new_page()
    attach(page, watch)
    _signed_in(page, young)
    page.goto("/budget")
    _look(page, "two-months")
    page.goto("/budget/2026-01")
    _look(page, "two-months-month")
    watch.check()
    context.close()
