"""Where the community catalog is read from: the image's copy, else the checkout's."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.imports import catalog


def test_the_image_copy_wins_when_it_exists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(catalog, "IMAGE_CATALOG_ROOT", tmp_path)
    assert catalog.default_catalog_root() == tmp_path


def test_a_checkout_uses_the_folder_next_to_the_package(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(catalog, "IMAGE_CATALOG_ROOT", tmp_path / "absent")
    root = catalog.default_catalog_root()
    assert root == Path(catalog.__file__).resolve().parents[2] / "profiles" / "community"
    assert (root / "README.md").is_file()
