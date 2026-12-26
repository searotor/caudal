"""Phone and tablet widths: no page scrolls sideways and no amount leaves its box."""

from __future__ import annotations

from typing import Any

import pytest

from tests.e2e.conftest import Server, Watch

pytestmark = [pytest.mark.slow, pytest.mark.e2e]

# A phone, and a tablet upright and on its side, with and without the Home Assistant menu.
WIDTHS = (390, 768, 854, 1024, 1194)
PAGES = (
    "/", "/accounts", "/accounts/1", "/accounts/1/check", "/instruments", "/networth",
    "/reports?tab=savings_rate", "/interest", "/interest/list",
)  # fmt: skip

# The app's own amounts are six figures and more here: each value is lengthened in the page,
# which keeps the shared demo database as the other tests expect it.
_STRETCH = """() => {
  for (const e of document.querySelectorAll('.stat-value .num, .stat-value.num')) {
    const code = e.textContent.trim().split('\\u00a0')[1] || '';
    e.textContent = '12.345.678,90\\u00a0' + code;
    e.classList.add('num-long');
  }
}"""

_OVERFLOW = """() => {
  const out = [];
  const page = document.documentElement;
  if (page.scrollWidth > page.clientWidth + 1) out.push('the page scrolls sideways');
  for (const value of document.querySelectorAll('.stat-value .num, .stat-value.num')) {
    const box = value.closest('.stat, .card');
    if (value.checkVisibility() && box
        && value.getBoundingClientRect().right > box.getBoundingClientRect().right + 1)
      out.push('out of its box: ' + value.textContent);
  }
  return out;
}"""


def test_nothing_overflows_on_tablet_widths(admin_page: Any, server: Server, watch: Watch) -> None:
    failures: list[str] = []
    for path in PAGES:
        admin_page.goto(path)
        admin_page.wait_for_load_state("networkidle")
        admin_page.evaluate(_STRETCH)
        for width in WIDTHS:
            admin_page.set_viewport_size({"width": width, "height": 900})
            admin_page.wait_for_timeout(250)  # the charts follow the new width
            failures += [f"{path} at {width}: {x}" for x in admin_page.evaluate(_OVERFLOW)]
    assert not failures, "\n".join(failures)
    watch.check()
