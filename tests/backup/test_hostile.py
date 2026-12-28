"""What a prepared copy tries, with the right password: each is refused and nothing stays (5.b,
5.g). The copies are sealed here, as someone who knows the format would."""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from app.auth.modes import Mode
from app.backup import format as fmt
from app.backup import restore, schema
from app.backup.database import session_on
from tests.api.conftest import Harness
from tests.backup import support as sup

NOW = "2025-01-01T00:00:00.000Z"
KEY = b"k" * 32


@dataclass
class World:
    """An empty installation and the database of a copy, to be spoilt."""

    target: Harness
    root: Path
    good: Path


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Iterator[World]:
    tmp = tmp_path_factory.mktemp("hostile")
    source = sup.installation(tmp / "source", Mode.STANDALONE, data=True)
    good = tmp / "good.db"
    with (
        closing(sqlite3.connect(tmp / "source" / "caudal.db")) as src,
        closing(sqlite3.connect(good)) as dst,
    ):
        src.backup(dst)
        dst.execute("PRAGMA journal_mode=DELETE")
    source.services.engine.dispose()
    target = sup.installation(tmp / "target", Mode.STANDALONE)
    yield World(target, tmp / "target", good)
    target.services.engine.dispose()


def seal(
    database: bytes, *, version: str = "1.0.2", revision: str = "0025", **others: bytes
) -> bytes:
    files = {"secret.key": KEY, "pepper.key": KEY}
    files |= {n.replace("_json", ".json"): d for n, d in others.items()}
    files["caudal.db"] = database
    index = fmt.Index.model_validate(
        {
            "version": version,
            "revision": revision,
            "files": tuple(
                {"name": n, "size": len(d), "sha256": hashlib.sha256(d).hexdigest()}
                for n, d in files.items()
            ),
        }
    )
    header = fmt.Header.new()
    key = fmt.derive_key(sup.COPY_PASSWORD, header)
    return b"".join(fmt.seal(key, header, fmt.content(index, [[d] for d in files.values()])))


def rested(world: World) -> None:
    """Without the wait that the failures of the test before have earned."""
    backups = world.target.services.backups
    backups._failures, backups._next_attempt = 0, 0.0


def outcome(world: World, data: bytes, password: str = sup.COPY_PASSWORD) -> str | None:
    """The code the user gets; whatever it is, nothing of the installation has changed and only
    the file as it was sent is left."""
    rested(world)
    before = {p.name: p.read_bytes() for p in world.root.glob("*.key")}
    error = sup.check(world.target, sup.send(world.target, data), password)
    assert {p.name: p.read_bytes() for p in world.root.glob("*.key")} == before
    assert sup.contents_of(world.target).empty
    assert not (world.root / "restore").exists()
    if error is not None:
        assert len(list((world.root / "tmp").iterdir())) == 1
    sup.post(world.target, "/backup/restore/cancel", {})
    assert list((world.root / "tmp").iterdir()) == []
    return None if error is None else str(error["error"])


def spoilt(world: World, tmp_path: Path, change: Callable[[sqlite3.Connection], Any]) -> bytes:
    path = tmp_path / "bad.db"
    shutil.copy(world.good, path)
    with closing(sqlite3.connect(path)) as conn:
        change(conn)
        conn.commit()
    return path.read_bytes()


def test_the_good_one_opens(world: World) -> None:
    """So that the rest are refused for what they carry and not for how they are made here."""
    assert outcome(world, seal(world.good.read_bytes())) is None


SCHEMAS = {
    "trigger": "CREATE TRIGGER t AFTER INSERT ON movement BEGIN DELETE FROM account; END",
    "view": "CREATE VIEW v AS SELECT * FROM app_user",
    "table": "CREATE TABLE extra (a)",
    "index": "CREATE INDEX extra ON movement (amount)",
    "virtual table": "CREATE VIRTUAL TABLE extra USING fts5(a)",
    "column": "ALTER TABLE account ADD COLUMN extra TEXT",
    "missing index": "DROP INDEX ix_movement_batch",
    "missing table": "DROP TABLE price_replaced",
    "statistics": "ANALYZE",
}


@pytest.mark.parametrize("name", SCHEMAS)
def test_a_valid_database_with_another_schema(name: str, world: World, tmp_path: Path) -> None:
    data = spoilt(world, tmp_path, lambda c: c.execute(SCHEMAS[name]))
    assert outcome(world, seal(data)) == "E_BACKUP_OPEN"


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (
            "CHECK (role IN ('admin', 'viewer', 'guest'))",
            "CHECK (role IN ('admin', 'viewer', 'x'))",
        ),
        ("failed_logins >= 0", "failed_logins >= 0 -- "),
        ("role TEXT", "role TEXT COLLATE NOCASE"),
        ("DEFAULT 'guest'", "DEFAULT 'admin'"),
        ("username TEXT NOT NULL", "username TEXT"),
    ],
    ids=["check", "comment", "collation", "default", "not null"],
)
def test_a_table_rewritten_by_hand(old: str, new: str, world: World, tmp_path: Path) -> None:
    """`writable_schema`: SQLite still says that the database is whole."""

    def change(conn: sqlite3.Connection) -> None:
        (sql,) = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'app_user'").fetchone()
        assert old in sql, sql
        conn.execute("PRAGMA writable_schema=ON")
        conn.execute(
            "UPDATE sqlite_master SET sql = ? WHERE name = 'app_user'", (sql.replace(old, new),)
        )

    assert outcome(world, seal(spoilt(world, tmp_path, change))) == "E_BACKUP_OPEN"


