"""Profile screens: list, editor, verification, wizard and the community catalog."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from app.auth.modes import Mode
from app.db import models as m
from tests.api.conftest import Harness, build_harness
from tests.imports import catalog_fixtures as fx
from tests.integration.conftest import baseline, phase4_demo  # noqa: F401 - fixtures
from tests.web.datafix import JSON, demo, get_html, in_english  # noqa: F401 - fixtures
from tests.web.pagecheck import check_page, links

STATIC = Path(__file__).resolve().parents[2] / "app" / "web" / "static"


def _base(h: Harness) -> str:
    return "/api/hassio_ingress/abcDEF123" if h.mode is Mode.INGRESS else ""


def _prefixed(h: Harness, page: Any) -> None:
    for href in links(page):
        assert href.startswith("#") or href.startswith(_base(h) + "/"), href


@pytest.fixture(params=[Mode.INGRESS, Mode.STANDALONE], ids=["ha", "sa"])
def catalog_app(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Harness]:
    root = tmp_path / "community"
    root.mkdir()
    fx.write_a(root)
    fx.write_b(root)
    h = build_harness(tmp_path / "data", request.param, app_options={"catalog_root": root})
    yield h
    h.services.engine.dispose()


def _profile(h: Harness, **where: Any) -> m.ImportProfile:
    with h.services.factory() as s:
        row = s.scalars(select(m.ImportProfile).filter_by(**where)).first()
        assert row is not None
        s.expunge(row)
        return row


def test_profile_list_editor_and_verification_pages(demo: Harness) -> None:  # noqa: F811
    listing = get_html(demo, "admin", "/profiles")
    page = check_page(listing)
    _prefixed(demo, page)
    assert 'data-action="archive-profile"' in listing.text and 'id="profile-import"' in listing.text
    assert "/profiles/new" in listing.text and "/profiles/catalog" in listing.text
    with demo.services.factory() as s:
        pid = int(s.scalar(select(m.ImportProfile.id).order_by(m.ImportProfile.id).limit(1)) or 1)
    detail = get_html(demo, "admin", f"/profiles/{pid}")
    check_page(detail)
    assert '<textarea id="profile-yaml"' in detail.text and 'for="profile-yaml"' in detail.text
    assert 'id="profile-type-rule"' in detail.text and 'id="profile-test"' in detail.text
    assert 'data-action="export-profile"' in detail.text
    verify = get_html(demo, "admin", f"/profiles/{pid}/verify")
    check_page(verify)
    assert 'id="verify-yaml"' in verify.text and 'data-action="mark-verified"' in verify.text
    assert 'id="trial-file"' in verify.text
    for path in ("/profiles", f"/profiles/{pid}", f"/profiles/{pid}/verify", "/profiles/new"):
        assert get_html(demo, "viewer", path).status_code == 403, path
        assert get_html(demo, "guest", path).status_code == 403, path


def test_the_yaml_of_a_profile_is_escaped(demo: Harness) -> None:  # noqa: F811
    with demo.services.factory() as s:
        row = s.scalars(select(m.ImportProfile)).first()
        assert row is not None
        pid = row.id
        original = row.yaml
    with demo.services.factory.begin() as s:
        row = s.get(m.ImportProfile, pid)
        assert row is not None
        row.yaml = original + "\n# </textarea><script>alert(1)</script>\n"
    try:
        for path in (f"/profiles/{pid}", f"/profiles/{pid}/verify"):
            r = get_html(demo, "admin", path)
            check_page(r)
            assert "<script>alert(1)</script>" not in r.text
    finally:
        with demo.services.factory.begin() as s:
            row = s.get(m.ImportProfile, pid)
            assert row is not None
            row.yaml = original


def test_wizard_pages_have_the_seven_steps(demo: Harness) -> None:  # noqa: F811
    r = get_html(demo, "admin", "/profiles/new")
    page = check_page(r)
    _prefixed(demo, page)
    for n in range(1, 8):
        assert f'data-step="{n}"' in r.text, n
    for marker in ("wiz-file", "wiz-sheet", "wiz-headerrow", "wiz-columns", "wiz-date-1",
                   "wiz-type-rules", "wiz-yaml", "wiz-name"):  # fmt: skip
        assert f'id="{marker}"' in r.text, marker
    for step in (2, 7):
        check_page(get_html(demo, "admin", f"/profiles/new?step={step}"))
    assert get_html(demo, "admin", "/profiles/new?step=9").status_code == 400


def test_wizard_analysis_endpoint_feeds_the_page(demo: Harness, baseline: Any) -> None:  # noqa: F811
    data = (baseline.world.out / "banco_cuenta_ahorro.csv").read_bytes()
    r = demo.call(
        "admin", "POST", "/profiles/new", data={"kind": "cash"},
        files={"file": ("a.csv", data, "text/csv")}, headers=JSON,
    )  # fmt: skip
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["sheets"] and body["proposal"]["columns"]  # what profiles.js reads


@pytest.mark.parametrize("who", ["admin", "viewer"])
def test_catalog_page(catalog_app: Harness, who: str) -> None:
    h = catalog_app
    r = get_html(h, who, "/profiles/catalog")
    if who == "viewer":
        assert r.status_code == 403
        return
    page = check_page(r)
    _prefixed(h, page)
    entries = h.call("admin", "GET", "/profiles/catalog", headers=JSON).json()["entries"]
    assert entries
    for e in entries:
        assert f'data-action="catalog-add" data-ref="{e["ref"]}"' in r.text
        assert e["sha256"][:12] in r.text
    assert "without warranty" in r.text or "sin garantía" in r.text


@pytest.mark.usefixtures("in_english")
def test_catalog_add_and_new_version_flow_matches_what_the_script_shows(
    catalog_app: Harness,
) -> None:
    h = catalog_app
    ref = h.call("admin", "GET", "/profiles/catalog", headers=JSON).json()["entries"][0]["ref"]
    first = h.call("admin", "POST", "/profiles/catalog/add", json_body={"ref": ref}, headers=JSON)
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["created"] is True and body["profile_id"]
    again = h.call("admin", "POST", "/profiles/catalog/add", json_body={"ref": ref}, headers=JSON)
    assert again.json()["created"] is False  # "this exact version is already added"
    row = _profile(h, id=body["profile_id"])
    assert row.status is m.ProfileStatus.UNVERIFIED
    verify = get_html(h, "admin", f"/profiles/{row.id}/verify")
    check_page(verify)
    assert "contributions without warranty" in verify.text or "aportaciones" in verify.text


def test_type_rule_screens_say_that_accents_count(demo: Harness) -> None:  # noqa: F811
    """IMPORT_PROFILES 2; the category rule tester must not strip accents either."""
    with demo.services.factory() as session:
        pid = session.scalar(select(m.ImportProfile.id).limit(1))
    for path in ("/profiles/new", f"/profiles/{pid}"):
        assert "SUSCRIPCION" in get_html(demo, "admin", path).text, path
    js = (STATIC / "js" / "categories.js").read_text(encoding="utf-8")
    body = js[js.index("function normalize(") :].split("\n  }\n", 1)[0]
    assert '"NFD"' not in body and '"NFKD"' not in body
