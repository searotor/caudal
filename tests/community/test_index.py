"""``profiles/community/index.json`` never drifts from the folders."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.community.catalog import MergedCatalog
from app.community.index import INDEX_NAME, build_index, index_is_current, parse_index
from scripts import build_community_index, check_community_profiles
from scripts.check_versioned_extensions import violations
from tests.imports import catalog_fixtures as fx

CATALOG = Path(__file__).resolve().parents[2] / "profiles" / "community"


def test_the_committed_index_matches_the_folders() -> None:
    assert index_is_current(CATALOG), "run: uv run python scripts/build_community_index.py"


def test_every_committed_profile_passes_the_download_checks(tmp_path: Path) -> None:
    catalog = MergedCatalog(tmp_path, CATALOG)
    index = parse_index((CATALOG / INDEX_NAME).read_bytes())
    assert index.profiles
    for entry in index.profiles:
        folder = CATALOG / entry.ref
        catalog.validate(
            entry.ref, (folder / "profile.yaml").read_bytes(), (folder / "meta.yaml").read_bytes()
        )


def test_the_catalog_check_fails_while_the_index_is_out_of_date(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = fx.write_a(tmp_path)
    args = ["--root", str(tmp_path)]
    assert build_community_index.main([*args, "--check"]) == 1  # no index yet
    assert build_community_index.main(args) == 0
    assert build_community_index.main([*args, "--check"]) == 0
    assert check_community_profiles.main(args) == 0
    text = (folder / "meta.yaml").read_text(encoding="utf-8")
    (folder / "meta.yaml").write_text(text.replace("2026-11", "2026-10"), encoding="utf-8")
    assert check_community_profiles.main(args) == 1
    assert "E_COM_INDEX_OUTDATED" in capsys.readouterr().err
    assert build_index(tmp_path) != (tmp_path / INDEX_NAME).read_text(encoding="utf-8")


def test_only_the_root_index_is_an_allowed_data_file() -> None:
    assert violations(["profiles/community/index.json"]) == []
    assert violations(["profiles/community/es/a/b/index.json", "profiles/index.json"])
