"""Phase 6 criterion 5: hot backup, restore into a clean volume, identical summary, damaged DB.

The demo database (invented data, generated on the runner) is put in the ``/data`` volume of the
standalone service; the first administrator is created through ``/setup``; a hot snapshot is
taken with ``dbtool.py snapshot`` while the application runs and is copied, with the key files,
to a backup volume (what ``docs/BACKUP.md`` describes); a second, clean stack gets that backup,
``dbtool.py restore`` puts the snapshot in place and the application starts on it.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from tests.deploy.conftest import volume_job
from tests.deploy.support import (
    PASSWORD,
    USERNAME,
    Stack,
    create_first_admin,
    login,
    run,
    summary,
)

# What a backup keeps of /data: everything except the live database files and tmp/ (the same
# list as ``backup_exclude`` of the add-on), plus the snapshot.
BACKUP_SCRIPT = (
    "set -eu; mkdir -p /backup; cd /data; "
    "tar cf - --anchored --exclude=./caudal.db --exclude=./caudal.db-wal --exclude=./caudal.db-shm "
    "--exclude=./tmp . | (cd /backup && tar xf -); "
    "chown -R 10001:10001 /backup; ls /backup/snapshot/caudal.db; test ! -e /backup/caudal.db"
)
RESTORE_SCRIPT = "set -eu; cp -a /backup/. /data/; chown -R 10001:10001 /data; chmod 700 /data"


def _seed(image: str, stack: Stack, demo_db: Path) -> None:
    """Copy the demo database (an SQLite backup, so one self-contained file) into the volume."""
    single = demo_db.parent / "seed" / "caudal.db"
    single.parent.mkdir(exist_ok=True)
    src, dst = sqlite3.connect(demo_db), sqlite3.connect(single)
    try:
        src.backup(dst)
        dst.execute("PRAGMA journal_mode=DELETE")
    finally:
        dst.close()
        src.close()
    volume_job(
        image, stack.volume, "cp /seed/caudal.db /data/ && chown -R 10001:10001 /data",
        extra=("-v", f"{single.parent}:/seed:ro"),
    )  # fmt: skip


@pytest.fixture
def backup_volume(image: str) -> Any:
    name = f"caudal-deploy-backup-{Path(image.replace(':', '_').replace('/', '_')).name[:20]}"
    import secrets

    name = f"{name}-{secrets.token_hex(3)}"
    run("docker", "volume", "create", name)
    yield name
    run("docker", "volume", "rm", "-f", name, check=False)


def test_backup_and_restore_keep_the_summary(
    image: str,
    baseline: Any,
    stack_factory: Callable[..., Stack],
    backup_volume: str,
) -> None:
    # 1. the demo database in a volume, the application running on it
    source = stack_factory()
    source.create()
    _seed(image, source, baseline.root / "caudal.db")
    source.up()
    source.wait_healthy()
    cookie = create_first_admin(source.base, source.setup_token)
    before = summary(source.base, cookie)
    assert before and any(before.values()), "the demo summary is empty"
    assert before.get("net_worth") not in (None, "", "0.00"), "the demo net worth is zero"

    # 2. hot backup while it runs: online-backup snapshot, then the files of the backup
    snap = source.exec("python /opt/caudal/dbtool.py snapshot")
    assert snap.returncode == 0, snap.stderr
    volume_job(image, source.volume, BACKUP_SCRIPT, extra=("-v", f"{backup_volume}:/backup"))
    assert source.exec("python /opt/caudal/dbtool.py cleanup").returncode == 0
    assert source.exec("test ! -e /data/snapshot").returncode == 0
    source.down()

    # 3. a clean installation: new volume, backup put in place, restore, start
    target = stack_factory()
    target.create()
    volume_job(image, target.volume, RESTORE_SCRIPT, extra=("-v", f"{backup_volume}:/backup:ro"))
    done = run(
        "docker", "run", "--rm", "--read-only", "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges:true", "-v", f"{target.volume}:/data",
        image, "python", "/opt/caudal/dbtool.py", "restore",
    )  # fmt: skip
    assert "I_RESTORED" in done.stderr
    target.up()
    target.wait_healthy()
    logs = target.logs()
    assert "STARTUP_REFUSED" not in logs and "E_DB_" not in logs and "Traceback" not in logs
    assert "LISTENING" in logs  # the start-up check (integrity_check and revision) passed

    # 4. same users (the keys came with the backup) and the same figures
    assert USERNAME and PASSWORD
    after = summary(target.base, login(target.base))
    assert after == before


@pytest.mark.parametrize("damage", ["header", "truncate", "middle"])
def test_a_damaged_database_does_not_start_in_the_container(
    image: str,
    baseline: Any,
    stack_factory: Callable[..., Stack],
    damage: str,
) -> None:
    stack = stack_factory(no_restart=True)
    stack.create()
    _seed(image, stack, baseline.root / "caudal.db")
    script = {
        "header": "dd if=/dev/zero of=/data/caudal.db bs=1 count=100 conv=notrunc",
        "truncate": "s=$(stat -c %s /data/caudal.db); truncate -s $((s / 8192 * 4096)) /data/caudal.db",
        # A page in use, never a free one: SQLite's integrity_check does not read free pages, so
        # overwriting "the middle of the file" only failed when it happened to hit live data.
        # The root page of `movement` (an interior b-tree page on the demo) is always checked.
        "middle": (
            "p=$(python -I -c \"import sqlite3; c = sqlite3.connect('/data/caudal.db'); "
            "print(c.execute(\\\"select rootpage from sqlite_master where name = 'movement'\\\")"
            '.fetchone()[0] - 1)"); '
            "dd if=/dev/urandom of=/data/caudal.db bs=4096 count=1 seek=$p conv=notrunc"
        ),
    }[damage]
    volume_job(image, stack.volume, script)
    stack.compose("up", "-d", "--no-deps", check=False)
    cid = stack.container_id()
    code = int(run("docker", "wait", cid, timeout=180).stdout.strip())
    logs = stack.logs()
    assert code == 1, logs
    assert "STARTUP_REFUSED" in logs
    assert any(c in logs for c in ("E_DB_CORRUPT", "E_DB_INTEGRITY", "E_DB_UNREADABLE")), logs
    assert "LISTENING" not in logs and "Traceback" not in logs