ROWS: dict[str, tuple[str, ...]] = {
    "orphan": ("PRAGMA foreign_keys=OFF", "UPDATE movement SET account_id = 999 WHERE id = 1"),
    "against a rule": (
        "PRAGMA ignore_check_constraints=ON", "UPDATE app_user SET role = 'root' WHERE id = 1",
    ),
    "another revision": ("UPDATE alembic_version SET version_num = '0024'",),
    "two revisions": ("INSERT INTO alembic_version VALUES ('0024')",),
    "costly password": (
        "UPDATE app_user SET password_hash = '$argon2id$v=19$m=4194304,t=3,p=4$"
        "c29tZXNhbHRzb21lc2FsdA$c29tZWhhc2hzb21laGFzaHNvbWVoYXNoc29tZWhhc2g' WHERE id = 2",
    ),
    "no hash": ("UPDATE app_user SET password_hash = 'x' WHERE id = 2",),
    "date": ("UPDATE movement SET trade_date = 'yesterday' WHERE id = 1",),
}  # fmt: skip


@pytest.mark.parametrize("name", ROWS)
def test_rows_that_caudal_never_writes(name: str, world: World, tmp_path: Path) -> None:
    def change(conn: sqlite3.Connection) -> None:
        for statement in ROWS[name]:
            conn.execute(statement)

    assert outcome(world, seal(spoilt(world, tmp_path, change))) == "E_BACKUP_OPEN"


def _in(**time: int) -> str:
    at = datetime.now(UTC) + timedelta(**time)
    return at.strftime("%Y-%m-%dT%H:%M:%S.000Z")


NOBODY: dict[str, str] = {
    "no administrator": "role = 'viewer'",
    "disabled administrator": "disabled = 1",
    "expired administrator": "initial_password_expires_at = '2020-01-01T00:00:00.000Z'",
    "about to expire": f"initial_password_expires_at = '{_in(minutes=50)}'",
}


@pytest.mark.parametrize("name", NOBODY)
def test_nobody_could_administer(name: str, world: World, tmp_path: Path) -> None:
    """A copy made well, with its password: the reason is told, and it is no wrong password."""
    data = spoilt(world, tmp_path, lambda c: c.execute(f"UPDATE app_user SET {NOBODY[name]}"))  # noqa: S608
    assert outcome(world, seal(data)) == "E_BACKUP_NO_ADMIN"
    assert world.target.services.backups._failures == 0


