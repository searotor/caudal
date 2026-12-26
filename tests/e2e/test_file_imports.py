"""Portfolio Performance and price CSV imports through the real interface (invented data)."""

from __future__ import annotations

import re
from typing import Any

import pytest
from sqlalchemy import select

from app.db import models as m
from tests.e2e.conftest import Server, Watch, sign_in
from tests.e2e.test_accessibility import VENDOR, _violations
from tests.imports.pp_support import Doc

pytestmark = [pytest.mark.slow, pytest.mark.e2e]


@pytest.fixture
def admin(page: Any, server: Server, watch: Watch) -> Any:
    server.set_locale("es")
    page.add_init_script(path=str(VENDOR / "axe.min.js"))
    sign_in(page, server)
    return page


def _pp_file() -> bytes:
    doc = Doc()
    sec = doc.security("Fondo inventado E2E", isin="QZ00000E2E01", prices=(("2024-01-02", 10**9),))
    cash = doc.account("Caja E2E")
    portfolio = doc.portfolio("Cartera E2E", cash)
    doc.cash(cash, "DEPOSIT", "2024-01-01T09:00", 100_000)
    doc.trade(portfolio, cash, sec, "BUY", "2024-01-02T09:00", 50_000, 500_000_000)
    doc.delivery(portfolio, sec, "DELIVERY_INBOUND", "2024-01-03T09:00", 10_000, 100_000_000)
    return doc.bytes()


def _upload(page: Any, url: str, selector: str, name: str, data: bytes) -> None:
    page.goto(url)
    page.wait_for_load_state("networkidle")
    page.set_input_files(selector, files=[{"name": name, "mimeType": "text/plain", "buffer": data}])
    page.click("main form button[type=submit]")
    page.wait_for_url(re.compile(r"/import/\d+$"))
    page.wait_for_load_state("networkidle")


def test_portfolio_performance_flow(admin: Any, watch: Watch) -> None:
    page = admin
    _upload(page, "/import/pp", "#pp-file", "book.xml", _pp_file())
    assert _violations(page) == []
    accounts = page.locator("[data-pp-account]")
    assert accounts.count() == 2
    for n in range(2):
        box = accounts.nth(n)
        box.locator("[data-role=institution]").select_option("new")
        box.locator("[data-role=institution-name]").fill("Entidad E2E")
    security = page.locator("[data-pp-security]")
    assert security.locator("[data-role=target]").input_value() == "new"
    assert security.locator("[data-role=new-fields]").is_visible()
    security.locator("[data-role=kind]").select_option("fund")
    page.click("[data-action=pp-deliveries-all][data-kind=transfer]")
    with page.expect_navigation():
        page.click("[data-action=pp-confirm]")
    page.wait_for_selector("#import-result")
    assert "Movimientos importados" in page.inner_text("#import-result") or (
        "Movements imported" in page.inner_text("#import-result")
    )
    watch.check()


def test_price_csv_flow(admin: Any, server: Server, watch: Watch) -> None:
    page = admin
    with server.harness.services.factory() as s:
        ins = next(i for i in s.scalars(select(m.Instrument)) if i.isin and i.isin[:2] == "QZ")
        isin, ccy = ins.isin, ins.currency
    data = f"instrument;date;price;currency\n{isin};2019-02-04;10.5;{ccy}\n".encode()
    _upload(page, "/prices/import", "#price-file", "prices.csv", data)
    assert page.locator("#price-instruments tbody tr").count() == 1
    assert _violations(page) == []
    # cancel first, then upload again and apply
    page.click("[data-action=discard]")
    page.wait_for_url(re.compile(r"/import$"))
    _upload(page, "/prices/import", "#price-file", "prices.csv", data)
    with page.expect_navigation():
        page.click("[data-action=confirm]")
    page.wait_for_selector("#import-result .badge")
    watch.check()
