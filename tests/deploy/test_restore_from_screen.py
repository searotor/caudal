"""Stage 5, criterion 5.i: the encrypted copy and its restoration through the pages, with the
standalone service as ``docker/compose.example.yaml`` declares it: no root, read-only file system
except ``/data`` and no capabilities. The restoration starts the application again inside the same
container, which never stops."""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path

from app.auth.modes import Mode
from tests.backup.process import Visitor
from tests.deploy.support import Stack

BANK = "Invented Bank"


def test_a_copy_goes_from_one_container_to_another(
    stack_factory: Callable[..., Stack], tmp_path: Path
) -> None:
    source = stack_factory()
    source.up()
    first = Visitor(source.base, Mode.STANDALONE, source.setup_token)
    first.first_admin()
    first.add_institution(BANK)
    first.add_account()
    first.make_copy(tmp_path / "copy.caudal")
    source.down()

    target = stack_factory()
    target.up()
    assert target.inspect("{{.HostConfig.ReadonlyRootfs}}") == "true"
    started = target.inspect("{{.State.StartedAt}}")
    second = Visitor(target.base, Mode.STANDALONE, target.setup_token)
    second.first_admin()
    second.send(tmp_path / "copy.caudal")
    second.confirm()
    end = time.monotonic() + 120
    while "RESTORE_FINISHED" not in (logs := target.logs()):
        assert time.monotonic() < end, logs[-3000:]
        time.sleep(1)
    target.wait_healthy()
    assert second.sign_in() == 200  # a user of the copy, with the keys of the copy
    assert second.institutions() == [BANK]
    assert target.inspect("{{.State.StartedAt}} {{.RestartCount}}") == f"{started} 0"
    assert target.exec("ls -A /data/tmp; ls -d /data/restore*").stdout.strip() == ""
    logs = target.logs()
    assert "Traceback" not in logs
    assert "STARTUP_REFUSED" not in logs
