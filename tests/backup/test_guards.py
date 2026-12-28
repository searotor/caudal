"""Protections that nothing else would miss: each of these fails without its own."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from app import __main__ as main
from app.auth.modes import Mode
from app.backup import place
from app.db.premigrate import DIR_NAME
from tests.backup import support as sup
from tests.backup.test_hostile import NOW, World, outcome, rested, seal, spoilt, world

__all__ = ["world"]


def test_the_open_sessions_of_a_prepared_copy_do_not_come_in(world: World, tmp_path: Path) -> None:
    """Making a copy leaves them out, but this one was not made by Caudal: whoever prepared it
    would be signed in."""

    def change(conn: sqlite3.Connection) -> None:
        conn.execute(
            "INSERT INTO user_session (token_sha256, public_id, user_id, created_at, last_seen_at, "
            "idle_expires_at, absolute_expires_at) VALUES (?, ?, 1, ?, ?, ?, ?)",
            ("a" * 64, "b" * 32, NOW, NOW, "2099-01-01T00:00:00.000Z", "2099-01-01T00:00:00.000Z"),
        )
        conn.execute("INSERT INTO setting (key, value) VALUES ('allowed_hosts', '[\"x.example\"]')")

    rested(world)
    data = seal(spoilt(world, tmp_path, change))
    assert sup.check(world.target, sup.send(world.target, data)) is None
    opened = world.target.services.backups._upload.opened
    with closing(sqlite3.connect(world.root / "tmp" / opened.files["caudal.db"].token)) as conn:
        assert conn.execute("SELECT count(*) FROM user_session").fetchone() == (0,)
        assert conn.execute(
            "SELECT count(*) FROM setting WHERE key = 'allowed_hosts'"
        ).fetchone() == (0,)
    sup.post(world.target, "/backup/restore/cancel", {})


def test_an_index_that_does_not_match_its_table(world: World, tmp_path: Path) -> None:
    """Our schema and values that load, but the searches would not find a row."""
    path = tmp_path / "bad.db"
    path.write_bytes(world.good.read_bytes())
    name = ("ix_movement_batch",)
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("PRAGMA writable_schema=ON")
        index = conn.execute("SELECT * FROM sqlite_master WHERE name = ?", name).fetchone()
        conn.execute("DELETE FROM sqlite_master WHERE name = ?", name)
        conn.commit()
    with closing(sqlite3.connect(path)) as conn:  # it does not know the index: it is not updated
        columns = ", ".join(
            str(r[1]) for r in conn.execute("PRAGMA table_info(movement)") if r[1] != "id"
        )
        conn.execute(
            f"INSERT INTO movement ({columns}) SELECT {columns} FROM movement WHERE id = 1"  # noqa: S608
        )
        conn.execute("PRAGMA writable_schema=ON")
        conn.execute("INSERT INTO sqlite_master VALUES (?, ?, ?, ?, ?)", index)
        conn.commit()
    assert outcome(world, seal(path.read_bytes())) == "E_BACKUP_OPEN"


@pytest.mark.parametrize("name", ["caudal.db", "secret.key"])
def test_what_waits_is_not_placed_if_it_changed(name: str, tmp_path: Path) -> None:
    source = sup.installation(tmp_path / "source", Mode.STANDALONE, data=True)
    data = sup.make_copy(source)
    source.services.engine.dispose()
    target = sup.installation(tmp_path / "target", Mode.STANDALONE)
    root = tmp_path / "target"
    sup.restore(target, data)
    before = (root / "secret.key").read_bytes()
    file = root / "restore" / "new" / name
    changed = bytearray(file.read_bytes())
    changed[-1] ^= 1  # the same size
    file.write_bytes(changed)
    assert place.place_pending(root) is place.Outcome.DISCARDED
    assert (root / "secret.key").read_bytes() == before
    assert not list(root.glob("restore*"))


def test_the_copies_of_the_installation_replaced_go_with_it(tmp_path: Path) -> None:
    source = sup.installation(tmp_path / "source", Mode.STANDALONE, data=True)
    data = sup.make_copy(source)
    source.services.engine.dispose()
    target = sup.installation(tmp_path / "target", Mode.STANDALONE)
    root = tmp_path / "target"
    old = root / DIR_NAME / "caudal-0022.db"
    old.parent.mkdir(mode=0o700, exist_ok=True)
    old.write_bytes(b"of the one replaced")
    main._up(root)  # an ordinary start keeps it
    assert old.exists()
    sup.restore(target, data)
    app = sup.reopen(root, Mode.STANDALONE)
    app.state.services.engine.dispose()
    main._up(root)
    assert not old.exists()


def test_the_start_makes_the_key_files_private(tmp_path: Path) -> None:
    root = tmp_path / "data"
    sup.installation(root, Mode.STANDALONE).services.engine.dispose()
    keys = [root / name for name in ("secret.key", "pepper.key", "provider_keys.json")]
    keys[2].write_bytes(b'{"keys": {}}')
    for key in keys:
        key.chmod(0o644)
    sup.reopen(root, Mode.STANDALONE).state.services.engine.dispose()
    assert [key.stat().st_mode & 0o777 for key in keys] == [0o600] * 3
