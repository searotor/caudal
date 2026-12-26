"""Every main screen can be scrolled to its end right after it loads (Safari inside Home
Assistant could not, until the window was resized).

The failure was seen with the system WebKit of macOS on a page inside a frame, and Playwright's
WebKit does not hang it reliably, so two things are checked: the behaviour (with WebKit where a
current build exists, with Chromium otherwise) and the rule of the style sheet that avoids it.
"""

from __future__ import annotations

import platform
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tests.e2e.conftest import Server, sign_in

pytestmark = [pytest.mark.slow, pytest.mark.e2e]

SIZES = ((390, 700), (834, 1000), (1280, 650))
PAGES = (
    "/", "/accounts", "/accounts/1", "/accounts/1/check", "/instruments", "/movements",
    "/cashflow", "/reports", "/forecast", "/networth", "/deposits", "/interest",
    "/reconciliation", "/transfers/candidates", "/settings", "/welcome",
)  # fmt: skip
CSS = Path(__file__).parents[2] / "app" / "web" / "static" / "css"

_STATE = """() => {
  const d = document.documentElement;
  const locked = [d, document.body, document.querySelector('.app'), document.querySelector('main')]
    .filter((e) => getComputedStyle(e).overflowY === 'hidden').map((e) => e.tagName);
  window.scrollTo(0, 1e7);
  return {bar: getComputedStyle(d).overflowY, locked,
          left: d.scrollHeight - d.clientHeight - window.scrollY};
}"""


def test_the_style_sheet_keeps_the_scroll_bar_and_locks_no_height() -> None:
    text = (CSS / "caudal.css").read_text(encoding="utf-8")
    assert "html { overflow-y: scroll; }" in text
    for sheet in CSS.glob("*.css"):
        for line in sheet.read_text(encoding="utf-8").splitlines():
            if line.startswith(("html", "body", ".app", ".content")):
                assert not any(x in line for x in ("overflow: hidden", "height: 100")), line


@pytest.fixture(scope="module")
def engine() -> Iterator[Any]:
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as pw:
        browser = None
        # the frozen WebKit of macOS before 15 does not open pages with this Playwright
        old_mac = platform.system() == "Darwin" and int(platform.mac_ver()[0].split(".")[0]) < 15
        for kind in (pw.chromium,) if old_mac else (pw.webkit, pw.chromium):
            try:
                browser = kind.launch()
                break
            except Exception:  # noqa: BLE001, S112 - not installed: try the next one
                continue
        if browser is None:
            pytest.skip("no browser available")
        yield browser
        browser.close()


@pytest.mark.parametrize("size", SIZES, ids=["phone", "tablet", "desktop"])
def test_every_main_screen_scrolls_to_the_end_after_loading(
    engine: Any, server: Server, size: tuple[int, int]
) -> None:
    server.set_locale("es")
    context = engine.new_context(
        base_url=server.url, viewport={"width": size[0], "height": size[1]}
    )
    try:
        page = context.new_page()
        sign_in(page, server)
        if "/login" in page.url:  # WebKit keeps no Secure cookie over plain http
            pytest.skip("this browser cannot sign in over http")
        failures = []
        for path in PAGES:
            page.goto(path)
            page.wait_for_load_state("networkidle")
            state = page.evaluate(_STATE)
            if state["bar"] != "scroll" or state["locked"] or state["left"] > 2:
                failures.append(f"{path}: {state}")
        assert not failures, "\n".join(failures)
    finally:
        context.close()
