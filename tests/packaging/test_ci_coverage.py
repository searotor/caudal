"""F5-B8: the CI scans what THREAT_MODEL section 5 says it scans."""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CI = (REPO / ".github" / "workflows" / "ci.yml").read_text("utf-8")


def test_semgrep_scans_code_scripts_docker_and_addon_with_the_dockerfile_rules() -> None:
    scan = CI[CI.index("scan --metrics=off --error") :]
    scan = scan[: scan.index("\n\n")]
    assert "--config p/dockerfile" in scan
    for target in ("app", "scripts", "docker", "addon", ".github"):
        assert f" {target}" in scan.replace("\n", " ") + " "


def test_trivy_config_is_medium_and_above_over_docker_and_the_addon() -> None:
    # trivy config accepts one directory per run, so each folder has its own command.
    lines = [ln.strip() for ln in CI.splitlines() if '/trivy" config ' in ln]
    assert {ln.split()[-1] for ln in lines} == {"docker", "addon"}
    for line in lines:
        assert "--exit-code 1 --severity MEDIUM,HIGH,CRITICAL" in line


def test_bandit_covers_the_container_scripts() -> None:
    line = next(ln for ln in CI.splitlines() if "bandit" in ln and "run:" in ln)
    assert line.rstrip().endswith("app scripts docker")


def test_the_language_header_pattern_carries_its_justified_semgrep_exception() -> None:
    """F5-B1: the one accepted ``regex_dos`` finding, with its reason, right above the pattern."""
    lines = (REPO / "app" / "i18n" / "catalog.py").read_text("utf-8").splitlines()
    at = next(i for i, ln in enumerate(lines) if ln.startswith("_LANG_ITEM = re.compile("))
    assert lines[at - 1].strip() == "# nosemgrep: python.lang.security.audit.regex-dos.regex_dos"
    assert "256" in lines[at - 3] and "20 items" in lines[at - 3]
