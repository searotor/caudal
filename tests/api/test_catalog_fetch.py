"""The routes of «Look for new profiles»: access, CSRF, what the page shows and adds."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.auth.modes import Mode
from app.core.types import Actor, Role
from app.db import models as m
from tests.api.conftest import Harness, build_harness
from tests.community.fake import (
    META_C,
    NAME_A,
    PROFILE_C,
    REF_A,
    REF_C,
    FakeGitHub,
    image_root,
)
from tests.imports import catalog_fixtures as fx

JSON = {"Accept": "application/json"}
CHECK, CLEAR = "/profiles/catalog/check", "/profiles/catalog/clear"
ADMIN = Actor("user", "1", Role.ADMIN)


class Site:
    def __init__(self, tmp_path: Path, mode: Mode) -> None:
        self.github = FakeGitHub()
        self.github.put(REF_C, PROFILE_C, META_C)
        self.h: Harness = build_harness(
            tmp_path / "data",
            mode,
            app_options={
                "catalog_root": image_root(tmp_path),
                "catalog_http": self.github.client,
            },
        )

    def profiles(self) -> list[m.ImportProfile]:
        with self.h.services.factory() as s:
            return list(s.scalars(select(m.ImportProfile).order_by(m.ImportProfile.id)))

    def entries(self) -> dict[tuple[str, str], str]:
        data = self.h.call("admin", "GET", "/profiles/catalog", headers=JSON).json()
        return {(e["ref"], e["origin"]): e["sha256"] for e in data["entries"]}


@pytest.fixture(params=[Mode.INGRESS, Mode.STANDALONE], ids=["ingress", "standalone"])
def site(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Site]:
    s = Site(tmp_path, request.param)
    yield s
    s.h.services.engine.dispose()


def test_only_an_admin_with_csrf_reaches_the_network(site: Site) -> None:
    for path in (CHECK, CLEAR):
        for who in ("viewer", "guest", "anon"):
            r = site.h.call(who, "POST", path, json_body={}, headers=JSON)
            assert r.status_code in (401, 403), (who, path)
        r = site.h.call("admin", "POST", path, json_body={}, headers=JSON, csrf=False)
        assert r.status_code == 403
        r = site.h.call("admin", "POST", path, json_body={}, headers={"X-CSRF-Token": "x", **JSON})
        assert r.status_code == 403
        assert site.h.call("admin", "GET", path, headers=JSON).status_code in (404, 405, 422)
    if site.h.mode is Mode.INGRESS:
        r = site.h.call("direct", "POST", CHECK, json_body={})
        assert r.status_code == 403
    assert site.github.requests == []


@pytest.mark.parametrize(
    "body",
    [{"url": "https://evil.example/"}, {"source": "evil.example"}, {"ref": REF_C}],
)
def test_the_request_cannot_say_where_to_look(site: Site, body: dict[str, str]) -> None:
    r = site.h.call("admin", "POST", CHECK, json_body=body, headers=JSON)
    assert r.status_code == 400 and r.json()["error"] == "E_VALIDATION"
    assert site.github.requests == []


def test_nothing_goes_out_without_the_button(site: Site) -> None:
    for path in ("/", "/profiles", "/profiles/catalog"):
        assert site.h.call("admin", "GET", path).status_code == 200
    site.h.call("admin", "POST", "/profiles/catalog/add", json_body={"ref": REF_A}, headers=JSON)
    assert site.github.requests == []
    jobs = {job.func.__qualname__ for job in site.h.services.scheduler.get_jobs()}
    assert not [name for name in jobs if "atalog" in name]


def test_check_offers_but_installs_nothing(site: Site) -> None:
    newer = fx.PROFILE_A.replace("order: ascending", "order: descending")
    site.github.put(REF_A, fx.PROFILE_A)
    first = site.h.call(
        "admin", "POST", "/profiles/catalog/add", json_body={"ref": REF_A}, headers=JSON
    )
    assert first.status_code == 200
    installed = site.profiles()[0]
    before = (installed.yaml, installed.sha256, installed.status, installed.revision)
    site.github.put(REF_A, newer)
    r = site.h.call("admin", "POST", CHECK, json_body={}, headers=JSON)
    assert r.status_code == 200, r.text
    assert {k: r.json()[k] for k in ("new", "updated", "rejected")} == {
        "new": 1,
        "updated": 1,
        "rejected": 0,
    }
    assert len(site.profiles()) == 1  # nothing added, nothing replaced
    entries = site.entries()
    assert (REF_A, "image") in entries and (REF_A, "download") in entries

    # a downloaded entry cannot be added by its ref alone, nor with a SHA-256 nobody offered
    for body in ({"ref": REF_C}, {"ref": REF_C, "sha256": "0" * 64}):
        r = site.h.call("admin", "POST", "/profiles/catalog/add", json_body=body, headers=JSON)
        assert r.status_code == 404, r.text
    for key in ((REF_C, "download"), (REF_A, "download")):
        r = site.h.call(
            "admin",
            "POST",
            "/profiles/catalog/add",
            json_body={"ref": key[0], "sha256": entries[key]},
            headers=JSON,
        )
        assert r.status_code == 200, r.text
    rows = site.profiles()
    assert [p.status for p in rows] == [m.ProfileStatus.UNVERIFIED] * 3
    assert (rows[0].yaml, rows[0].sha256, rows[0].status, rows[0].revision) == before
    importer = site.h.services.importer
    assert importer.propose_profiles(fx.SAMPLE_A.encode(), ADMIN) == []
    with site.h.services.factory() as s:
        assert s.scalar(select(func.count()).select_from(m.Movement)) == 0

    r = site.h.call("admin", "POST", CLEAR, json_body={}, headers=JSON)
    assert r.status_code == 200
    assert (REF_C, "download") not in site.entries()
    assert len(site.profiles()) == 3  # what was added stays


def test_the_page_shows_hostile_text_escaped_and_the_origin(site: Site) -> None:
    profile = PROFILE_C.replace("Invented Bank C - ledger", "'<script>alert(\"p\")</script>'")
    meta = META_C.replace("Invented Bank C", "'<img src=x onerror=alert(1)>'").replace(
        "Invented ledger download", "'\"><script>alert(2)</script> {{ 7*7 }}'"
    )
    site.github.put(REF_C, profile, meta)
    before = site.h.call("admin", "GET", "/profiles/catalog")
    assert 'data-action="catalog-check"' in before.text
    # the household's language is Spanish
    assert "Descargado de GitHub" not in before.text and "catalog-clear" not in before.text
    assert site.h.call("admin", "POST", CHECK, json_body={}, headers=JSON).status_code == 200
    page = site.h.call("admin", "GET", "/profiles/catalog").text
    assert "Descargado de GitHub" in page and "Incluido en Caudal" in page
    assert "&lt;img src=x onerror=alert(1)&gt;" in page
    assert "&lt;script&gt;alert(2)&lt;/script&gt; {{ 7*7 }}" in page
    assert "<img src=x" not in page and "<script>alert" not in page
    assert 'data-action="catalog-clear"' in page
    # the name travels in JSON only when added, and the profile page escapes it too
    sha = site.entries()[(REF_C, "download")]
    r = site.h.call(
        "admin",
        "POST",
        "/profiles/catalog/add",
        json_body={"ref": REF_C, "sha256": sha},
        headers=JSON,
    )
    listing = site.h.call("admin", "GET", "/profiles").text
    assert r.status_code == 200 and "<script>alert" not in listing


@pytest.mark.parametrize("who", ["viewer", "guest"])
def test_the_catalog_page_is_for_admins(site: Site, who: str) -> None:
    assert site.h.call(who, "GET", "/profiles/catalog").status_code == 403


def test_a_failure_answers_a_closed_code_and_changes_nothing(site: Site) -> None:
    assert site.h.call("admin", "POST", CHECK, json_body={}, headers=JSON).status_code == 200
    before = site.entries()
    site.github.index = b'{"secret text from the network": 1}'
    r = site.h.call("admin", "POST", CHECK, json_body={}, headers=JSON)
    assert r.status_code == 424 and r.json()["error"] == "E_CATALOG_INDEX"
    assert "secret text" not in r.text
    assert site.entries() == before
    assert NAME_A not in r.text
