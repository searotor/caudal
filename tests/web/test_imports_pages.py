"""Import screens: list, preview with the proposed category per row (criterion 9-6), decisions
and the result page. Both modes, admin and viewer."""

from __future__ import annotations

import re
from typing import Any

import pytest
from sqlalchemy import select

from app.auth.modes import Mode
from app.db import models as m
from tests.api.conftest import Harness
from tests.integration.conftest import baseline, phase4_demo  # noqa: F401 - fixtures
from tests.web.datafix import HTML, JSON, demo, get_html, in_english  # noqa: F401 - fixture
from tests.web.pagecheck import check_page, links


def _base(h: Harness) -> str:
    return "/api/hassio_ingress/abcDEF123" if h.mode is Mode.INGRESS else ""


def _all_links_prefixed(h: Harness, page: Any) -> None:
    base = _base(h)
    for href in links(page):
        if href.startswith("#"):
            continue
        assert href.startswith(base + "/"), href


def _fresh_file(baseline: Any) -> bytes:  # noqa: F811
    """The demo current-account statement with every reference changed: all rows are new."""
    raw = (baseline.world.out / "banco_cuenta_corriente.csv").read_bytes().decode("iso-8859-1")
    out = []
    for line in raw.splitlines():
        cols = line.split(";")
        if len(cols) >= 9 and re.fullmatch(r"\d\d\.\d\d\.\d{4}", cols[0]):
            cols[2] = "N" + cols[2]
        out.append(";".join(cols))
    return "\n".join(out).encode("iso-8859-1")


def _profile_id(h: Harness, contains: str) -> int:
    with h.services.factory() as s:
        for p in s.scalars(select(m.ImportProfile)):
            if contains in p.name:
                return int(p.id)
    raise AssertionError(contains)


@pytest.mark.usefixtures("in_english")
def test_import_index_for_admin_and_blocked_for_viewer(demo: Harness) -> None:  # noqa: F811
    r = get_html(demo, "admin", "/import")
    page = check_page(r)
    _all_links_prefixed(demo, page)
    assert 'id="import-upload"' in r.text and "Step 1" in r.text
    assert 'name="file"' in r.text and 'for="import-file"' in r.text  # labelled
    assert get_html(demo, "viewer", "/import").status_code == 403
    assert get_html(demo, "guest", "/import").status_code == 403


@pytest.mark.usefixtures("in_english")
def test_preview_shows_category_per_row_totals_and_uncategorized(
    demo: Harness,  # noqa: F811
    baseline: Any,  # noqa: F811
) -> None:
    # two rules so that some rows get a category and some do not
    for body in (
        {"field": "description", "op": "starts_with", "value": "Nomina mensual",
         "category_id": 1, "sign": "positive"},
        {"field": "description", "op": "starts_with", "value": "Recibo alquiler",
         "category_id": 8, "sign": "negative"},
    ):  # fmt: skip
        r = demo.call("admin", "POST", "/categories/rules", json_body=body, headers=JSON)
        assert r.status_code == 201, r.text
    pid = _profile_id(demo, "cuenta corriente")
    r = demo.call(
        "admin", "POST", "/import/upload", data={"profile_id": str(pid)},
        files={"file": ("x.csv", _fresh_file(baseline), "text/csv")}, headers=JSON,
    )  # fmt: skip
    assert r.status_code == 200, r.text
    preview = r.json()
    batch = preview["batch_id"]
    assert preview["counts"]["ok"] > 0 and preview["categorizable"] > 0
    assert preview["uncategorized"] > 0 and preview["category_totals"]

    page_r = get_html(demo, "admin", f"/import/{batch}?rows_offset=0")
    page = check_page(page_r)
    _all_links_prefixed(demo, page)
    html = page_r.text
    assert 'id="import-categories"' in html
    # totals by category and currency, and the uncategorized count
    assert 'id="uncategorized-count"' in html
    assert f">{preview['uncategorized']}<" in html
    for key in preview["category_totals"]:
        cat, _, ccy = key.partition("|")
        assert ccy in html
        if cat:
            assert f'data-category-id="{cat}"' in html
    # a category (or "uncategorized") and an override control on each row
    rows = demo.call("admin", "GET", f"/import/{batch}?rows_offset=0", headers=JSON).json()["rows"]
    assert rows
    assert html.count('class="category-override"') == len(rows)
    assert 'data-category-id="1"' in html  # salary rows proposed by the rule
    assert "Uncategorized" in html
    # sections of step 2
    for marker in ("import-counts", "import-confirm", "import-types", "import-reconciliation"):
        assert f'id="{marker}"' in html, marker
    assert 'data-action="apply-decisions"' in html and 'data-action="discard"' in html
    # no rows block without the offset, with a link to show them
    plain = get_html(demo, "admin", f"/import/{batch}")
    check_page(plain)
    assert "rows_offset=0" in plain.text and 'class="category-override"' not in plain.text
    assert get_html(demo, "viewer", f"/import/{batch}").status_code == 403

    # the dedupe acknowledgement and the discard
    dup = demo.call(
        "admin", "POST", "/import/upload", data={"profile_id": str(pid)},
        files={"file": ("y.csv", (baseline.world.out / "banco_cuenta_corriente.csv").read_bytes(),
                        "text/csv")}, headers=JSON,
    )  # fmt: skip
    dup_batch = dup.json()["batch_id"]
    dup_html = get_html(demo, "admin", f"/import/{dup_batch}?rows_offset=0")
    check_page(dup_html)
    assert "W_DEDUPE_HIGH" in dup_html.text and 'id="ack-dedupe"' in dup_html.text
    assert "disabled" in dup_html.text  # cannot confirm before acknowledging
    for b in (batch, dup_batch):
        assert demo.call("admin", "POST", f"/import/{b}/discard", json_body={}).status_code == 200


def test_committed_batch_page_offers_revert(demo: Harness) -> None:  # noqa: F811
    with demo.services.factory() as s:
        committed = s.scalar(
            select(m.ImportBatch.id).where(m.ImportBatch.status == m.BatchStatus.COMMITTED)
        )
    r = get_html(demo, "admin", f"/import/{committed}")
    check_page(r)
    assert 'data-action="rollback"' in r.text
    listing = get_html(demo, "admin", "/import")
    assert 'data-action="rollback"' in listing.text


def test_preview_texts_from_the_file_are_escaped(demo: Harness, baseline: Any) -> None:  # noqa: F811
    raw = _fresh_file(baseline).decode("iso-8859-1")
    evil = raw.replace("Nomina mensual", "<img src=x onerror=alert(1)>", 1)
    pid = _profile_id(demo, "cuenta corriente")
    r = demo.call(
        "admin", "POST", "/import/upload", data={"profile_id": str(pid)},
        files={"file": ("e.csv", evil.encode("iso-8859-1"), "text/csv")}, headers=JSON,
    )  # fmt: skip
    batch = r.json()["batch_id"]
    page = get_html(demo, "admin", f"/import/{batch}?rows_offset=0")
    check_page(page)
    assert "<img src=x" not in page.text
    demo.call("admin", "POST", f"/import/{batch}/discard", json_body={})


@pytest.mark.parametrize("who", ["viewer", "guest"])
def test_import_json_stays_closed(demo: Harness, who: str) -> None:  # noqa: F811
    assert demo.call(who, "GET", "/import", headers=JSON).status_code == 403
