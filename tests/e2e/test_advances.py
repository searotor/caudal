"""The advances to justify in the browser: from the movements list to the closing."""

from __future__ import annotations

import os
from typing import Any

import pytest

from tests.e2e.conftest import Server, Watch, sign_in
from tests.e2e.test_accessibility import VENDOR, _violations

pytestmark = [pytest.mark.slow, pytest.mark.e2e]
NAME = "Invented association trip"
WIDTHS = (390, 820, 1280, 1920)
_SIDEWAYS = """() => {
  const page = document.documentElement;
  return page.scrollWidth > page.clientWidth + 1;
}"""


@pytest.fixture
def admin(page: Any, server: Server, watch: Watch) -> Any:
    server.set_locale("en")
    page.add_init_script(path=str(VENDOR / "axe.min.js"))
    sign_in(page, server)
    return page


def _look(page: Any, name: str) -> None:
    """Every width without scrolling sideways, no accessibility violation, and a capture."""
    folder = os.environ.get("CAUDAL_SHOTS")
    for width in WIDTHS:
        page.set_viewport_size({"width": width, "height": 900})
        page.wait_for_timeout(150)
        assert not page.evaluate(_SIDEWAYS), (name, width)
        page.evaluate("() => window.scrollTo(0, 0)")
        if folder and width in (390, 1280):  # only to look at them
            page.screenshot(path=f"{folder}/{name}-{width}.png", full_page=True)
    assert _violations(page) == [], name


def _add(server: Server, account: int, day: str, amount: str, text: str) -> None:
    body = {
        "account_id": account, "trade_date": day, "amount": amount, "currency": "EUR",
        "type": "withdrawal" if amount.startswith("-") else "contribution", "description": text,
    }  # fmt: skip
    r = server.harness.call("admin", "POST", "/movements", json_body=body)
    assert r.status_code == 201, r.text


def _pick(page: Any, *texts: str) -> None:
    for text in texts:
        page.locator("tr", has_text=text).locator('input[form="bulk-form"]').first.check()


def test_from_the_movements_to_the_closing(admin: Any, server: Server, watch: Watch) -> None:
    page = admin
    _add(server, 1, "2026-01-05", "1000", "Quillfeather money for the trip")
    _add(server, 1, "2026-01-07", "-620", "Quillfeather hotel")
    _add(server, 1, "2026-01-08", "-330", "Quillfeather bus")

    # a new advance with the selected rows
    page.goto("/movements?search=Quillfeather")
    opener = page.locator('[aria-controls="advance-panel"]')
    assert opener.is_disabled()
    _pick(page, "Quillfeather money", "Quillfeather hotel")
    opener.click()
    page.fill("#advance-name", NAME)
    page.fill("#advance-entity", "Imaginary Association")
    _look(page, "movements-assign-new")
    with page.expect_navigation():
        page.click('#advance-form button[type="submit"]')
    badges = page.locator("tbody .badge", has_text=NAME[:20])
    assert badges.count() == 2

    # the other one, to the advance that exists: the list and its filter stay
    _pick(page, "Quillfeather bus")
    page.locator('[aria-controls="advance-panel"]').click()
    page.select_option("#advance-choice", label="New advance")
    assert page.locator("#advance-name").is_visible()
    page.select_option("#advance-choice", label=f"{NAME} (EUR)")
    assert page.locator("#advance-name").is_hidden()
    _look(page, "movements-assign")
    with page.expect_navigation():
        page.click('#advance-form button[type="submit"]')
    assert badges.count() == 3
    _look(page, "movements-assigned")

    # an own part and the preview of the closing
    with page.expect_navigation():
        badges.first.click()
    url = page.url
    assert page.locator("h1").inner_text() == NAME
    assert "50" in page.locator("#advance-close legend").inner_text()
    own = page.locator("#advance-items tr", has_text="Quillfeather hotel").locator('[name="own"]')
    own.fill("20")
    with page.expect_navigation():
        own.press("Enter")
    assert "70" in page.locator("#advance-close legend").inner_text()
    _look(page, "detail")
    page.check("#close-assume")
    _look(page, "closing")
    page.goto("/advances")
    _look(page, "list")
    for path in ("/", "/networth"):
        page.goto(path)
        page.wait_for_load_state("networkidle")
        _look(page, "summary" if path == "/" else "networth")

    # keeping the difference closes it, and reopening puts it back
    page.goto(url)
    page.check("#close-assume")
    with page.expect_navigation():
        page.click('#advance-close button[type="submit"]')
    assert page.locator("#advance-close").count() == 0
    _look(page, "closed")
    with page.expect_navigation():
        page.click("#advance-reopen button")
    assert "70" in page.locator("#advance-close legend").inner_text()

    # deleting asks first, says how many, and leaves the movements
    asked: list[str] = []

    def dismiss(dialog: Any) -> None:
        asked.append(dialog.message)
        dialog.dismiss()

    page.once("dialog", dismiss)
    page.click("#advance-delete button")
    assert "3 movements" in asked[0]
    assert "930.00" in asked[0]
    page.once("dialog", lambda dialog: dialog.accept())
    with page.expect_navigation():
        page.click("#advance-delete button")
    assert page.url.endswith("/advances")
    page.goto("/movements?search=Quillfeather")
    assert page.locator('tbody input[form="bulk-form"]').count() == 3
    assert badges.count() == 0
    watch.check()
