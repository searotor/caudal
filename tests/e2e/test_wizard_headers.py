"""The profile wizard with a two-row header, driven through the real screens (invented data)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from tests.e2e.conftest import Server, Watch, sign_in, wait_js
from tests.imports.test_assistant_headers import BOTTOM, DATA, FIELDS, NAMES, TOP, _csv, _xlsx

pytestmark = [pytest.mark.slow, pytest.mark.e2e]

_HEADERS_JS = (
    "() => [...document.querySelectorAll('#wiz-columns tbody tr td:nth-child(2)')]"
    ".map((td) => td.textContent)"
)


@pytest.mark.parametrize("suffix", ["csv", "xlsx"])
def test_wizard_two_row_header(
    page: Any, server: Server, watch: Watch, tmp_path: Path, suffix: str
) -> None:
    server.set_locale("en")
    sign_in(page, server)
    lines = [TOP, BOTTOM, *DATA]
    sample = tmp_path / f"invented.{suffix}"
    sample.write_bytes(_csv(lines) if suffix == "csv" else _xlsx(lines, ("C1:D1",)))

    page.goto("/profiles/new")
    page.set_input_files("#wiz-file", str(sample))
    page.select_option("#wiz-kind", "cash")
    page.click("#wiz-analyze")
    page.wait_for_selector("#wiz-sheet", state="visible")
    assert page.input_value("#wiz-headerrows") == "2"
    page.click(".wiz-step[data-step='2'] [data-action='wiz-next']")

    # choosing the rows by hand reads the column names again
    with page.expect_response(lambda r: r.url.endswith("/profiles/new")):
        page.select_option("#wiz-headerrows", "1")
    wait_js(page, f"() => ({_HEADERS_JS})().indexOf('{NAMES[2]}') === -1")
    page.fill("#wiz-headerrow", "1")
    with page.expect_response(lambda r: r.url.endswith("/profiles/new")):
        page.select_option("#wiz-headerrows", "2")
    wait_js(page, f"() => ({_HEADERS_JS})().indexOf('{NAMES[2]}') !== -1")
    assert page.evaluate(_HEADERS_JS) == NAMES

    page.click(".wiz-step[data-step='3'] [data-action='wiz-next']")
    for index, field in enumerate(FIELDS, 1):
        page.select_option(f"#wiz-col-{index}", field)
    for step in (4, 5):
        page.click(f".wiz-step[data-step='{step}'] [data-action='wiz-next']")
    page.select_option("#wiz-otherwise", "by_sign")
    page.click(".wiz-step[data-step='6'] [data-action='wiz-next']")
    page.fill("#wiz-name", f"Invented two rows {suffix}")
    page.click("[data-action='wiz-test']")
    page.wait_for_selector("#wiz-result dl")
    facts = page.locator("#wiz-result dd").all_inner_texts()
    assert facts == ["2", "0", "0"]  # rows read, ignored, with errors
    page.click(".wiz-step[data-step='7'] button[type=submit]")
    page.wait_for_url(re.compile(r"/profiles/\d+/verify"))  # saved unverified
    watch.check()
