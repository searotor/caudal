"""axe-core on the main screens in Spanish and English: no serious or critical violation."""

from __future__ import annotations

import base64
import hashlib
import re
from pathlib import Path
from typing import Any

import pytest

from tests.e2e.conftest import Server, Watch, sign_in

pytestmark = [pytest.mark.slow, pytest.mark.e2e]

VENDOR = Path(__file__).parent / "vendor"
SCREENS = (
    "/",
    "/accounts",
    "/accounts/{account}",
    "/movements",
    "/reconciliation",
    "/reconciliation/{snapshot}",
    "/networth",
    "/assets",
    "/assets/{asset}",
    "/loans",
    "/loans/{loan}",
    "/loans/{loan}#tab-schedule",
    "/loans/{loan}#tab-rates",
    "/loans/{loan}#tab-events",
    "/loans/{loan}#tab-costs",
    "/loans/{loan}/costs/new",
    "/loans/{loan}#tab-links",
    "/loans/links",
    "/indices",
    "/indices/{series}",
    "/cashflow",
    "/cashflow/projection",
    "/categories",
    "/categories/reassign",
    "/movements/review",
    "/categories/rules",
    "/import",
    "/import/pp",
    "/prices/import",
    "/import/{preview_batch}",
    "/import/{preview_batch}/grid",
    "/settings",
    "/instruments/{instrument}",
    "/profiles",
    "/me/password",
    "/cashflow/2025-12",
    "/reports",
    "/reports?tab=category&category_id={category}",
    "/reports?tab=compare",
    "/reports?tab=flow&period=year&ref=2025",
    "/reports?tab=heatmap&period=year&ref=2025",
    "/reports?tab=counterparties&period=year&ref=2025",
    "/reports?tab=networth",
    "/reports?tab=savings_rate",
    "/reports?tab=fixed_variable",
    "/forecast",
    "/forecast/items",
    "/forecast/proposals",
    "/budget",
    "/budget/adjust",
    "/forecast/links",
    "/forecast/calendar",
    "/prices/{instrument}",
    "/settings/providers",
    "/profiles/new",
    "/profiles/catalog",
    "/users",
    "/audit",
    "/export",
    "/backup",
    "/backup/restore",
)
RUN = "(options) => axe.run(document, options)"


def test_vendored_axe_matches_its_recorded_hash() -> None:
    digest = base64.b64encode(hashlib.sha384((VENDOR / "axe.min.js").read_bytes()).digest())
    assert digest.decode() in (VENDOR / "VENDOR.md").read_text(encoding="utf-8")


def _violations(page: Any) -> list[str]:
    result = page.evaluate(
        RUN, {"runOnly": {"type": "tag", "values": ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]}}
    )
    assert len(result["passes"]) > 10, "axe did not run its rules"
    out = []
    for v in result["violations"]:
        if v["impact"] in ("serious", "critical"):
            nodes = "; ".join(n["target"][-1] if n["target"] else "" for n in v["nodes"][:4])
            out.append(f"{v['id']} ({v['impact']}): {v['help']} -> {nodes}")
    return out


@pytest.mark.parametrize("locale", ["es", "en"])
def test_main_screens_have_no_serious_accessibility_violations(
    page: Any, server: Server, watch: Watch, locale: str
) -> None:
    server.set_locale(locale)
    # An init script is installed through the protocol, so the strict CSP does not block it
    # (``add_script_tag`` would be refused: no inline scripts).
    page.add_init_script(path=str(VENDOR / "axe.min.js"))
    # the login screen first, before signing in
    page.goto("/login")
    page.wait_for_load_state("networkidle")
    failures = [f"/login: {v}" for v in _violations(page)]
    sign_in(page, server)
    for template in SCREENS:
        path = template.format(**server.ids)
        page.goto(path)
        page.wait_for_load_state("networkidle")
        failures += [f"{path}: {v}" for v in _violations(page)]
    # the import preview, with its table of rows
    raw = (server.demo_dir / "banco_cuenta_corriente.csv").read_bytes().decode("iso-8859-1")
    lines = []
    for line in raw.splitlines():
        cols = line.split(";")
        if len(cols) >= 9 and re.fullmatch(r"\d\d\.\d\d\.\d{4}", cols[0]):
            cols[2] = "A" + cols[2]
        lines.append(";".join(cols))
    page.goto("/import")
    page.set_input_files(
        "#import-file",
        files=[
            {
                "name": "a11y.csv",
                "mimeType": "text/csv",
                "buffer": "\n".join(lines).encode("iso-8859-1"),
            }
        ],
    )
    page.select_option(
        "#import-profile",
        page.locator("#import-profile option", has_text="orriente").first.get_attribute("value"),
    )
    page.click("#import-submit")
    page.wait_for_url(re.compile(r"/import/\d+\?rows_offset=0"))
    page.wait_for_load_state("networkidle")
    failures += [f"import preview: {v}" for v in _violations(page)]
    page.click("[data-action=discard]")
    page.wait_for_url(re.compile(r"/import$"))
    assert not failures, "\n".join(failures)
    watch.check()
