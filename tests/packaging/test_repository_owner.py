"""Every place that names the GitHub repository names the same one (docs/RELEASE.md)."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from app.api.config import SOURCE_URL
from app.community.fetch import CATALOG_SOURCE

ROOT = Path(__file__).resolve().parents[2]


def _repo_from_url(url: str) -> str:
    match = re.fullmatch(r"https://github\.com/([A-Za-z0-9-]+/[A-Za-z0-9._-]+)", url)
    assert match is not None, url
    return match.group(1)


def test_every_reference_names_the_same_repository() -> None:
    addon = yaml.safe_load((ROOT / "addon/config.yaml").read_text(encoding="utf-8"))
    repo = _repo_from_url(addon["url"])
    owner = repo.split("/")[0]
    store = yaml.safe_load((ROOT / "repository.yaml").read_text(encoding="utf-8"))
    assert _repo_from_url(store["url"]) == repo
    assert addon["image"] == f"ghcr.io/{owner}/caudal-addon"
    dockerfile = (ROOT / "docker/Dockerfile").read_text(encoding="utf-8")
    assert f'org.opencontainers.image.source="https://github.com/{repo}"' in dockerfile
    compose = (ROOT / "docker/compose.example.yaml").read_text(encoding="utf-8")
    assert f"image: ghcr.io/{owner}/caudal:" in compose
    assert _repo_from_url(SOURCE_URL) == repo
    host, path = CATALOG_SOURCE
    assert host == "raw.githubusercontent.com"
    assert path.startswith(f"/{repo}/")
    owners = re.findall(r"@([A-Za-z0-9-]+)", (ROOT / ".github/CODEOWNERS").read_text("utf-8"))
    assert owners and set(owners) == {owner}
