"""Phase 6: CI tools and actions are pinned, dependencies are watched, the nightly scan exists."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

REPO = Path(__file__).resolve().parents[2]
GITHUB = REPO / ".github"
WORKFLOW_FILES = sorted((GITHUB / "workflows").glob("*.yml"))
SHA = re.compile(r"^[^@\s]+@[0-9a-f]{40}$")


def _load(path: Path) -> dict[str, Any]:
    return yaml.safe_load(path.read_text("utf-8"))  # type: ignore[no-any-return]


def test_every_action_is_pinned_by_a_full_commit_sha() -> None:
    uses = [
        (f.name, m.group(1))
        for f in WORKFLOW_FILES
        for m in re.finditer(r"^\s*(?:-\s*)?uses:\s*(\S+)", f.read_text("utf-8"), re.M)
    ]
    assert uses
    assert [u for u in uses if not SHA.match(u[1])] == []


def test_every_downloaded_binary_is_verified_with_sha256() -> None:
    for f in WORKFLOW_FILES:
        text = f.read_text("utf-8")
        # one download step = one curl and one sha256sum --check --strict of that file
        assert text.count("curl ") == text.count("sha256sum --check --strict"), f.name
        for m in re.finditer(r'-o "\$RUNNER_TEMP/([\w.]+)"', text):
            assert re.search(rf'\$RUNNER_TEMP/{re.escape(m.group(1))}" \| sha256sum', text), (
                f.name,
                m.group(1),
            )


def test_no_ci_tool_runs_unpinned_through_uvx_or_pip() -> None:
    for f in WORKFLOW_FILES:
        text = f.read_text("utf-8")
        for line in re.findall(r"uv pip install[^\n]*", text):
            assert "--require-hashes" in line, f.name
        assert not re.search(r"\buvx\b|uv tool (install|run)|(?<!uv )pip install", text), f.name


def test_hash_pinned_tool_requirements_back_the_python_tools() -> None:
    ci = (GITHUB / "workflows" / "ci.yml").read_text("utf-8")
    for tool in ("semgrep", "zizmor"):
        req = (GITHUB / "tools" / f"requirements-{tool}.txt").read_text("utf-8")
        pins = re.findall(r"^([\w.-]+)==[\w.]+ \\$", req, re.M)
        hashes = re.findall(r"--hash=sha256:[0-9a-f]{64}", req)
        assert tool in pins and len(hashes) >= len(pins)
        for line in req.splitlines():
            if re.match(r"^[\w.-]+==", line):
                assert line.endswith("\\"), line  # every requirement is followed by hashes
        assert "--require-hashes" in ci and f"requirements-{tool}.txt" in ci


def test_nightly_runs_every_night_with_read_only_permissions() -> None:
    nightly = _load(GITHUB / "workflows" / "nightly.yml")
    on = nightly.get("on", nightly.get(True))
    assert "workflow_dispatch" in on and on["schedule"]
    assert nightly["permissions"] == {}
    for job in nightly["jobs"].values():
        assert job["permissions"] == {"contents": "read"}
    text = (GITHUB / "workflows" / "nightly.yml").read_text("utf-8")
    assert "pip-audit --strict --require-hashes" in text
    assert "--exit-code 1 --severity HIGH,CRITICAL --ignore-unfixed" in text
    assert "--no-cache" in text
    assert "docker push" not in text and "login" not in text


def test_ci_runs_on_every_pull_request_without_secrets_or_write_access() -> None:
    text = (GITHUB / "workflows" / "ci.yml").read_text("utf-8")
    ci = _load(GITHUB / "workflows" / "ci.yml")
    on = ci.get("on", ci.get(True))
    assert "pull_request" in on and "workflow_dispatch" in on
    assert on["pull_request"] is None  # no filter: a required check it skips would wait for ever
    assert ci["permissions"] == {"contents": "read"}
    assert "secrets." not in text and ": write" not in text


def test_dependabot_covers_every_ecosystem_weekly_and_grouped() -> None:
    cfg = _load(GITHUB / "dependabot.yml")
    by_eco = {u["package-ecosystem"]: u for u in cfg["updates"]}
    assert {"github-actions", "docker", "uv", "pip"} <= set(by_eco)
    for u in by_eco.values():
        assert u["schedule"]["interval"] == "weekly"
        assert u["groups"]
    assert by_eco["docker"]["directory"] == "/docker"
    assert by_eco["pip"]["directory"] == "/.github/tools"
    assert (REPO / "uv.lock").exists() and (REPO / "docker" / "Dockerfile").exists()
