"""scripts/check_versioned_extensions.py (REP-I2)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "check_versioned_extensions", ROOT / "scripts" / "check_versioned_extensions.py"
)
assert spec is not None
assert spec.loader is not None
mod = importlib.util.module_from_spec(spec)
sys.modules["check_versioned_extensions"] = mod
spec.loader.exec_module(mod)


def test_flags_data_files_outside_the_exceptions() -> None:
    bad = [
        "a.csv",
        "x/b.XLSX",
        "x/c.xls",
        "d.xml",
        "e.ods",
        "docs/f.pdf",
        "profiles/community/es/b/p/other.csv",
        "profiles/community/sample.csv",
        "profiles/community/es/b/p/sample.csv.xls",
        "docs/providers/other.csv",
        "tests/sample.csv",
        "tests/statement.html",
        "tests/statement.HTM",
        "x/y.txt",
        "x/y.tsv",
        "x/y.json",
        "x/y.xlsm",
        "x/y.ofx",
        "x/y.qif",
        "x/copy.caudal",
        "x/y.zip",
        "x/y.gz",
        "demo/expected/other.json",
    ]
    assert mod.violations(bad) == sorted(bad)


def test_allows_exceptions_and_other_extensions() -> None:
    ok = [
        "docs/providers/funds_sample_60.csv",
        "profiles/community/es/bank/statement/sample.csv",
        "profiles/community/es/bank/statement/sample.html",
        "profiles/community/es/bank/statement/sample.txt",
        "profiles/community/es/bank/statement/expected.json",
        "profiles/community/es/bank/statement/profile.yaml",
        "demo/expected/pp_reference.json",
        "app/main.py",
        "docs/SPEC.md",
        "uv.lock",
    ]
    assert mod.violations(ok) == []


def test_main_exit_codes(capsys) -> None:  # type: ignore[no-untyped-def]
    assert mod.main(["a.py"]) == 0
    assert mod.main(["secret.xlsx"]) == 1
    assert "secret.xlsx" in capsys.readouterr().err


def test_current_repository_is_clean() -> None:
    assert mod.violations(mod.tracked_files()) == []


def test_templates_are_allowed_only_as_html_under_a_templates_folder() -> None:
    assert mod.violations(["app/web/templates/summary.html", "app/api/templates/error.html"]) == []
    assert mod.violations(["app/web/templates/data.json", "app/web/static/x.html"]) == [
        "app/web/static/x.html",
        "app/web/templates/data.json",
    ]


def test_hash_pinned_ci_tool_requirements_are_allowed_only_there() -> None:
    assert mod.violations([".github/tools/requirements-semgrep.txt"]) == []
    assert mod.violations([".github/tools/notes.txt", ".github/requirements-x.txt"]) == [
        ".github/requirements-x.txt",
        ".github/tools/notes.txt",
    ]
