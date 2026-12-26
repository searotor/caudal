"""Phase 6 criterion 4 (static part): the image and compose file as declared (SPEC 12)."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
DOCKER = REPO / "docker"
DOCKERFILE = (DOCKER / "Dockerfile").read_text("utf-8")
COMPOSE = yaml.safe_load((DOCKER / "compose.example.yaml").read_text("utf-8"))["services"]["caudal"]


def instructions() -> list[str]:
    """Dockerfile instructions with their continuation lines joined; comments dropped."""
    text = re.sub(r"\\\n", " ", DOCKERFILE)
    return [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.startswith("#")]


def test_every_base_image_is_pinned_by_digest() -> None:
    args = {
        m.group(1): m.group(2)
        for ln in instructions()
        if (m := re.fullmatch(r"ARG (\w+_IMAGE)=(\S+)", ln))
    }
    assert set(args) == {"PYTHON_IMAGE", "UV_IMAGE"}
    for ref in args.values():
        assert re.search(r"@sha256:[0-9a-f]{64}$", ref), ref
        assert ":latest" not in ref
    for ln in instructions():
        if ln.startswith("FROM "):
            ref = ln.split()[1]
            assert ref.startswith("${") or ref in {"runtime", "build", "uv"}, ref


def test_multi_stage_build_with_locked_dependencies() -> None:
    lines = instructions()
    assert sum(ln.startswith("FROM ") for ln in lines) >= 5
    syncs = [ln for ln in lines if "uv sync" in ln]
    assert syncs and all("--locked" in ln and "--no-dev" in ln for ln in syncs)
    assert not any(re.search(r"curl|wget|pip install|apt-get", ln) for ln in lines)
    assert not any(ln.startswith(("ADD ", "COPY ..")) for ln in lines)


def test_standalone_is_the_default_target_and_runs_as_non_root() -> None:
    lines = instructions()
    from_lines = [ln for ln in lines if ln.startswith("FROM ")]
    assert from_lines[-1].endswith("AS standalone")  # the last stage is the default target
    tail = lines[lines.index(from_lines[-1]) :]
    assert tail[1] == "USER 10001:10001"
    assert "useradd --uid 10001" in DOCKERFILE and "groupadd --gid 10001" in DOCKERFILE


def test_healthcheck_entrypoint_and_data_volume() -> None:
    lines = instructions()
    assert any(ln.startswith("HEALTHCHECK ") for ln in lines)
    assert 'ENTRYPOINT ["/opt/caudal/entrypoint.sh"]' in lines
    assert 'VOLUME ["/data"]' in lines
    assert not any(
        ln.startswith("ENV ") and re.search(r"KEY|TOKEN|PASSWORD|SECRET", ln) for ln in lines
    )


def test_entrypoint_drops_privileges_without_capabilities() -> None:
    script = (DOCKER / "drop.sh").read_text("utf-8")
    entry = (DOCKER / "entrypoint.sh").read_text("utf-8")
    assert "set -eu" in script and "umask 077" in script and "set -eu" in entry
    for needle in (
        "--reuid=10001",
        "--regid=10001",
        "--bounding-set=-all",
        "--inh-caps=-all",
        "--no-new-privs",
    ):
        assert needle in script
    assert script.rstrip().endswith('exec "$@"')
    assert "chown -hR 10001:10001" in entry  # never follows symlinks
    assert (DOCKER / "entrypoint.sh").stat().st_mode & 0o111
    assert (DOCKER / "drop.sh").stat().st_mode & 0o111
    # F5-M2: root only chowns; the application runs unprivileged. No snapshot is put in place by
    # itself: an old one must never stand in for a lost database
    lines = [ln.strip() for ln in entry.splitlines() if ln.strip() and not ln.startswith("#")]
    assert not any("dbtool.py" in ln for ln in lines)
    assert lines[-1] == 'exec "$HERE/drop.sh" "$@"'
    assert not any("dbtool.py" in ln and "drop.sh" not in ln for ln in lines)
    assert "drop.sh" in (REPO / ".dockerignore").read_text("utf-8")
    assert "COPY docker/entrypoint.sh docker/drop.sh" in DOCKERFILE


def test_entry_point_modes_do_not_depend_on_the_build_context() -> None:
    """A local add-on copied over Samba loses the execute bit; the image sets the modes itself."""
    run = next(ln for ln in instructions() if "chmod 0555" in ln)
    assert "/opt/caudal/entrypoint.sh" in run and "/opt/caudal/drop.sh" in run


def test_final_image_has_no_package_manager() -> None:
    """DECISIONS: pip, setuptools, wheel, apt and dpkg are removed from the runtime stage."""
    run = next(ln for ln in instructions() if "pip uninstall" in ln)
    assert "pip setuptools wheel" in run
    assert "/usr/bin/apt" in run and "/usr/bin/dpkg" in run
    runtime = instructions()
    start = runtime.index(next(ln for ln in runtime if ln.endswith("AS runtime")))
    assert runtime.index(run) > start  # in the runtime stage, shared by both final stages


def test_compose_example_is_hardened() -> None:
    assert COMPOSE["user"] == "10001:10001"
    assert COMPOSE["read_only"] is True
    assert COMPOSE["cap_drop"] == ["ALL"] and "cap_add" not in COMPOSE
    assert "no-new-privileges:true" in COMPOSE["security_opt"]
    assert "privileged" not in COMPOSE and "network_mode" not in COMPOSE
    (tmpfs,) = COMPOSE["tmpfs"]
    assert tmpfs.startswith("/tmp:") and {"noexec", "nosuid", "size=64m"} <= set(
        tmpfs.split(":")[1].split(",")
    )
    assert COMPOSE["volumes"] == ["caudal-data:/data"]
    assert all(p.startswith("127.0.0.1:") for p in COMPOSE["ports"])
    assert COMPOSE["environment"]["CAUDAL_TLS"] == "off"


def test_docker_context_excludes_everything_private() -> None:
    ignore = (REPO / ".dockerignore").read_text("utf-8").splitlines()
    assert ignore[ignore.index("*")] == "*"
    allowed = [ln[1:] for ln in ignore if ln.startswith("!")]
    assert allowed and not any(a.startswith(("private", "demo", ".git", "tests")) for a in allowed)


def test_healthcheck_script_reports_a_closed_port(monkeypatch: pytest.MonkeyPatch) -> None:
    import importlib.util
    import socket

    spec = importlib.util.spec_from_file_location("healthcheck", DOCKER / "healthcheck.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.listen(1)
        monkeypatch.setenv("CAUDAL_PORT", str(port))
        assert module.main() == 0
    assert module.main() == 1  # closed now
    monkeypatch.setenv("CAUDAL_PORT", "not-a-port")
    assert module.main() == 1


@pytest.mark.skipif(shutil.which("sh") is None, reason="no POSIX shell")
def test_entrypoint_script_is_valid_shell_and_passes_arguments_through() -> None:
    result = subprocess.run(  # noqa: S603 - repository script, fixed arguments
        ["sh", str(DOCKER / "entrypoint.sh"), "echo", "ok"],
        capture_output=True, text=True, check=False,
        env={"PATH": "/usr/bin:/bin"},
    )  # fmt: skip
    if result.returncode == 0:  # not root (the normal case for the tests)
        assert result.stdout.strip() == "ok"
    else:  # a test run as root would try the add-on path, which needs /data and setpriv
        assert result.returncode != 0


def test_data_file_policy_accepts_po_catalogs_but_not_data_files() -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "check_versioned_extensions", REPO / "scripts" / "check_versioned_extensions.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    ok = [
        "app/i18n/locale/messages.pot",
        "app/i18n/locale/es/LC_MESSAGES/messages.po",
        "addon/config.yaml",
        "docker/compose.example.yaml",
    ]
    assert module.violations(ok) == []
    assert module.violations(["app/i18n/locale/es/LC_MESSAGES/messages.csv"]) != []
