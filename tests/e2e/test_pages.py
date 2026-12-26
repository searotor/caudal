"""Every screen of SPEC 10, in Spanish and English, with the browser watching for problems."""

from __future__ import annotations

from typing import Any

import pytest

from tests.e2e.conftest import Server, Watch, sign_in
from tests.e2e.pages import PAGES

pytestmark = [pytest.mark.slow, pytest.mark.e2e]

CANVAS_NONEMPTY = """
(canvas) => {
  const ctx = canvas.getContext('2d');
  const data = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
  for (let i = 3; i < data.length; i += 4) { if (data[i] !== 0) return true; }
  return false;
}
"""


def _visit(page: Any, path: str, watch: Watch) -> list[str]:
    before = len(watch.problems)
    page.goto(path)
    page.wait_for_load_state("networkidle")
    if page.locator("h1").count() < 1:
        watch.add("no h1")
    csp = page.evaluate("window.__csp")
    if csp:
        watch.add(f"CSP violation on {path}: {csp}")
    for i in range(page.locator("canvas").count()):
        canvas = page.locator("canvas").nth(i)
        if canvas.is_visible() and not canvas.evaluate(CANVAS_NONEMPTY):
            watch.add(f"empty canvas #{i} on {path}")
    return [f"{path}: {p}" for p in watch.problems[before:]]


@pytest.mark.parametrize("locale", ["es", "en"])
def test_every_page_loads_clean(page: Any, server: Server, watch: Watch, locale: str) -> None:
    server.set_locale(locale)
    sign_in(page, server)
    failures: list[str] = []
    for template in PAGES:
        path = template.format(**server.ids)
        failures += _visit(page, path, watch)
        lang = page.evaluate("document.documentElement.lang")
        if lang != locale:
            failures.append(f"{path}: lang={lang!r}, expected {locale!r}")
    assert not failures, "\n".join(failures)
