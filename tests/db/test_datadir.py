from __future__ import annotations

import logging
import os
import stat
from collections.abc import Iterator
from pathlib import Path

import pytest

from app.db.datadir import (
    DataDirError,
    check_permissions,
    prepare_data_dir,
    repair_key_files,
)
from app.db.engine import create_db_engine, upgrade_to_head


@pytest.fixture(autouse=True)
def restore_umask() -> Iterator[None]:
    old = os.umask(0o022)  # whatever ran before in this process
    yield
    os.umask(old)


def mode(p: Path) -> int:
    return stat.S_IMODE(p.stat().st_mode)


def test_modes(tmp_path: Path) -> None:
    os.umask(0o022)  # a permissive environment must not matter
    paths = prepare_data_dir(tmp_path / "data")
    assert mode(paths.db) == 0o600
    assert mode(paths.secret_key) == 0o600
    assert mode(paths.pepper_key) == 0o600
    assert mode(paths.tmp) == 0o700
    assert mode(paths.root) == 0o700
    assert paths.secret_key.stat().st_size == 32
    assert paths.pepper_key.stat().st_size == 32
    assert paths.secret_key.read_bytes() != paths.pepper_key.read_bytes()
    assert check_permissions(paths) == []


def test_wal_side_files_stay_private(tmp_path: Path) -> None:
    paths = prepare_data_dir(tmp_path / "data")
    engine = create_db_engine(paths.db)
    upgrade_to_head(engine)
    with engine.connect():
        for suffix in ("-wal", "-shm"):
            side = paths.db.with_name(paths.db.name + suffix)
            if side.exists():
                assert mode(side) & 0o077 == 0
    engine.dispose()
    assert check_permissions(paths) == []


def test_keys_never_overwritten(tmp_path: Path) -> None:
    paths = prepare_data_dir(tmp_path / "data")
    before = (paths.secret_key.read_bytes(), paths.pepper_key.read_bytes())
    prepare_data_dir(tmp_path / "data")
    assert (paths.secret_key.read_bytes(), paths.pepper_key.read_bytes()) == before


def test_invalid_existing_key_is_refused_not_replaced(tmp_path: Path) -> None:
    root = tmp_path / "data"
    root.mkdir()
    (root / "secret.key").write_bytes(b"short")
    with pytest.raises(DataDirError) as info:
        prepare_data_dir(root)
    assert info.value.code == "E_KEY_INVALID"
    assert (root / "secret.key").read_bytes() == b"short"


def test_symlinked_key_is_refused(tmp_path: Path) -> None:
    root = tmp_path / "data"
    root.mkdir()
    target = tmp_path / "elsewhere"
    target.write_bytes(b"x" * 32)
    (root / "secret.key").symlink_to(target)
    with pytest.raises(DataDirError):
        prepare_data_dir(root)


@pytest.mark.parametrize("name", ["tmp", "caudal.db"])
def test_symlinked_tmp_or_db_is_refused(tmp_path: Path, name: str) -> None:
    root = tmp_path / "data"
    root.mkdir()
    target = tmp_path / "elsewhere"
    target.mkdir(mode=0o755)
    (root / name).symlink_to(target)
    with pytest.raises(DataDirError) as info:
        prepare_data_dir(root)
    assert info.value.code == "E_DATA_SYMLINK"
    assert stat.S_IMODE(target.stat().st_mode) == 0o755  # target untouched


def test_lax_permissions_are_reported_with_codes_only(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    paths = prepare_data_dir(tmp_path / "data")
    paths.secret_key.chmod(0o644)
    paths.tmp.chmod(0o755)
    paths.db.chmod(0o666)
    child = paths.tmp / "upload.bin"
    child.write_bytes(b"x")
    child.chmod(0o644)
    with caplog.at_level(logging.WARNING):
        problems = check_permissions(paths)
    assert problems == ["W_PERM_DB", "W_PERM_SECRET_KEY", "W_PERM_TMP", "W_PERM_TMP_FILE"]
    assert [r.getMessage() for r in caplog.records] == problems
    assert all(str(tmp_path) not in r.getMessage() for r in caplog.records)


def test_key_files_are_made_private_again_at_start(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    paths = prepare_data_dir(tmp_path / "d")
    provider = paths.root / "provider_keys.json"
    provider.write_text("{}")
    outside = tmp_path / "outside"
    outside.write_text("x")
    outside.chmod(0o644)
    paths.pepper_key.chmod(0o640)
    provider.chmod(0o644)
    kept = paths.pepper_key.read_bytes()
    paths.secret_key.unlink()
    paths.secret_key.symlink_to(outside)
    repair_key_files(paths)
    assert [stat.S_IMODE(p.stat().st_mode) for p in (paths.pepper_key, provider, outside)] == [
        0o600,
        0o600,
        0o644,  # a link is never followed
    ]
    assert paths.pepper_key.read_bytes() == kept
    assert caplog.text.count("W_KEYS_MODE_FIXED") == 2
