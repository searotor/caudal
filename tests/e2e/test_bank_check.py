"""The check with the bank in the browser: typed figure kept, the rest accepted in one click."""

from __future__ import annotations

from typing import Any

import pytest

from tests.e2e.conftest import Server, Watch, sign_in

pytestmark = [pytest.mark.slow, pytest.mark.e2e]

JSON = {"Accept": "application/json"}


def test_accept_all_units(page: Any, server: Server, watch: Watch) -> None:
    server.set_locale("es")
    sign_in(page, server)
    accounts = page.request.get("/accounts", headers=JSON).json()["accounts"]
    for account in accounts:
        page.goto(f"/accounts/{account['id']}/check")
        if page.locator("input[data-computed]").count() > 1:
            break
    fields = page.locator("input[data-computed]")
    rows = fields.count()
    assert rows > 1
    assert page.locator("#check-bank h2").inner_text() == "Comparar con tu banco o broker"
    fields.first.fill("1,5")
    page.click('[data-action="check-accept"]')
    page.wait_for_url("**/reconciliation/*")
    note = page.locator("#recon-bulk").inner_text()
    assert str(rows - 1) in note
    assert "se ha dejado como se escribió" in note
    assert page.get_by_text("Aceptado en bloque").count() == rows - 1
    watch.check()
