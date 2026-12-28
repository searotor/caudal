"""Past prices from a file, on the screen of an instrument (SPEC 16.4.9), with invented data."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.e2e.conftest import Server, Watch, sign_in

pytestmark = [pytest.mark.slow, pytest.mark.e2e]
FOLDER = Path(__file__).resolve().parents[2] / "profiles/community/es/investing"
SAMPLE = (FOLDER / "historico-precios-csv" / "sample.csv").read_bytes().replace(b".2026", b".2015")


def _file(data: bytes) -> list[dict[str, Any]]:
    return [{"name": "historico.csv", "mimeType": "text/csv", "buffer": data}]


def test_from_the_catalog_to_the_preview(page: Any, server: Server, watch: Watch) -> None:
    server.set_locale("es")
    sign_in(page, server)
    page.goto("/instruments")
    page.wait_for_load_state("networkidle")
    link = page.locator("a[href*='/instruments/']:not([href*='export'])").first
    url = link.get_attribute("href") or ""
    page.goto(url)

    page.set_input_files("#ph-file", files=_file(SAMPLE.replace(b"Fecha", b"Cuando")))
    page.click("#ph-submit")  # an unknown header: nothing is guessed
    page.wait_for_selector("#ph-result [data-when=none]:not([hidden])")
    assert page.locator("#ph-list li").count() == 0

    page.set_input_files("#ph-file", files=_file(SAMPLE))
    page.click("#ph-submit")
    page.wait_for_selector("#ph-result [data-when=offered]:not([hidden])")
    page.click('[data-action="price-history-offered"]')
    page.wait_for_url("**/verify")
    page.set_input_files("#trial-file", files=_file(SAMPLE))
    page.click("#trial-submit")
    page.wait_for_selector("#trial-result:not([hidden])")
    page.click("#mark-verified")
    page.wait_for_load_state("networkidle")

    page.goto(url)
    page.set_input_files("#ph-file", files=_file(SAMPLE))
    page.click("#ph-submit")
    page.wait_for_url("**/import/*")
    counts = page.locator("#import-counts").inner_text()
    assert "Precios de:" in counts
    assert "5 nuevos" in counts
    watch.check()
