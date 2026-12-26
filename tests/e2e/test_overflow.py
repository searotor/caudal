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


_SIZES = """() => {
  const rows = {};
  for (const e of document.querySelectorAll('.stats:has(.num-long) .stat-value .num')) {
    if (!e.checkVisibility()) continue;
    const top = Math.round(e.closest('.stat').getBoundingClientRect().top);
    const size = parseFloat(getComputedStyle(e).fontSize);
    (rows[top] = rows[top] || []).push(Math.round(size * 10) / 10);
  }
  return Object.values(rows);
}"""


def test_long_amounts_can_be_read_on_a_computer(
    admin_page: Any, server: Server, watch: Watch
) -> None:
    """Six boxes in one row left 12.8 px for the long figures, next to 22.4 px for a short one."""
    for path in ("/", "/networth"):
        admin_page.goto(path)
        admin_page.wait_for_load_state("networkidle")
        admin_page.evaluate(
            "() => document.querySelectorAll('.stats').forEach((s) => {"
            " const n = s.querySelector('.stat-value .num');"
            " if (n) { n.textContent = '345.678,90\\u00a0EUR'; n.classList.add('num-long'); } })"
        )
        for width in (1280, 1440, 1920):
            admin_page.set_viewport_size({"width": width, "height": 900})
            rows = admin_page.evaluate(_SIZES)
            assert rows, path
            for sizes in rows:
                assert min(sizes) >= 17, (path, width, sizes)
                assert max(sizes) - min(sizes) <= 0.5, (path, width, sizes)
            failures = admin_page.evaluate(_OVERFLOW)
            assert not failures, (path, width, failures)
    watch.check()
