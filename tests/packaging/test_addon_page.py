"""The page of the add-on in the store of Home Assistant (`addon/README.md`). It is shown outside
the repository, so every link and image has its full address."""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TEXT = (REPO / "addon" / "README.md").read_text("utf-8")
OWN = re.compile(
    r"https://(?:github\.com/searotor/caudal/blob|raw\.githubusercontent\.com/searotor/caudal)/main/"
    r"([^)#\s]+)"
)


def test_every_target_is_a_full_address() -> None:
    targets = re.findall(r"\]\(([^)]+)\)", TEXT)
    assert len(targets) > 30
    assert [t for t in targets if not t.startswith("https://")] == []
    assert "<picture" not in TEXT and "<img" not in TEXT


def test_the_files_it_points_to_exist() -> None:
    paths = OWN.findall(TEXT)
    assert len(paths) > 20
    assert [p for p in paths if not (REPO / p).is_file()] == []


def test_both_languages_and_the_warnings() -> None:
    assert TEXT.index("## English") < TEXT.index("## Español")
    for said in ("made entirely with artificial intelligence", "enteramente con inteligencia"):
        assert said in TEXT
    assert "Nothing is published" not in TEXT
