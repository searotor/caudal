"""Reconciliation screens: overview, detail and the three resolutions for the administrator."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from app.auth.modes import Mode
from app.db import models as m
from tests.api.conftest import Harness
from tests.integration.conftest import baseline, phase4_demo  # noqa: F401 - fixtures
from tests.web.datafix import demo, get_html  # noqa: F401 - fixtures
from tests.web.pagecheck import check_page, links


def _snapshot(h: Harness) -> int:
    with h.services.factory() as s:
        return int(s.scalar(select(m.PositionSnapshot.id).order_by(m.PositionSnapshot.id)) or 1)


def _prefixed(h: Harness, page: Any) -> None:
    base = "/api/hassio_ingress/abcDEF123" if h.mode is Mode.INGRESS else ""
    for href in links(page):
        assert href.startswith("#") or href.startswith(base + "/"), href


def test_overview_and_detail_for_admin(demo: Harness) -> None:  # noqa: F811
    r = get_html(demo, "admin", "/reconciliation")
    _prefixed(demo, check_page(r))
    snap = _snapshot(demo)
    assert f"/reconciliation/{snap}" in r.text and 'data-account-id="' in r.text
    d = get_html(demo, "admin", f"/reconciliation/{snap}")
    _prefixed(demo, check_page(d))
    for action in ("recon-adjust", "recon-review", "recon-opening"):
        assert f'data-action="{action}"' in d.text, action
    assert 'data-snapshot-id="' in d.text and 'id="recon-lines"' in d.text


def test_viewer_sees_the_state_but_no_actions(demo: Harness) -> None:  # noqa: F811
    snap = _snapshot(demo)
    for path in ("/reconciliation", f"/reconciliation/{snap}"):
        r = get_html(demo, "viewer", path)
        check_page(r)
        assert "data-action=" not in r.text
    assert get_html(demo, "guest", "/reconciliation").status_code == 403


def test_a_missing_snapshot_is_an_error_not_a_page(demo: Harness) -> None:  # noqa: F811
    assert get_html(demo, "admin", "/reconciliation/999999").status_code == 404
