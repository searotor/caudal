"""F5-B8 / SUM-T2: every vendored script matches the table of VENDOR.md and nothing is unlisted."""

from __future__ import annotations

import base64
import hashlib
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
VENDOR = REPO / "app" / "web" / "static" / "vendor"
ROW = re.compile(
    r"^\| (?P<pkg>[^|]+) \| (?P<ver>[^|]+) \| `(?P<file>[^`]+)`[^|]*\| (?P<lic>[^|]+) \| `(?P<sha384>[^`]+)` \|"
)


def rows() -> list[re.Match[str]]:
    lines = (VENDOR / "VENDOR.md").read_text("utf-8").splitlines()
    return [m for ln in lines if (m := ROW.match(ln))]


def test_the_table_lists_every_vendored_script_with_its_real_sha384() -> None:
    table = rows()
    assert len(table) >= 3
    listed = {m["file"] for m in table}
    assert listed == {p.name for p in VENDOR.glob("*.js")}
    for m in table:
        digest = base64.b64encode(hashlib.sha384((VENDOR / m["file"]).read_bytes()).digest())
        assert digest.decode() == m["sha384"], m["file"]


def test_vendor_notes_cite_tests_that_exist() -> None:
    text = (VENDOR / "VENDOR.md").read_text("utf-8")
    for cited in re.findall(r"`(tests/[\w/]+\.py)`", text):
        assert (REPO / cited).is_file(), cited
