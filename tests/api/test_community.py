""" "Prepare for the community" over HTTP: admin only, a zip of four files or nothing."""

from __future__ import annotations

import io
import zipfile
from typing import Any

from app.auth.modes import Mode
from tests.api.conftest import Harness

PROFILE = """\
schema: 1
name: Invented Bank Z - account
kind: cash
match:
  headers: ["Zorbland ref", "Quuxmove date", "Blargo amount"]
file: {type: csv, delimiter: ";"}
table: {header: {row: 1}}
columns:
  date: "Quuxmove date"
  external_id: "Zorbland ref"
  description: "Memo"
  amount: "Blargo amount"
"""
FORM = {
    "institution": "Invented Bank Z",
    "country": "es",
    "document": "Invented ledger download",
    "tested_with": "2025-05",
}
JSON = {"Accept": "application/json"}


def _profile(h: Harness, text: str) -> int:
    r = h.call("admin", "POST", "/profiles", json_body={"yaml": text}, headers=JSON)
    assert r.status_code == 201, r.text
    return int(r.json()["id"])


def _post(h: Harness, who: str, pid: int, body: dict[str, Any]) -> Any:
    return h.call(who, "POST", f"/profiles/{pid}/community", json_body=body, headers=JSON)


def test_page_and_download_for_the_admin_only(harness: Harness) -> None:
    pid = _profile(harness, PROFILE)
    page = harness.call("admin", "GET", f"/profiles/{pid}/community")
    assert page.status_code == 200
    assert 'name="tested_with"' in page.text
    assert f"/profiles/{pid}/community" in harness.call("admin", "GET", f"/profiles/{pid}").text
    for who in ("viewer", "guest"):
        assert harness.call(who, "GET", f"/profiles/{pid}/community").status_code == 403
        assert _post(harness, who, pid, FORM).status_code == 403
    r = _post(harness, "admin", pid, FORM)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/zip"
    assert "caudal-profile-es-invented-bank-z-" in r.headers["content-disposition"]
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert sorted(names) == ["expected.json", "meta.yaml", "profile.yaml", "sample.csv"]


def test_a_refusal_says_why_and_gives_no_zip(ingress: Harness) -> None:
    pid = _profile(ingress, PROFILE + "ignore_rows: [{field: description, equals: Total}]\n")
    assert (
        'name="tested_with"' not in ingress.call("admin", "GET", f"/profiles/{pid}/community").text
    )
    r = _post(ingress, "admin", pid, FORM)
    assert r.status_code == 400
    assert r.json()["error"] == "E_COMMUNITY_MANUAL"
    assert r.json()["problems"]


def test_personal_data_is_named_but_not_repeated(ingress: Harness) -> None:
    assert ingress.mode is Mode.INGRESS
    pid = _profile(ingress, PROFILE)
    r = _post(ingress, "admin", pid, {**FORM, "document": "Mine: someone@example.com"})
    assert r.status_code == 400
    assert r.json()["error"] == "E_COMMUNITY_CHECKS"
    assert "meta.yaml:document" in r.json()["problems"][0]
    assert "example.com" not in r.text
    assert _post(ingress, "admin", pid, {**FORM, "tested_with": "2999-01"}).status_code == 400
