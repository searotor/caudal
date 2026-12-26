"""THIRD_PARTY_NOTICES.md names the versions that are actually shipped (uv.lock, VENDOR.md).

When a dependency or a vendored file changes, regenerate the notices and the licence texts.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTICES = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
ROW = re.compile(r"^\| \[([A-Za-z0-9._-]+)\]\([^)]*\) \| ([^ |]+) \|", re.MULTILINE)
VENDOR_ROW = re.compile(r"^\| (htmx\.org|@alpinejs/csp|chart\.js) \| ([0-9.]+) \|", re.MULTILINE)


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def test_every_python_package_listed_has_the_locked_version() -> None:
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    locked = {_norm(p["name"]): p["version"] for p in lock["package"]}
    listed = {_norm(n): v for n, v in ROW.findall(NOTICES)}
    assert listed, "no Python package rows found"
    wrong = {n: (v, locked.get(n)) for n, v in listed.items() if locked.get(n) != v}
    assert not wrong, f"regenerate THIRD_PARTY_NOTICES.md: {wrong}"


def test_every_runtime_dependency_is_listed() -> None:
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    by_name = {_norm(p["name"]): p for p in lock["package"]}
    root = next(p for p in lock["package"] if p.get("source", {}).get("editable") == ".")
    seen: set[str] = set()
    todo = [_norm(d["name"]) for d in root.get("dependencies", [])]
    while todo:
        name = todo.pop()
        if name in seen or name not in by_name:
            continue
        seen.add(name)
        todo.extend(_norm(d["name"]) for d in by_name[name].get("dependencies", []))
    listed = {_norm(n) for n, _v in ROW.findall(NOTICES)}
    missing = sorted(seen - listed)
    assert not missing, f"runtime dependencies missing from THIRD_PARTY_NOTICES.md: {missing}"


def test_vendored_javascript_versions_match_vendor_md() -> None:
    vendor = (ROOT / "app/web/static/vendor/VENDOR.md").read_text(encoding="utf-8")
    assert dict(VENDOR_ROW.findall(NOTICES)) == dict(VENDOR_ROW.findall(vendor))
    assert len(VENDOR_ROW.findall(vendor)) == 3
