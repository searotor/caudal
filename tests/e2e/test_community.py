""" "Prepare for the community" in the browser: fill the four fields, download the zip."""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

import pytest

from tests.e2e.conftest import Server, Watch, sign_in

pytestmark = [pytest.mark.slow, pytest.mark.e2e]

PROFILE = """\
schema: 1
name: Invented Bank Z - account
kind: cash
match:
  headers: ["Zorbland ref", "Quuxmove date", "Blargo amount"]
file: {type: xlsx}
table: {header: {row: 3}}
columns:
  date: "Quuxmove date"
  external_id: "Zorbland ref"
  description: "Memo"
  amount: "Blargo amount"
"""


def test_download_the_catalog_folder(
    page: Any, server: Server, watch: Watch, tmp_path: Path
) -> None:
    sign_in(page, server)
    page.goto("/profiles/new")
    token = page.evaluate("() => JSON.parse(document.body.getAttribute('hx-headers'))")
    saved = page.request.post(
        "/profiles",
        data={"yaml": PROFILE},
        headers={**token, "Accept": "application/json", "Origin": page.url.split("/profiles")[0]},
    )
    assert saved.status == 201, saved.text()
    page.goto(f"/profiles/{saved.json()['id']}")
    page.click("a[href$='/community']")
    page.fill("#community-institution", "Invented Bank Z")
    page.fill("#community-country", "es")
    page.fill("#community-document", "Invented ledger download")
    page.fill("#community-tested", "2025-05")
    with page.expect_download() as download:
        page.click("#community button[type=submit]")
    target = tmp_path / download.value.suggested_filename
    download.value.save_as(target)
    assert sorted(zipfile.ZipFile(target).namelist()) == [
        "expected.json",
        "meta.yaml",
        "profile.yaml",
        "sample.txt",
    ]
    watch.check()
