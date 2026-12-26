"""Every new version is offered as an update by Home Assistant (DECISIONS, 1.0.0rc3).

The Supervisor offers an update when the version merely differs, but the Home Assistant update
entity compares versions and leaves the Update button disabled unless the new one is greater.
Its comparison does not order every PEP 440 form as PEP 440 does (``1.0.0rc1.post1`` is not
greater than ``1.0.0rc1`` there), so versions keep to forms both agree on: ``X.Y.Z``,
``X.Y.Z.devN`` and ``X.Y.ZrcN``, each strictly greater than the previous release.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import yaml
from packaging.version import Version

ROOT = Path(__file__).resolve().parents[2]
SAFE = re.compile(r"^\d+\.\d+\.\d+(?:\.dev\d+|rc\d+)?$")


def _released() -> list[str]:
    text = (ROOT / "addon" / "CHANGELOG.md").read_text(encoding="utf-8")
    return re.findall(r"^## (\S+)\s*$", text, flags=re.MULTILINE)


def test_versions_use_only_forms_home_assistant_orders() -> None:
    bad = [v for v in _released() if not SAFE.match(v)]
    assert not bad


def test_each_release_is_greater_than_the_previous_one() -> None:
    newest_first = [Version(v) for v in _released()]
    pairs = list(zip(newest_first[1:], newest_first, strict=False))
    assert all(old < new for old, new in pairs)


def test_the_addon_version_is_the_newest_release_everywhere() -> None:
    newest = _released()[0]
    config = yaml.safe_load((ROOT / "addon" / "config.yaml").read_text(encoding="utf-8"))
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    app_config = (ROOT / "app" / "api" / "config.py").read_text(encoding="utf-8")
    assert config["version"] == newest
    assert project["project"]["version"] == newest
    assert f'VERSION: Final = "{newest}"' in app_config
