"""The "File" tab in a real browser (SPEC 13, row 8b, criteria 10 and 17)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from app.imports.grid import copy_guard
from tests.e2e import grid_file
from tests.e2e.conftest import Server, Watch, wait_js
from tests.fixtures import grid_data

pytestmark = [pytest.mark.slow, pytest.mark.e2e]

ROOT = Path(__file__).resolve().parents[2]
AXE = ROOT / "tests" / "e2e" / "vendor" / "axe.min.js"


@pytest.fixture
def batch(server: Server, request: pytest.FixtureRequest) -> Iterator[int]:
    tag = f"G{abs(hash(request.node.name)) % 10**6}-"
    batch_id = grid_file.upload(server.harness, server.demo_dir, tag)
    yield batch_id
    # leave the shared database as it was
    for action in ("discard", "rollback"):
        server.harness.call("admin", "POST", f"/import/{batch_id}/{action}", json_body={})


def _open(page: Any, batch_id: int) -> None:
    page.goto(f"/import/{batch_id}/grid")
    page.locator("td.grid-cell").first.wait_for()


def _active(page: Any, selector: str) -> None:
    wait_js(page, "(s) => document.activeElement && document.activeElement.matches(s)", selector)


def _axe(page: Any) -> list[str]:
    # through the DevTools protocol: the strict CSP refuses an injected <script>
    cdp = page.context.new_cdp_session(page)
    cdp.send("Runtime.evaluate", {"expression": AXE.read_text(encoding="utf-8")})
    result = page.evaluate(
        "(o) => axe.run(document, o)",
        {"runOnly": {"type": "tag", "values": ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]}},
    )
    return [
        f"{v['id']}: {v['nodes'][0]['target']}"
        for v in result["violations"]
        if v["impact"] in ("serious", "critical")
    ]


def test_hostile_cells_are_text_and_the_copy_guard_matches(
    admin_page: Any, server: Server, watch: Watch, batch: int
) -> None:
    page = admin_page
    page.goto(f"/import/{batch}")
    scripts = page.locator("script").count()
    _open(page, batch)
    texts = page.locator("td.grid-cell .cell-text").all_inner_texts()
    for value in grid_file.HOSTILE:
        assert value in texts
    assert page.locator(".grid-wrap script, .grid-wrap a, .grid-wrap img").count() == 0
    assert page.locator("script").count() <= scripts + 2  # the config block and import_grid.js
    for case in grid_data.COPY_GUARD_CASES:
        got = page.evaluate("(t) => window.CaudalGrid.copyGuard(t)", case["input"])
        assert got == case["output"], case
    # and agrees with the server on the awkward corners the table may not list
    extra = ["-1+1", "-2+3+cmd|' /C calc'!A0", " =1+1", " -5", "\xa0@x", "-1\n", "-.x", "-,"]
    for text in extra:
        got = page.evaluate("(t) => window.CaudalGrid.copyGuard(t)", text)
        assert got == copy_guard(text), repr(text)
    # copying a hostile cell goes out with the apostrophe
    page.locator("td.grid-cell", has_text="=SUMA(A1:A3)").click()
    copied = page.evaluate(
        "() => { const d = new DataTransfer(); document.activeElement.dispatchEvent("
        "new ClipboardEvent('copy', {clipboardData: d, bubbles: true, cancelable: true}));"
        " return d.getData('text/plain'); }"
    )
    assert copied == "'=SUMA(A1:A3)"
    watch.check()


def test_keyboard_only_fix_apply_undo_redo_and_confirm(
    admin_page: Any, server: Server, watch: Watch, batch: int
) -> None:
    page = admin_page
    _open(page, batch)
    page.keyboard.press("F8")
    _active(page, "td.cell-error")
    page.keyboard.press("Enter")
    page.keyboard.press("ControlOrMeta+a")
    page.keyboard.type(grid_file.GOOD_DATE)
    page.keyboard.press("Enter")
    assert page.locator("td.cell-pending").count() == 1
    assert page.locator("[data-action=confirm]").is_disabled()
    page.keyboard.press("Control+Enter")
    page.locator('.grid-diff-group[data-group="fixed"]').wait_for()
    assert page.locator('.grid-diff-summary[aria-live="polite"]').inner_text().startswith("1 ")
    assert not _axe(page)

    def shows(text: str) -> None:
        wait_js(
            page,
            "(t) => [...document.querySelectorAll('.cell-text')].some(n => n.textContent === t)",
            text,
        )
        wait_js(page, "() => !document.querySelector('.grid-apply[aria-busy]')")

    _active(page, "td.grid-cell")
    with page.expect_response(lambda r: r.url.split("?")[0].endswith(f"/import/{batch}")):
        page.keyboard.press("Control+z")
    shows(grid_file.BAD_DATE)
    _active(page, "td.grid-cell")
    # the summary and the confirm card are reloaded after each applied request: wait for it
    with page.expect_response(lambda r: r.url.split("?")[0].endswith(f"/import/{batch}")):
        page.keyboard.press("Control+Shift+z")
    shows(grid_file.GOOD_DATE)
    wait_js(page, "() => !document.querySelector('.htmx-request, .htmx-swapping, .htmx-settling')")

    ack = page.locator("#ack-dedupe")
    assert ack.count() == 0, "the invented rows are new"
    button = page.locator("[data-action=confirm]")
    for _ in range(80):
        page.keyboard.press("Tab")
        if button.evaluate("(b) => b === document.activeElement"):
            break
    else:
        raise AssertionError("Confirm cannot be reached with Tab")
    with page.expect_navigation():
        page.keyboard.press("Enter")
    assert page.locator('[data-action="rollback"]').count() == 1
    watch.check()


def test_a_link_to_a_row_asks_for_the_page_around_it(
    admin_page: Any, server: Server, watch: Watch, batch: int
) -> None:
    page = admin_page
    page.goto(f"/import/{batch}")
    link = page.locator("a[data-goto-row]").first
    row = link.get_attribute("data-goto-row")
    with page.expect_response(lambda r: f"around={row}" in r.url) as around:
        link.click()
    body = around.value.json()
    assert any(str(r["key"]) == row for r in body["rows"])
    assert body["field_columns"][str(body["sheet"])]["date"] == [1]
    _active(page, f'tr[data-key="{row}"] td.grid-cell')
    assert "Fecha" in page.locator("table.grid-table thead th").nth(1).inner_text()
    watch.check()


def test_edit_and_delete_on_a_phone(
    admin_page: Any, server: Server, watch: Watch, batch: int
) -> None:
    page = admin_page
    page.set_viewport_size({"width": 375, "height": 740})
    _open(page, batch)
    page.locator("td.grid-cell", has_text=grid_file.BAD_DATE).click()
    size = page.locator('[data-grid="editor-cancel"]').bounding_box()
    assert size is not None
    assert min(size["height"], size["width"]) >= 44
    page.fill("#grid-editor-input", grid_file.GOOD_DATE)
    page.click('[data-grid="editor-save"]')
    page.locator('.grid-diff-group[data-group="fixed"]').wait_for()  # applied on its own
    page.on("dialog", lambda dialog: dialog.accept())
    page.locator("td.grid-cell", has_text="@x").click()
    rows = page.locator("table.grid-table tbody tr[data-key]").count()
    page.click(".grid-row-menu summary")
    page.click('.grid-row-menu [data-grid="delete-rows"]')
    page.click('[data-grid="apply"]')
    wait_js(
        page,
        "(n) => document.querySelectorAll('table.grid-table tbody tr[data-key]').length === n",
        rows - 1,
    )
    assert page.evaluate("document.documentElement.scrollWidth") <= 375
    assert not _axe(page)
    watch.check()


def test_a_reload_after_switching_to_the_summary_stays_on_the_summary(
    admin_page: Any, server: Server, watch: Watch, batch: int
) -> None:
    # A decision in the summary (accepting a transfer, for instance) reloads the page: it must
    # come back to the summary, not to the File tab the page was opened on.
    page = admin_page
    _open(page, batch)
    page.locator('a[data-tab="summary"]').click()
    wait_js(page, "(id) => location.pathname.endsWith('/import/' + id)", batch)
    assert page.locator("#import-summary").is_visible()
    page.reload()
    page.locator("#import-summary").wait_for()
    assert page.locator("#import-summary").is_visible()
    assert page.locator("#import-file").is_hidden()
    page.locator('a[data-tab="file"]').click()
    wait_js(page, "(id) => location.pathname.endsWith('/import/' + id + '/grid')", batch)