def test_the_password_of_the_administrator_expires_before_confirming(
    world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    change = f"UPDATE app_user SET initial_password_expires_at = '{_in(minutes=90)}'"  # noqa: S608
    data = seal(spoilt(world, tmp_path, lambda c: c.execute(change)))
    rested(world)
    assert sup.check(world.target, sup.send(world.target, data)) is None
    restarts: list[int] = []
    monkeypatch.setattr(world.target.services.backups, "restart", lambda: restarts.append(1))
    monkeypatch.setattr(restore, "ENOUGH_TO_SIGN_IN", timedelta(minutes=91))  # time goes by
    body = {"word": "restaurar", "both": False, **sup.CONFIRM}
    assert sup.post(world.target, "/backup/restore/confirm", body).status_code == 202
    error = sup.status(world.target)["error"]
    assert error is not None
    assert error["error"] == "E_BACKUP_NO_ADMIN"
    assert restarts == []
    assert not (world.root / "restore").exists()
    assert list((world.root / "tmp").iterdir()) == []


def test_not_a_database_or_a_damaged_one(world: World) -> None:
    good = world.good.read_bytes()
    middle = len(good) // 2 // 4096 * 4096
    for data in (
        b"not a database" * 100,
        good[:100] + b"\xff" * (len(good) - 100),
        good[: len(good) // 2],
        good[:4096] + bytes(len(good) - 4096),
        good[:middle] + b"\xa5" * 4096 * 20 + good[middle + 4096 * 20 :],
    ):
        assert outcome(world, seal(data)) == "E_BACKUP_OPEN"


def test_small_files_that_are_not_ours(world: World) -> None:
    good = world.good.read_bytes()
    assert outcome(world, seal(good, provider_keys_json=b'{"keys": {"x": 1}}')) == "E_BACKUP_OPEN"


def test_wrong_password_and_damaged_file_are_the_same_answer(world: World) -> None:
    data = seal(world.good.read_bytes())
    assert outcome(world, data, "another password 99") == "E_BACKUP_OPEN"
    assert outcome(world, data[:-1]) == "E_BACKUP_OPEN"
    middle = bytearray(data)
    middle[len(data) // 2] ^= 1
    assert outcome(world, bytes(middle)) == "E_BACKUP_OPEN"


def test_versions(world: World, tmp_path: Path) -> None:
    good = world.good.read_bytes()
    rested(world)
    r = sup.check(world.target, sup.send(world.target, seal(good, version="9.3.0")))
    here = world.target.services.config.version
    assert r is not None
    assert {k: r[k] for k in ("error", "version", "here")} == {
        "error": "E_BACKUP_NEWER", "version": "9.3.0", "here": here,
    }  # fmt: skip
    assert outcome(world, seal(good, version="9.3.0", revision="9999")) == "E_BACKUP_NEWER"
    assert outcome(world, seal(good, revision="9999")) == "E_BACKUP_OPEN"
    assert outcome(world, seal(good, version="1.0.2whatever")) == "E_BACKUP_OPEN"


# ------------------------------------------------------------------------------ the schema


def _database(path: Path, revision: str) -> None:
    from alembic import command

    from app.db.engine import alembic_config, create_db_engine

    engine = create_db_engine(path)
    command.upgrade(alembic_config(engine), revision)
    engine.dispose()
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("PRAGMA journal_mode=DELETE")


@pytest.mark.filterwarnings("ignore::sqlalchemy.exc.SAWarning")
def test_an_older_copy_is_brought_up_to_date(world: World, tmp_path: Path) -> None:
    """The schema of 1.0.2 (0022) with a user and an account in it."""
    old = tmp_path / "old.db"
    _database(old, "0022")
    with closing(sqlite3.connect(world.good)) as good, closing(sqlite3.connect(old)) as conn:
        for table in ("app_user", "institution", "account", "movement"):
            columns = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
            names = ", ".join(columns)
            marks = ", ".join("?" * len(columns))
            rows = good.execute(f"SELECT {names} FROM {table}").fetchall()  # noqa: S608
            conn.executemany(f"INSERT INTO {table} ({names}) VALUES ({marks})", rows)  # noqa: S608
        conn.commit()
    data = seal(old.read_bytes(), version="1.0.1", revision="0022")
    rested(world)
    assert sup.check(world.target, sup.send(world.target, data)) is None
    seen = sup.preview(world.target)
    assert (seen["older"], seen["version"], seen["movements"]) == (True, "1.0.1", 3)
    opened = world.target.services.backups._upload.opened
    path = world.root / "tmp" / opened.files["caudal.db"].token
    with session_on(path) as session:
        assert session.connection().exec_driver_sql(
            "SELECT version_num FROM alembic_version"
        ).scalar() == max(schema.known_revisions())
    sup.post(world.target, "/backup/restore/cancel", {})


# In a process of its own, because the order in which SQLAlchemy writes the constraints of a
# rebuilt table changes with the seed of the hashes of Python.
_ANOTHER = """
import sys, warnings
from pathlib import Path
warnings.simplefilter("ignore")
from tests.backup.test_hostile import _database
for revision in ("0022", "0025"):
    _database(Path(sys.argv[1]), revision)
"""


def test_a_database_upgraded_from_1_0_2_has_the_schema_of_a_new_one(tmp_path: Path) -> None:
    import os
    import subprocess
    import sys

    texts = set()
    for seed in ("1", "2", "3"):
        path = tmp_path / f"{seed}.db"
        subprocess.run(  # noqa: S603
            [sys.executable, "-c", _ANOTHER, str(path)], check=True, timeout=110,
            env={**os.environ, "PYTHONHASHSEED": seed},
        )  # fmt: skip
        with closing(sqlite3.connect(path)) as conn:
            texts.add(json.dumps(conn.execute("SELECT name, sql FROM sqlite_master").fetchall()))
            assert schema.same_schema(conn, "0025")
            assert not schema.same_schema(conn, "0024")
    assert len(texts) > 1, "the texts no longer differ: the comparison could be simpler"


def test_quoted_words_of_the_language_are_not_names() -> None:
    assert schema._items('CREATE TABLE "movement" (a)') == schema._items(
        "CREATE TABLE movement (a)"
    )
    assert schema._items('CREATE TABLE t (a CHECK (a IS "NULL"))') != schema._items(
        "CREATE TABLE t (a CHECK (a IS NULL))"
    )
    assert schema._items("CREATE TABLE t (a DEFAULT 'X')") != schema._items(
        "CREATE TABLE t (a DEFAULT 'x')"
    )


def test_only_what_was_inspected_is_opened_to_write() -> None:
    """``session_on`` trusts the schema: a new caller has to run ``inspect`` first, as these do
    (or work on a snapshot of ours, as ``create.py``)."""
    root = Path(schema.__file__).parents[1]
    callers = {
        str(path.relative_to(root))
        for path in root.rglob("*.py")
        if "session_on(" in path.read_text("utf-8")
    }
    assert callers == {
        "backup/create.py",
        "backup/database.py",
        "backup/examine.py",
        "backup/restore.py",
    }
