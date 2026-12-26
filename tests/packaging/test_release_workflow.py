"""Phase 6 criterion 3 and the deployment job: what the workflows must (and must not) do."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

REPO = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO / ".github" / "workflows"
RELEASE_TEXT = (WORKFLOWS / "release.yml").read_text("utf-8")
RELEASE: dict[str, Any] = yaml.safe_load(RELEASE_TEXT)
CI_TEXT = (WORKFLOWS / "ci.yml").read_text("utf-8")
CI: dict[str, Any] = yaml.safe_load(CI_TEXT)
ON = RELEASE.get("on", RELEASE.get(True))  # YAML 1.1 reads the key `on` as True


def test_release_runs_only_on_a_pushed_version_tag() -> None:
    assert ON == {"push": {"tags": ["v*"]}}


def test_release_has_no_permissions_by_default_and_least_per_job() -> None:
    assert RELEASE["permissions"] == {}
    jobs = RELEASE["jobs"]
    holders = [name for name, job in jobs.items() if "id-token" in job.get("permissions", {})]
    assert holders == ["images"]  # keyless signing is only there
    assert jobs["check"]["permissions"] == {"contents": "read"}
    assert jobs["release"]["permissions"] == {"contents": "write"}
    assert set(jobs["images"]["permissions"]) == {
        "contents",
        "packages",
        "id-token",
        "attestations",
    }


def test_actions_pinned_by_sha_and_no_secret_but_the_token() -> None:
    for text in (RELEASE_TEXT, CI_TEXT):
        for use in re.findall(r"^\s*-?\s*uses:\s*(\S+)", text, re.MULTILINE):
            assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", use), use
    assert set(re.findall(r"secrets\.(\w+)", RELEASE_TEXT)) == {"GITHUB_TOKEN"}


def test_no_expression_of_the_event_inside_a_script() -> None:
    for job in RELEASE["jobs"].values():
        for step in job["steps"]:
            assert "${{" not in step.get("run", ""), step.get("name")


def test_release_signs_attests_and_never_publishes() -> None:
    assert 'cosign" sign --yes' in RELEASE_TEXT
    assert "--type cyclonedx" in RELEASE_TEXT
    assert "actions/attest-build-provenance@" in RELEASE_TEXT
    assert "linux/amd64,linux/arm64" in RELEASE_TEXT
    assert "SHA256SUMS" in RELEASE_TEXT
    for forbidden in ("visibility", "make-public", "--public", "docker.io", "pypi"):
        assert forbidden not in RELEASE_TEXT


def test_the_image_gets_its_tags_only_after_the_scan() -> None:
    names = [s["name"] for s in RELEASE["jobs"]["images"]["steps"] if "name" in s]
    assert names.index("Scan, SBOM per platform and checksums") < names.index(
        "Tag (last step, after everything that can fail)"
    )
    assert "push-by-digest=true" in RELEASE_TEXT


def test_release_images_match_the_addon_image_field() -> None:
    config = yaml.safe_load((REPO / "addon" / "config.yaml").read_text("utf-8"))
    assert config["image"] == "ghcr.io/searotor/caudal-addon"
    assert {"standalone", "addon"} == {
        i["target"] for i in RELEASE["jobs"]["images"]["strategy"]["matrix"]["include"]
    }
    assert "caudal-addon" in RELEASE_TEXT


def test_ci_scans_both_images_and_keeps_their_sboms() -> None:
    steps = CI["jobs"]["container"]["steps"]
    scan = next(s for s in steps if s.get("name", "").startswith("Trivy image"))
    assert "caudal:ci caudal-addon:ci" in scan["run"]
    assert "--ignore-unfixed" in scan["run"]
    sbom = next(s for s in steps if "SBOM" in s.get("name", "") and "run" in s)
    assert sbom["run"].count("--format cyclonedx") == 2
    upload = next(s for s in steps if str(s.get("uses", "")).startswith("actions/upload-artifact@"))
    assert upload["with"]["if-no-files-found"] == "error"


def test_ci_has_the_deployment_job() -> None:
    job = CI["jobs"]["deployment"]
    assert job["name"] == "deployment (compose, backup, restore)"
    assert job["env"]["CAUDAL_DEPLOY_IMAGE"]
    runs = " ".join(s.get("run", "") for s in job["steps"])
    assert "--target standalone" in runs
    assert "pytest" in runs and "tests/deploy" in runs


def test_private_repository_skips_provenance_and_tagging_is_the_last_step() -> None:
    steps = RELEASE["jobs"]["images"]["steps"]
    provenance = next(s for s in steps if s.get("uses", "").startswith("actions/attest-build-prov"))
    assert provenance["if"] == "${{ !github.event.repository.private }}"
    assert steps[-1]["name"].startswith("Tag (")
    assert "imagetools create" in steps[-1]["run"]
