"""The budget of the month in the browser: the first time, the month under way, a finished one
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
from tests import budget_world
from tests.api.conftest import build_harness
from tests.e2e.conftest import Server, Watch, _free_port, attach, sign_in
from tests.e2e.test_accessibility import VENDOR, _violations

pytestmark = [pytest.mark.slow, pytest.mark.e2e]
WIDTHS = (360, 390, 820, 1024, 1200, 1280, 1920)
_SIDEWAYS = """() => {
  const page = document.documentElement;
  return page.scrollWidth > page.clientWidth + 1;
}"""


# a text of the effect that does not fit in its line
_CUT = """() => Array.from(document.querySelectorAll('[data-effect] > *'))
  .some((x) => x.scrollWidth > x.clientWidth)"""


# a name of one word in two lines
_BROKEN = """() => Array.from(document.querySelectorAll('.budget-tile .budget-name > span'))
  .filter((x) => !x.innerText.trim().includes(' ')
    && x.offsetHeight > 1.5 * parseFloat(getComputedStyle(x).lineHeight))
  .map((x) => x.innerText)"""


def _look(page: Any, name: str) -> None:
    """Every width without scrolling sideways, no accessibility violation, and a capture."""
    folder = os.environ.get("CAUDAL_SHOTS")
    for width in WIDTHS:
        page.set_viewport_size({"width": width, "height": 900})
        page.wait_for_timeout(150)
        for font in ("DejaVu Sans", ""):  # a wide one, and that of the machine
            page.evaluate("(x) => { document.body.style.fontFamily = x; }", font)
            assert not page.evaluate(_SIDEWAYS), (name, width, font)
            assert page.evaluate(_BROKEN) == [], (name, width, font)
        page.evaluate("() => window.scrollTo(0, 0)")
        if folder and width != 1920:  # only to look at them
            page.screenshot(path=f"{folder}/{name}-{width}.png", full_page=True)
    assert _violations(page) == [], name


def _signed_in(page: Any, server: Server, locale: str = "es") -> Any:
    server.set_locale(locale)
    page.add_init_script(path=str(VENDOR / "axe.min.js"))
    sign_in(page, server)
    return page


def _open(page: Any, link: Any) -> Any:
    link.click()
    page.wait_for_selector("#budget-panel[open] [data-budget-panel]")
    return page.locator("#budget-panel")


def _panel_look(page: Any, name: str) -> None:
    """The panel keeps its height while the amount moves, on a computer and on two phones."""
    slider = page.locator("#budget-panel [data-slider]")
    folder = os.environ.get("CAUDAL_SHOTS")
    top = int(slider.get_attribute("max"))
    for width in (1200, 390, 360):
        page.set_viewport_size({"width": width, "height": 900})
        heights = set()
        for value in (0, top // 4, top // 2, top):
            slider.fill(str(value - value % 5))
            for font in ("DejaVu Sans", ""):
                page.evaluate("(x) => { document.body.style.fontFamily = x; }", font)
                assert not page.evaluate(_CUT), (name, width, value, font)
            heights.add(
                page.evaluate("() => document.querySelector('[data-budget-panel]').offsetHeight")
            )
        assert len(heights) == 1, (name, width, heights)
        box = page.locator("#budget-panel [data-effect]")
        assert box.locator("b").inner_text()
        assert box.locator("span").inner_text()
        assert not page.evaluate(_SIDEWAYS), (name, width)
        if folder:
            page.screenshot(path=f"{folder}/{name}-{width}.png")
    assert _violations(page) == [], name


def _serve(h: Any, folder: Any) -> Iterator[Server]:
    import uvicorn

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
    yield Server(h, f"http://127.0.0.1:{port}", folder)
    uvi.should_exit = True
    thread.join(timeout=10)
    h.services.engine.dispose()


@pytest.fixture
def household(tmp_path: Any) -> Iterator[Server]:
    h = build_harness(
        tmp_path / "data", Mode.STANDALONE, app_options={"today": lambda: budget_world.TODAY}
    )
    with h.services.factory.begin() as session:
        budget_world.add_household(session)
    yield from _serve(h, tmp_path)


@pytest.fixture
def home_page(chromium: Any, household: Server, watch: Watch) -> Iterator[Any]:
    context = chromium.new_context(base_url=household.url)
    context.set_default_timeout(10_000)
    page = context.new_page()
    attach(page, watch)
    yield _signed_in(page, household)
    watch.check()
    context.close()


@pytest.fixture
def young(tmp_path: Any) -> Iterator[Server]:
    """November and December 2025 only: a salary, a rent and some shopping."""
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
    yield from _serve(h, tmp_path)


def test_from_the_proposal_to_the_month(home_page: Any) -> None:
    page = home_page
    page.goto("/budget")
    _look(page, "first-time")
    # to save more, the day to day shrinks and the fixed expenses stay
    before = page.locator("#budget-fixed-lines [data-exact]").first.input_value()
    page.fill("#budget-goal", "600")
    page.locator("[data-spread]").click()
    assert " 60" in page.locator("[data-total]").inner_text()  # rounded down to whole amounts
    assert page.locator("#budget-fixed-lines [data-exact]").first.input_value() == before
    page.locator("[data-usual-all]").click()
    page.locator("#budget-lines-form button[type=submit]").click()
    page.wait_for_selector("#budget-daily")
    _look(page, "month")

    panel = _open(page, page.locator("#budget-daily a.budget-tile").first)
    _panel_look(page, "panel")
    page.set_viewport_size({"width": 1280, "height": 900})
    panel.locator("[data-amount]").fill("1")
    with page.expect_navigation():
        panel.locator("[data-effect]").wait_for()
        panel.locator("button[type=submit]").nth(1).click()
    # one euro, only this month: it spills
    page.wait_for_selector(".budget-tile.is-spilled .budget-spill")
    _look(page, "month-spilled")

    panel = _open(page, page.locator("#budget-add"))
    panel.locator("#panel-name").fill("Sample trip")
    panel.locator("[data-amount]").fill("9000")
    assert panel.locator(".budget-effect.is-bad").count() == 1
    _panel_look(page, "one-off")
    page.set_viewport_size({"width": 1280, "height": 900})
    panel.locator("[data-amount]").fill("9000")
    with page.expect_navigation():
        panel.locator("button[type=submit]").click()
    page.wait_for_selector(".budget-flow.is-negative")
    _look(page, "month-negative")
    panel = _open(page, page.locator("#budget-daily a", has_text="Sample trip"))
    page.keyboard.press("Escape")
    assert page.locator("#budget-panel[open]").count() == 0
    panel = _open(page, page.locator("#budget-daily a", has_text="Sample trip"))
    page.once("dialog", lambda d: d.accept())
    with page.expect_navigation():
        panel.locator("button.btn-danger").click()
    assert page.locator("#budget-daily a", has_text="Sample trip").count() == 0

    page.goto("/budget/2025-12")
    _look(page, "finished-month")
    page.goto("/budget/2026-12")
    _look(page, "next-month")
    page.goto("/budget/adjust")
    _look(page, "adjust")
    page.goto("/budget/2026-11")
    href = page.locator("#budget-daily a.budget-tile").first.get_attribute("href")
    page.goto(href)
    page.wait_for_selector("#category-movements")
    _look(page, "category")
    page.goto("/forecast/links")
    _look(page, "links")
    page.goto("/budget/recurring")
    _look(page, "recurring")
    page.goto("/")
    assert page.locator("#budget-month").is_visible()
    # a movement can count for another month, from its edit form
    page.goto("/movements")
    page.locator("button[data-edit-movement]").first.click()
    page.fill("#mv-budget-month", "2026-10")
    with page.expect_navigation():
        page.locator("#movement-budget-form button[type=submit]").click()
    assert page.locator("button[data-edit-movement][data-budget-month='2026-10']").count() == 1


def test_a_household_with_two_months(chromium: Any, young: Server, watch: Watch) -> None:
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
