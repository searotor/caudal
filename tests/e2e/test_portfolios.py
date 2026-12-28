"""The pages of the portfolios in the browser, over stand-ins of their services: every width, the
sum of the targets and the simulations. Every name and amount is invented."""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Iterator
from datetime import date
from decimal import Decimal as D
from typing import Any

import pytest

from app.auth.modes import Mode
from app.portfolios.types import ReviewLine
from tests.api.conftest import build_harness
from tests.e2e.conftest import Server, Watch, _free_port, sign_in
from tests.e2e.test_accessibility import VENDOR, _violations
from tests.portfolios.doubles import install

pytestmark = [pytest.mark.slow, pytest.mark.e2e]
WIDTHS = (390, 820, 1280, 1920)
_SIDEWAYS = """() => {
  const page = document.documentElement;
  return page.scrollWidth > page.clientWidth + 1;
}"""


@pytest.fixture
def portfolios(tmp_path: Any) -> Iterator[Server]:
    import uvicorn

    h = build_harness(
        tmp_path / "data", Mode.STANDALONE, app_options={"today": lambda: date(2026, 1, 15)}
    )
    world, _, planning, analysis = install(h)
    analysis.paying = (world.b,)
    analysis.lines = _review(world)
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
    server = Server(
        h, f"http://127.0.0.1:{port}", tmp_path, {"broker": world.broker, "fund": world.a}
    )
    planning.sold_with_loss = (world.c,)
    yield server
    uvi.should_exit = True
    thread.join(timeout=10)
    h.services.engine.dispose()


def _review(world: Any) -> list[ReviewLine]:
    day = date(2025, 5, 23)
    said: list[tuple[str, str, dict[str, Any]]] = [
        ("result", "result_gain", {"total": 461, "instrument_id": world.a, "gain": 547}),
        ("comparison", "comparison_reference_more", {"difference": 105, "cut": 0}),
        (
            "allocation",
            "allocation_outside",
            {"outside": 3, "contribution": None, "switches": 2, "still_outside": 0},
        ),
        ("sale", "sale_range", {"amount": 1000, "smallest": -40, "largest": 200}),
        ("costs", "costs_year", {"total": 111, "pct": D("1.23")}),
        (
            "falls",
            "falls_worst",
            {"pct": -21, "peak_on": date(2025, 2, 22), "trough_on": day, "equity_drop_pct": 40,
             "equity_drop": 3200},
        ),
        (
            "concentration",
            "concentration_largest",
            {"instrument_id": world.a, "pct": 52, "over": 1, "groups_over": 1, "guarantee_over": 0},
        ),
    ]  # fmt: skip
    return [
        ReviewLine(report, code, x)  # type: ignore[arg-type]
        for report, code, x in said
    ]


def _look(page: Any, name: str) -> None:
    folder = os.environ.get("CAUDAL_SHOTS")
    for width in WIDTHS:
        page.set_viewport_size({"width": width, "height": 900})
        page.wait_for_timeout(200)
        assert not page.evaluate(_SIDEWAYS), (name, width)
        page.evaluate("() => window.scrollTo(0, 0)")
        if folder and width != 1920:  # only to look at them
            page.screenshot(path=f"{folder}/{name}-{width}.png", full_page=True)
    assert _violations(page) == [], name


def test_screens(chromium: Any, portfolios: Server, watch: Watch) -> None:
    from tests.e2e.conftest import attach

    context = chromium.new_context(base_url=portfolios.url)
    context.set_default_timeout(15000)
    page = context.new_page()
    attach(page, watch)
    portfolios.set_locale("es")
    page.add_init_script(path=str(VENDOR / "axe.min.js"))
    sign_in(page, portfolios)

    page.goto("/portfolios")
    _look(page, "portfolios")
    page.goto("/portfolios/1")
    page.wait_for_selector("#chart-portfolio")
    _look(page, "portfolio")

    # the targets are not saved until they add up to 100
    save = page.locator("#targets-form button[type=submit]")
    assert save.is_enabled()
    page.fill("#target-0", "49,99")
    assert save.is_disabled()
    assert "99" in page.locator("#targets-form [data-pf-total]").inner_text()
    page.fill("#target-0", "50")
    assert save.is_enabled()
    page.locator("#targets-form details summary").first.click()
    assert page.locator("#min-0").is_visible()
    _look(page, "targets-open")

    page.goto("/portfolios/reports/allocation?scope=portfolio:1")
    address = page.url
    page.fill("#buy-amount", "2.000")
    page.click("#add-money button[type=submit]")
    page.wait_for_selector("#buy-result table")
    assert page.url == address  # the amount stays out of the history
    _look(page, "money-to-add")

    page.goto("/portfolios/reports/allocation?scope=portfolio:1&sales=1")
    page.wait_for_selector(".pf-pair")
    _look(page, "rebalance")

    page.goto("/portfolios/reports/sale")
    page.fill("#sale-amount", "300")
    page.click("#take-out button[type=submit]")
    page.wait_for_selector("#sale-result .pf-sale")
    assert page.url.endswith("/portfolios/reports/sale")
    _look(page, "sale")

    page.goto("/portfolios/reports/result?scope=portfolio:1")
    _look(page, "result")
    page.goto("/portfolios/reports/comparison?scope=portfolio:1")
    page.wait_for_selector("#chart-comparison")
    _look(page, "comparison")
    page.goto("/portfolios/reports")
    _look(page, "reports")
    page.goto("/portfolios/reports/costs?return_pct=5")
    _look(page, "costs")
    page.goto("/portfolios/reports/falls")
    page.wait_for_selector("#chart-falls")
    _look(page, "falls")
    page.goto("/portfolios/reports/concentration")
    _look(page, "concentration")
    page.goto("/portfolios/reports/review")
    assert page.locator("[data-pf-print]").is_visible()
    _look(page, "review")
    page.emulate_media(media="print")
    assert not page.locator(".sidenav").is_visible()
    assert not page.locator(".pf-filters").is_visible()
    if os.environ.get("CAUDAL_SHOTS"):
        page.set_viewport_size({"width": 794, "height": 1123})  # an A4 sheet at 96 dpi
        page.screenshot(path=f"{os.environ['CAUDAL_SHOTS']}/review-print.png", full_page=True)
    page.emulate_media(media="screen")
    # the yearly cost is a part of the page of the instrument, loaded by it
    page.goto(f"/instruments/{portfolios.ids['fund']}")
    page.wait_for_selector("#annual-cost-form")
    page.goto(f"/accounts/{portfolios.ids['broker']}")
    assert page.locator("#broker-fee-form").is_visible()
    page.goto("/settings")
    assert page.locator("#settings-portfolios").is_visible()
    watch.check()
    context.close()
