"""Phase 6 criterion 4: the standalone image run as ``docker/compose.example.yaml`` declares it.

Read-only root file system, ``/data`` volume, ``/tmp`` tmpfs ``noexec,nosuid`` of 64 MiB,
``cap_drop: ALL``, ``no-new-privileges`` and UID 10001, checked from inside and from outside.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest

from tests.deploy.support import Stack, http


@pytest.fixture
def running(stack_factory: Callable[..., Stack]) -> Stack:
    stack = stack_factory()
    stack.up()
    stack.wait_healthy()
    return stack


def test_runs_as_uid_10001_with_a_read_only_root(running: Stack) -> None:
    assert running.exec("id -u").stdout.strip() == "10001"
    assert running.exec("id -g").stdout.strip() == "10001"
    assert running.inspect("{{.Config.User}}") == "10001:10001"
    assert running.inspect("{{.HostConfig.ReadonlyRootfs}}") == "true"
    for path in ("/opt/caudal/x", "/etc/caudal-x", "/usr/local/x", "/x", "/opt/venv/x"):
        assert running.exec(f"touch {path}").returncode != 0, path
    assert running.exec("touch /data/ok && rm /data/ok").returncode == 0
    assert running.exec("touch /tmp/ok && rm /tmp/ok").returncode == 0


def test_tmp_is_a_noexec_nosuid_tmpfs_of_64_mib(running: Stack) -> None:
    mounts = running.exec("grep ' /tmp ' /proc/mounts").stdout
    options = set(mounts.split()[3].split(","))
    assert mounts.split()[2] == "tmpfs"
    assert {"noexec", "nosuid", "size=65536k"} <= options, mounts
    script = "printf '#!/bin/sh\\necho executed\\n' > /tmp/probe.sh && chmod +x /tmp/probe.sh"
    assert running.exec(script).returncode == 0
    attempt = running.exec("/tmp/probe.sh")
    assert attempt.returncode != 0 and "executed" not in attempt.stdout
    assert "denied" in (attempt.stderr + attempt.stdout).lower()


def test_no_capabilities_and_no_new_privileges(running: Stack) -> None:
    status = running.exec("cat /proc/1/status").stdout
    fields = dict(ln.split(":\t", 1) for ln in status.splitlines() if ":\t" in ln)
    for name in ("CapInh", "CapPrm", "CapEff", "CapBnd", "CapAmb"):
        assert int(fields[name].strip(), 16) == 0, (name, fields[name])
    assert fields["NoNewPrivs"].strip() == "1"
    assert running.inspect("{{.HostConfig.CapDrop}}") == "[ALL]"
    assert running.inspect("{{.HostConfig.Privileged}}") == "false"


def test_healthcheck_and_login_page(running: Stack) -> None:
    assert running.inspect("{{.State.Health.Status}}") == "healthy"
    assert running.exec("python /opt/caudal/healthcheck.py").returncode == 0
    page = http(f"{running.base}/login", headers={"Accept": "text/html"})
    assert page.status == 200
    assert 'name="password"' in page.body
    csp = page.headers["content-security-policy"]
    assert "'unsafe-inline'" not in csp and "'unsafe-eval'" not in csp
    # published on the loopback interface only
    ports = running.inspect("{{json .HostConfig.PortBindings}}")
    assert '"HostIp":"127.0.0.1"' in ports and '"HostIp":""' not in ports
    assert "Traceback" not in running.logs()


def test_the_example_file_is_what_runs(running: Stack) -> None:
    """The override changes the image, the port and the token only; nothing else."""
    config = running.compose("config", "--format", "json").stdout
    import json

    service = json.loads(config)["services"]["caudal"]
    assert service["read_only"] is True
    assert service["user"] == "10001:10001"
    assert service["cap_drop"] == ["ALL"]
    assert "cap_add" not in service and not service.get("privileged")
    assert service["security_opt"] == ["no-new-privileges:true"]
    (tmpfs,) = service["tmpfs"]
    assert tmpfs.startswith("/tmp:") and "noexec" in tmpfs and "nosuid" in tmpfs
    assert [v["target"] for v in service["volumes"]] == ["/data"]
