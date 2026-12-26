"""The import page offers to adapt a profile of another file type (IMPORT_PROFILES § 17 ter)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.auth.modes import Mode
from tests.api.conftest import Harness, build_harness
from tests.imports.service_support import add_profile
from tests.imports.test_adapt_profile import HEAD, XLSX_PROFILE, page

JSON = {"Accept": "application/json"}


@pytest.fixture
def h(tmp_path: Path) -> Iterator[Harness]:
    harness = build_harness(tmp_path / "data", Mode.STANDALONE)
    yield harness
    harness.services.engine.dispose()


def test_upload_proposes_adapting_and_the_copy_goes_to_verification(h: Harness) -> None:
    env: Any = SimpleNamespace(factory=h.services.factory)
    pid = add_profile(env, XLSX_PROFILE)
    files = {"file": ("statement.xls", page(), "application/vnd.ms-excel")}
    r = h.call("admin", "POST", "/import/upload", files=files, headers=JSON)
    assert r.status_code == 200, r.text
    assert [(p["profile_id"], p["adapt"]) for p in r.json()["proposals"]] == [(pid, True)]

    r = h.call(
        "admin", "POST", "/import/upload", data={"profile_id": str(pid)}, files=files, headers=JSON
    )
    assert r.status_code == 415 and r.json()["error"] == "E_FILE_PROFILE_TYPE"

    r = h.call("viewer", "POST", f"/profiles/{pid}/adapt", files=files, headers=JSON)
    assert r.status_code == 403
    r = h.call("admin", "POST", f"/profiles/{pid}/adapt", files=files, headers=JSON)
    assert r.status_code == 201, r.text
    new_id = r.json()["id"]
    assert r.json()["status"] == "unverified" and new_id != pid
    page_html = h.call("admin", "GET", f"/profiles/{new_id}/verify").text
    assert "html_table" in page_html and "%d/%m/%Y" in page_html

    bad = {"file": ("x.xls", page(("Date", *HEAD[1:])), "application/vnd.ms-excel")}
    r = h.call("admin", "POST", f"/profiles/{pid}/adapt", files=bad, headers=JSON)
    assert r.status_code == 400 and r.json()["error"] == "E_PROFILE_ADAPT"


def test_the_import_page_has_the_adapt_controls(h: Harness) -> None:
    html = h.call("admin", "GET", "/import", headers={"Accept": "text/html"}).text
    assert 'id="import-adapt"' in html and 'data-action="adapt-profile"' in html
    assert 'id="tpl-proposal-adapt"' in html


def test_type_rules_from_the_trial(h: Harness) -> None:
    env: Any = SimpleNamespace(factory=h.services.factory)
    pid = add_profile(env, XLSX_PROFILE)
    with h.services.factory() as s:
        from app.db import models as m

        row = s.get(m.ImportProfile, pid)
        assert row is not None
        revision = row.revision
    body = {"rules": [{"text": "COMPRA", "type": "buy"}], "revision": revision}
    assert (
        h.call(
            "viewer", "POST", f"/profiles/{pid}/type-rules", json_body=body, headers=JSON
        ).status_code
        == 403
    )
    r = h.call("admin", "POST", f"/profiles/{pid}/type-rules", json_body=body, headers=JSON)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "unverified" and r.json()["revision"] == revision + 1
    stale = h.call("admin", "POST", f"/profiles/{pid}/type-rules", json_body=body, headers=JSON)
    assert stale.status_code == 409 and stale.json()["error"] == "E_PROFILE_CHANGED"
    bad = {"rules": [{"text": "X", "type": "nonsense"}], "revision": revision + 1}
    assert (
        h.call(
            "admin", "POST", f"/profiles/{pid}/type-rules", json_body=bad, headers=JSON
        ).status_code
        == 400
    )
    with h.services.factory() as s:
        row = s.get(m.ImportProfile, pid)
        assert row is not None and "COMPRA" in row.yaml
    page_html = h.call("admin", "GET", f"/profiles/{pid}/verify").text
    assert 'id="trial-labels"' in page_html and 'data-action="add-type-rules"' in page_html
