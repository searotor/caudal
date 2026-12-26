"""Prices screen of an instrument: series page and the sources panel."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from app.auth.modes import Mode
from app.db import models as m
from tests.api.conftest import Harness
from tests.integration.conftest import baseline, phase4_demo  # noqa: F401 - fixtures
from tests.web.datafix import JSON, demo, get_html  # noqa: F401 - fixtures
from tests.web.pagecheck import check_page, links


def _prefixed(h: Harness, page: Any) -> None:
    base = "/api/hassio_ingress/abcDEF123" if h.mode is Mode.INGRESS else ""
    for href in links(page):
        assert href.startswith("#") or href.startswith(base + "/"), href


def _instrument(h: Harness) -> int:
    with h.services.factory() as s:
        return int(s.scalar(select(m.Instrument.id).order_by(m.Instrument.id)) or 1)


def test_price_series_page_has_the_sources_panel(demo: Harness) -> None:  # noqa: F811
    iid = _instrument(demo)
    with demo.services.factory.begin() as s:
        s.merge(
            m.InstrumentPriceSource(
                instrument_id=iid, provider="yahoo", provider_symbol="QZ1.DE", priority=1,
                enabled=True,
            )
        )  # fmt: skip
    r = get_html(demo, "admin", f"/prices/{iid}")
    _prefixed(demo, check_page(r))
    assert 'id="price-sources"' in r.text and 'id="price-manual"' in r.text
    assert "QZ1.DE" in r.text
    assert "Pending confirmation" in r.text or "Pendiente" in r.text
    for action in ("source-toggle", "source-remove", "prices-refresh"):
        assert f'data-action="{action}"' in r.text, action
    assert 'id="source-provider"' in r.text and 'for="source-provider"' in r.text
    viewer = get_html(demo, "viewer", f"/prices/{iid}")
    check_page(viewer)
    assert "data-action=" not in viewer.text and 'id="price-manual"' not in viewer.text
    assert get_html(demo, "guest", f"/prices/{iid}").status_code == 403


def test_instrument_page_includes_the_panel_once_the_partial_exists(demo: Harness) -> None:  # noqa: F811
    iid = _instrument(demo)
    r = get_html(demo, "admin", f"/instruments/{iid}")
    check_page(r)
    assert r.text.count('id="price-sources"') == 1
    assert r.text.count('id="page-i18n"') == 1


def test_review_prices_can_be_accepted_from_the_panel(demo: Harness) -> None:  # noqa: F811
    iid = _instrument(demo)
    with demo.services.factory.begin() as s:
        row = s.scalars(
            select(m.Price).where(m.Price.instrument_id == iid).order_by(m.Price.on_date.desc())
        ).first()
        assert row is not None
        row.needs_review = True
        pid = row.id
    r = get_html(demo, "admin", f"/prices/{iid}")
    check_page(r)
    assert 'id="price-review"' in r.text and f'data-id="{pid}"' in r.text
    assert (
        demo.call(
            "admin", "POST", f"/prices/review/{pid}/accept", json_body={}, headers=JSON
        ).status_code
        == 200
    )


def test_a_held_run_of_prices_can_be_accepted_at_once(demo: Harness) -> None:  # noqa: F811
    iid = _instrument(demo)
    with demo.services.factory.begin() as s:
        rows = s.scalars(
            select(m.Price).where(m.Price.instrument_id == iid).order_by(m.Price.on_date.desc())
        ).all()[:3]
        assert len(rows) == 3
        for row in rows:
            row.needs_review = True
        first, last = rows[-1], rows[0]
        first_id, last_date = first.id, last.on_date.isoformat()
    r = get_html(demo, "admin", f"/prices/{iid}")
    check_page(r)
    assert f'data-through="{last_date}"' in r.text
    resp = demo.call(
        "admin",
        "POST",
        f"/prices/review/{first_id}/accept",
        json_body={"through": last_date},
        headers=JSON,
    )
    assert resp.status_code == 200 and resp.json()["accepted"] == 3
    with demo.services.factory() as s:
        held = s.scalar(
            select(m.Price.id).where(m.Price.instrument_id == iid, m.Price.needs_review.is_(True))
        )
    assert held is None
