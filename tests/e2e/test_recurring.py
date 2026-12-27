"""Recurring expenses in the browser: review one and undo, at every width."""

from __future__ import annotations

from typing import Any

import pytest

from tests.e2e.conftest import Server, Watch, sign_in
from tests.e2e.test_accessibility import VENDOR
from tests.e2e.test_advances import _add, _look

pytestmark = [pytest.mark.slow, pytest.mark.e2e]
NAME = "Quillfeather gym"


@pytest.fixture
def admin(page: Any, server: Server, watch: Watch) -> Any:
    server.set_locale("en")
    page.add_init_script(path=str(VENDOR / "axe.min.js"))
    sign_in(page, server)
    return page


def test_review_and_undo(admin: Any, server: Server, watch: Watch) -> None:
    page = admin
    for month in range(7, 13):
        _add(server, 1, f"2025-{month:02d}-05", "-35", NAME)
        _add(server, 1, f"2025-{month:02d}-09", "-9.99" if month < 12 else "-10.99",
             "Quillfeather music")  # fmt: skip

    page.goto("/budget/recurring")
    row = page.locator("tr", has_text=NAME)
    _look(page, "recurring")

    row.locator("summary").click()
    _look(page, "recurring-review")
    with page.expect_navigation():
        row.get_by_role("button", name="I am going to cancel it").click()
    assert row.locator(".badge", has_text="I am going to cancel it").is_visible()
    with page.expect_navigation():
        row.get_by_role("button", name="Undo").click()
    assert row.locator("summary").is_visible()
