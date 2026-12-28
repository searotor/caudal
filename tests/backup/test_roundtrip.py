"""A copy made in one installation and restored in another, in both modes (5.a, 5.d, 5.i)."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from starlette.testclient import TestClient

from app.auth.modes import Mode
from app.backup.place import Outcome, finish
from app.db import models as m
from tests.api.conftest import PASSWORD, PROXY, Harness, build_harness, ha_headers
from tests.backup import support as sup
from tests.golden import figures, households

HA, SA = Mode.INGRESS, Mode.STANDALONE
JSON = {"Accept": "application/json"}


@pytest.fixture
def made() -> Iterator[list[Harness]]:
    out: list[Harness] = []
    yield out
    for h in out:
        h.services.engine.dispose()


def rows(db: Path) -> dict[str, list[tuple[Any, ...]]]:
    with closing(sqlite3.connect(db)) as conn:
        names = [
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
            if r[0] not in {"user_session", "audit_log", "sqlite_sequence", "setting", "app_user"}
        ]
        return {n: conn.execute(f'SELECT * FROM "{n}" ORDER BY 1').fetchall() for n in names}  # noqa: S608


def test_the_figures_are_the_ones_of_the_golden_file(tmp_path: Path) -> None:
    """5.a, with every figure of the invented household of tests/golden."""
    document, today = households.small_document(tmp_path / "demo")
    households.write_database(document, tmp_path / "small.db", today)
    (tmp_path / "source").mkdir()
    for key in ("secret.key", "pepper.key"):  # the ones the figures are computed with
        (tmp_path / "source" / key).write_bytes(households.SECRET)
        (tmp_path / "source" / key).chmod(0o600)
    source = build_harness(
        tmp_path / "source", HA, db_source=tmp_path / "small.db",
        app_options={"today": lambda: today},
    )  # fmt: skip
    data = sup.make_copy(source)
    source.services.engine.dispose()
    target = sup.installation(tmp_path / "target", HA)
    sup.restore(target, data)
    app = sup.reopen(tmp_path / "target", HA, today)
    assert app.state.services.paths.restored is Outcome.PLACED
    app.state.services.engine.dispose()
    for key in ("secret.key", "pepper.key"):
        assert (tmp_path / "target" / key).read_bytes() == (tmp_path / "source" / key).read_bytes()
    found = figures.snapshot(
        tmp_path / "target" / "caudal.db", tmp_path / "again", today, whole=True
    )
    golden = Path(figures.__file__).with_name("small.json").read_text("utf-8")
    assert json.loads(found) == json.loads(golden)
    assert found == golden


@pytest.mark.parametrize("mode", [HA, SA], ids=["ingress", "standalone"])
def test_everything_comes_back(mode: Mode, tmp_path: Path, made: list[Harness]) -> None:
    source = sup.installation(tmp_path / "source", mode, data=True)
    keys = {"keys": {"eodhd": {"key": "invented-key-1", "set_at": "2025-01-01T00:00:00Z"}}}
    (tmp_path / "source" / "provider_keys.json").write_text(json.dumps(keys))
    (tmp_path / "source" / "provider_keys.json").chmod(0o600)
    r = sup.post(source, "/settings", {"stale_price_days": 9})
    assert r.status_code == 200, r.text
    data = sup.make_copy(source)
    source.services.engine.dispose()

    target = sup.installation(tmp_path / "target", mode)
    before = target.clients["admin"]
    assert sup.check(target, sup.send(target, data)) is None
    seen = sup.preview(target)
    assert (seen["accounts"], seen["movements"]) == (2, 3)
    assert (seen["first"], seen["last"]) == ("2023-01-03", "2025-12-22")
    assert seen["users"] == 3
    assert seen["older"] is False
    # nothing has changed yet
    assert target.services.backups.preview is not None
    assert sup.contents_of(target).empty
    sup.confirm(target)
    target.services.engine.dispose()

    app = sup.reopen(tmp_path / "target", mode)
    services = app.state.services
    made.append(Harness(mode, app, services))
    assert services.paths.restored is Outcome.PLACED
    assert finish(tmp_path / "target")
    assert not (tmp_path / "target" / "restore").exists()
    old, new = rows(tmp_path / "source" / "caudal.db"), rows(tmp_path / "target" / "caudal.db")
    assert old.keys() == new.keys()
    old.pop("ha_user"), new.pop("ha_user")  # its times of last visit; tested below
    assert old == new
    for name in ("secret.key", "pepper.key", "provider_keys.json"):
        path = tmp_path / "target" / name
        assert path.read_bytes() == (tmp_path / "source" / name).read_bytes()
        assert path.stat().st_mode & 0o777 == 0o600
    with services.factory() as s:
        assert s.get(m.Setting, "stale_price_days").value == "9"
        assert s.scalars(select(m.UserSession)).all() == []
        assert s.scalar(select(m.AuditLog).where(m.AuditLog.action == "backup.restore"))
    if mode is SA:  # the old cookie is worth nothing; the users of the copy sign in
        old_cookie = TestClient(app, base_url="https://localhost", client=("127.0.0.1", 5000))
        old_cookie.cookies.update(before.cookies)
        assert old_cookie.get("/backup", headers=JSON).status_code == 401
        client = TestClient(
            app, base_url="https://localhost", headers={"Origin": "https://localhost"},
            client=("127.0.0.1", 5000),
        )  # fmt: skip
        r = client.post(
            "/login", json={"username": "alice", "password": PASSWORD},
            headers={"X-CSRF-Token": services.csrf.issue("anonymous")},
        )  # fmt: skip
        assert r.status_code == 200, r.text
    else:
        client = TestClient(app, client=PROXY)
        assert client.get("/export", headers={**ha_headers("admin"), **JSON}).status_code == 200


def test_the_provider_keys_can_be_left_out(tmp_path: Path) -> None:
    source = sup.installation(tmp_path / "source", SA, data=True)
    (tmp_path / "source" / "provider_keys.json").write_text('{"keys":{}}')
    target = sup.installation(tmp_path / "target", SA)
    (tmp_path / "target" / "provider_keys.json").write_text('{"keys":{}}')
    sup.restore(target, sup.make_copy(source, provider_keys=False))
    source.services.engine.dispose()
    sup.reopen(tmp_path / "target", SA).state.services.engine.dispose()
    assert not (tmp_path / "target" / "provider_keys.json").exists()


def test_what_a_copy_does_not_carry(tmp_path: Path, made: list[Harness]) -> None:
    """Sessions, notices and delays of signing in, previews and notes about this machine."""
    source = sup.installation(tmp_path / "source", SA, data=True)
    made.append(source)
    left_out = {
        "credential_notices.2": "[]", "admin_promotion_notices": "[]", "allowed_hosts": '["a.b"]',
        "setup_token_sha256": '"x"', "wipe_copies_pending": "{}",
    }  # fmt: skip
    with source.services.factory.begin() as s:
        for key, value in left_out.items():
            s.merge(m.Setting(key=key, value=value))
        user = s.get(m.AppUser, 2)
        user.failed_logins, user.slow_failures = 30, 30
        user.next_attempt_at = "2999-01-01T00:00:00.000Z"
        batch = m.ImportBatch(
            source=m.BatchSource.PROFILE, kind=m.BatchKind.TRANSACTIONS, file_sha256="0" * 64,
            file_name="invented.csv", file_size=1, status=m.BatchStatus.PREVIEW, counts="{}",
            created_by="user:1", state='{"left": "over"}',
        )  # fmt: skip
        s.add(batch)
        s.flush()
        s.add(
            m.ImportRow(
                batch_id=batch.id, sheet_index=0, row_number=1, status=m.RowStatus.OK, payload="{}"
            )
        )
    target = sup.installation(tmp_path / "target", SA)
    with target.services.factory.begin() as s:
        s.merge(m.Setting(key="allowed_hosts", value='["nas.example"]'))
    sup.restore(target, sup.make_copy(source))
    with closing(sqlite3.connect(tmp_path / "target" / "restore" / "new" / "caudal.db")) as conn:
        keys = {k for (k,) in conn.execute("SELECT key FROM setting")}
        assert not {k for k in keys if k.startswith(("key_check", "credential_", "setup_"))}
        assert not keys & {"admin_promotion_notices", "wipe_copies_pending"}
        # the names this machine is reached by are its own
        assert conn.execute("SELECT value FROM setting WHERE key = 'allowed_hosts'").fetchall() == [
            ('["nas.example"]',)
        ]
        assert conn.execute("SELECT count(*) FROM user_session").fetchone() == (0,)
        assert conn.execute("SELECT count(*) FROM import_row").fetchone() == (0,)
        assert conn.execute("SELECT status, state FROM import_batch").fetchall() == [
            ("expired", "{}")
        ]
        assert conn.execute(
            "SELECT failed_logins, slow_failures, next_attempt_at FROM app_user WHERE id = 2"
        ).fetchone() == (0, 0, None)


# ------------------------------------------------------------------------- who administers


def test_the_name_of_the_option_goes_to_who_has_it_here(tmp_path: Path) -> None:
    """The copy comes from another Home Assistant, where «alice» was another id: she has to go on
    administering here, or nobody could."""
    source = sup.installation(tmp_path / "source", HA, data=True)
    with source.services.factory.begin() as s:
        alice = s.scalars(select(m.HaUser).where(m.HaUser.bound_admin_name == "alice")).one()
        alice.ha_user_id = "d" * 32
        bob = s.scalars(select(m.HaUser).where(m.HaUser.ha_user_id == "b" * 32)).one()
        bob.assigned_role = m.Role.ADMIN
        bob.ha_user_id = "e" * 32
    with source.services.factory() as s:  # as the source itself would copy it
        assert s.scalar(select(m.HaUser.id).where(m.HaUser.ha_user_id == "d" * 32))
    # the session that asks is the one of the old id
    source.csrf_identity["admin"] = "d" * 32
    from tests.api import conftest

    ids, conftest.HA_IDS["admin"] = conftest.HA_IDS["admin"], "d" * 32
    try:
        data = sup.make_copy(source)
    finally:
        conftest.HA_IDS["admin"] = ids
    source.services.engine.dispose()
    target = sup.installation(tmp_path / "target", HA)
    assert sup.check(target, sup.send(target, data)) is None
    assert sup.preview(target)["administrators"] == [
        {"name": "Bob", "origin": "copy"}, {"name": "Alice", "origin": "you_option"},
    ]  # fmt: skip
    sup.confirm(target)
    target.services.engine.dispose()
    app = sup.reopen(tmp_path / "target", HA)
    client = TestClient(app, client=PROXY)
    assert client.get("/audit", headers={**ha_headers("admin"), **JSON}).status_code == 200
    with app.state.services.factory() as s:
        bound = dict(
            s.execute(select(m.HaUser.ha_user_id, m.HaUser.bound_admin_name)).tuples().all()
        )
    assert bound["a" * 32] == "alice"
    assert bound["d" * 32] is None
    app.state.services.engine.dispose()


def test_from_home_assistant_to_standalone_the_users_of_here_stay(tmp_path: Path) -> None:
    source = sup.installation(tmp_path / "source", HA, data=True)
    data = sup.make_copy(source)
    source.services.engine.dispose()
    target = sup.installation(tmp_path / "target", SA)
    pepper = (tmp_path / "target" / "pepper.key").read_bytes()
    assert sup.check(target, sup.send(target, data)) is None
    seen = sup.preview(target)
    assert seen["keeps_users"] is True
    assert seen["administrators"] == [{"name": "alice", "origin": "you"}]
    assert seen["asks_sensors"] is False
    sup.confirm(target)
    target.services.engine.dispose()
    app = sup.reopen(tmp_path / "target", SA)
    assert (tmp_path / "target" / "pepper.key").read_bytes() == pepper
    secret = (tmp_path / "target" / "secret.key").read_bytes()
    assert secret == (tmp_path / "source" / "secret.key").read_bytes()
    with app.state.services.factory() as s:
        assert [u.username for u in s.scalars(select(m.AppUser))] == ["alice", "bob", "carol"]
        assert len(s.scalars(select(m.Movement)).all()) == 3
    app.state.services.engine.dispose()


def test_from_standalone_to_home_assistant(tmp_path: Path) -> None:
    source = sup.installation(tmp_path / "source", SA, data=True)
    data = sup.make_copy(source)
    source.services.engine.dispose()
    target = sup.installation(tmp_path / "target", HA)
    assert sup.check(target, sup.send(target, data)) is None
    seen = sup.preview(target)
    assert seen["administrators"] == [{"name": "Alice", "origin": "you_option"}]
    assert (seen["users"], seen["unused_users"], seen["replaces_categories"]) == (0, 3, False)
    html = {"Accept": "text/html"}
    page = target.call("admin", "GET", "/backup/restore", headers=html).text
    assert "3 usuarios con contraseña" in page
    assert "se sustituyen por los de la copia" not in page
    with target.services.factory.begin() as s:
        s.add(m.Category(kind=m.CategoryKindEnum.EXPENSE, name="Invented category"))
    assert "categorías que has creado" not in page
    assert sup.check(target, sup.send(target, data)) is None
    assert sup.preview(target)["replaces_categories"] is True
    page = target.call("admin", "GET", "/backup/restore", headers=html).text
    assert "categorías que has creado" in page
    sup.confirm(target)
    target.services.engine.dispose()
    app = sup.reopen(tmp_path / "target", HA)
    client = TestClient(app, client=PROXY)
    assert client.get("/audit", headers={**ha_headers("admin"), **JSON}).status_code == 200
    app.state.services.engine.dispose()


@pytest.mark.parametrize("both", [False, True], ids=["replaced", "both"])
def test_the_sensors_keep_their_names_only_if_this_one_replaces_the_other(
    both: bool, tmp_path: Path
) -> None:
    source = sup.installation(tmp_path / "source", HA, data=True)
    (tmp_path / "source" / "install_id").write_text("0123456789abcdef")
    data = sup.make_copy(source)
    source.services.engine.dispose()
    target = sup.installation(tmp_path / "target", HA)
    (tmp_path / "target" / "install_id").write_text("f" * 16)
    assert sup.check(target, sup.send(target, data)) is None
    assert sup.preview(target)["asks_sensors"] is True
    sup.confirm(target, both=both)
    target.services.engine.dispose()
    sup.reopen(tmp_path / "target", HA).state.services.engine.dispose()
    found = (tmp_path / "target" / "install_id").read_text()
    assert found == ("f" * 16 if both else "0123456789abcdef")
