"""The routes of the copy and the restoration: valid, invalid and denied requests, in both modes
(5.b, 5.d, 5.e)."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session

from app.api.edge import _BACKUP_LIMITS
from app.auth.modes import Mode
from app.backup import format as fmt
from app.backup import place, service
from app.db import models as m
from app.logging import _FIELDS_ATTR
from tests.api.conftest import PASSWORD, Harness
from tests.backup import support as sup
from tests.db import factories

BOTH = pytest.mark.parametrize("mode", [Mode.INGRESS, Mode.STANDALONE], ids=lambda m: str(m.value))
CREATE = {"password": sup.COPY_PASSWORD, "password_again": sup.COPY_PASSWORD, **sup.CONFIRM}
RESTORE = {"word": "restaurar", **sup.CONFIRM}
POSTS: dict[str, dict[str, Any]] = {
    "/backup/create": CREATE,
    "/backup/restore/start": {"size": 100},
    "/backup/restore/chunk": {},
    "/backup/restore/check": {"upload": "0" * 32, "password": "x"},
    "/backup/restore/upload": {},
    "/backup/restore/cancel": {},
    "/backup/restore/confirm": RESTORE,
}
GETS = ("/backup/status.json", "/backup/download")


@pytest.fixture(scope="module")
def copies(tmp_path_factory: pytest.TempPathFactory) -> dict[Mode, bytes]:
    found = {}
    for mode in (Mode.INGRESS, Mode.STANDALONE):
        h = sup.installation(tmp_path_factory.mktemp("source") / "data", mode, data=True)
        found[mode] = sup.make_copy(h)
        h.services.engine.dispose()
    return found


@pytest.fixture
def h(mode: Mode, tmp_path: Path) -> Iterator[Harness]:
    made = sup.installation(tmp_path / "data", mode)
    yield made
    made.services.backups.wait()
    made.services.engine.dispose()


def tmp_files(h: Harness) -> list[Path]:
    return list((h.services.paths.root / "tmp").iterdir())


# ------------------------------------------------------------------------------ who (5.d)


@BOTH
@pytest.mark.parametrize("who", ["viewer", "guest", "anon"])
def test_only_an_administrator(h: Harness, who: str, mode: Mode) -> None:
    for path in GETS:
        assert h.call(who, "GET", path).status_code in {401, 403}, path
    for path, body in POSTS.items():
        r = sup.post(h, path, body, who)
        assert r.status_code in {401, 403}, path
    assert tmp_files(h) == []
    assert h.services.backups._job is None


@BOTH
def test_nothing_without_the_token_of_the_form(h: Harness, mode: Mode) -> None:
    for path, body in POSTS.items():
        r = h.call("admin", "POST", path, json_body=body, csrf=False)
        assert r.status_code == 403, path


def test_home_assistant_only_through_ingress(tmp_path: Path) -> None:
    h = sup.installation(tmp_path / "data", Mode.INGRESS)
    for path in GETS:
        assert h.call("direct", "GET", path).status_code == 403
    for path, body in POSTS.items():
        assert sup.post(h, path, body, "direct").status_code == 403
    h.services.engine.dispose()


def test_the_password_again_after_five_minutes(tmp_path: Path) -> None:
    """Making a copy and restoring one; receiving the file and opening it change nothing."""
    h = sup.installation(tmp_path / "data", Mode.STANDALONE)
    with h.services.factory.begin() as s:
        for row in s.query(m.UserSession):
            row.reauth_at = "2020-01-01T00:00:00.000Z"
    for path in ("/backup/create", "/backup/restore/confirm"):
        r = sup.post(h, path, POSTS[path])
        assert (r.status_code, r.json()["error"]) == (403, "E_REAUTH_REQUIRED")
    assert sup.post(h, "/backup/restore/start", {"size": 100}).status_code == 201
    assert h.call("admin", "POST", "/reauth", json_body={"password": PASSWORD}).status_code == 200
    assert sup.post(h, "/backup/create", CREATE).status_code == 202
    h.services.backups.wait()
    h.services.engine.dispose()


def test_the_written_confirmation_in_home_assistant(tmp_path: Path) -> None:
    h = sup.installation(tmp_path / "data", Mode.INGRESS)
    for path in ("/backup/create", "/backup/restore/confirm"):
        body = {k: v for k, v in POSTS[path].items() if k != "confirmation"}
        r = sup.post(h, path, body)
        assert (r.status_code, r.json()["error"]) == (403, "E_CONFIRMATION_REQUIRED")
    h.services.engine.dispose()


# ------------------------------------------------------------------------------ the copy


@BOTH
def test_a_copy_asks_for_a_good_password(h: Harness, mode: Mode) -> None:
    def refused(password: str, again: str) -> str:
        r = sup.post(h, "/backup/create", {**CREATE, "password": password, "password_again": again})
        assert r.status_code == 400
        return str(r.json()["error"])

    assert refused(sup.COPY_PASSWORD, "another") == "E_BACKUP_PASSWORD_MATCH"
    assert refused("short", "short") == "E_PASSWORD_SHORT"
    assert refused("x" * 200, "x" * 200) == "E_PASSWORD_LONG"
    assert refused("passwordpassword", "passwordpassword") == "E_PASSWORD_COMMON"
    r = sup.post(h, "/backup/create", {**CREATE, "path": "/etc"})
    assert r.status_code == 400
    assert h.call("admin", "GET", "/backup/download").status_code == 404
    assert tmp_files(h) == []


@BOTH
def test_the_total_deletion_of_the_data_takes_the_copy_with_it(h: Harness, mode: Mode) -> None:
    sup.make_copy(h)
    assert tmp_files(h) != []
    assert sup.post(h, "/settings/wipe", dict(sup.CONFIRM)).status_code == 200
    assert tmp_files(h) == []
    assert h.call("admin", "GET", "/backup/download").status_code == 404


@BOTH
def test_one_copy_that_lasts_an_hour(h: Harness, mode: Mode) -> None:
    first = sup.make_copy(h)
    r = h.call("admin", "GET", "/backup/download")
    assert r.headers["content-type"] == "application/octet-stream"
    assert r.headers["content-disposition"].startswith('attachment; filename="caudal-20')
    assert r.headers["cache-control"] == "no-store"
    assert sup.make_copy(h) != first  # another key each time
    assert len(tmp_files(h)) == 1
    backups = h.services.backups
    later = backups._clock() + service.KEEP_SECONDS
    backups._clock = lambda: later
    assert h.call("admin", "GET", "/backup/download").status_code == 404
    assert tmp_files(h) == []


@BOTH
def test_discard_deletes_the_copy_and_what_was_received(
    h: Harness, mode: Mode, copies: dict[Mode, bytes]
) -> None:
    """What the total deletion of the data calls."""
    sup.make_copy(h)
    token = sup.send(h, copies[mode])
    assert sup.check(h, token) is None
    assert len(tmp_files(h)) > 2
    h.services.backups.discard()
    assert tmp_files(h) == []
    assert h.call("admin", "GET", "/backup/download").status_code == 404


@BOTH
def test_no_room_or_a_failure_leave_nothing(
    h: Harness, mode: Mode, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.backup import create

    def full(*_a: Any) -> None:
        raise create.SpaceError

    with monkeypatch.context() as patch:
        patch.setattr(create, "need_space", full)
        assert sup.post(h, "/backup/create", CREATE).status_code == 202
        error = sup.status(h)["error"]
        assert error is not None
        assert error["error"] == "E_BACKUP_SPACE"

    def broken(*_a: Any) -> Any:
        yield b"half"
        raise RuntimeError(sup.COPY_PASSWORD)

    monkeypatch.setattr(fmt, "seal", broken)
    assert sup.post(h, "/backup/create", CREATE).status_code == 202
    error = sup.status(h)["error"]
    assert error is not None
    assert error["error"] == "E_INTERNAL"
    assert tmp_files(h) == []


# ------------------------------------------------------------------------------ receiving


@BOTH
def test_pieces_in_order(h: Harness, mode: Mode, copies: dict[Mode, bytes]) -> None:
    data = copies[mode]
    size = sup.CHUNK + 5
    token = sup.post(h, "/backup/restore/start", {"size": size}).json()["upload"]
    first = data[: sup.CHUNK].ljust(sup.CHUNK, b"x")

    def piece(number: int, body: bytes, token: str = token) -> tuple[int, Any]:
        r = sup.send_piece(h, token, number, body)
        return r.status_code, r.json().get("error", r.json().get("received"))

    assert piece(1, first) == (400, "E_BACKUP_CHUNK")  # out of order
    assert piece(0, first[:-1]) == (400, "E_BACKUP_CHUNK")  # short
    assert piece(0, first, "0" * 32) == (409, "E_BACKUP_EXPIRED")
    assert piece(0, first) == (200, sup.CHUNK)
    assert piece(0, first) == (200, sup.CHUNK)  # its answer was lost: the same again
    refused = sup.check(h, token)  # not complete yet
    assert refused is not None
    assert refused["error"] == "E_BACKUP_CHUNK"
    assert piece(1, b"123456") == (400, "E_BACKUP_CHUNK")  # more than announced
    assert piece(1, b"12345") == (200, size)
    assert piece(2, b"1") == (400, "E_BACKUP_CHUNK")
    assert len(tmp_files(h)) == 1
    assert sup.post(h, "/backup/restore/cancel", {}).status_code == 200
    assert tmp_files(h) == []


@BOTH
def test_sizes(h: Harness, mode: Mode) -> None:
    r = sup.post(h, "/backup/restore/start", {"size": fmt.MAX_COPY_BYTES + 1})
    assert (r.status_code, r.json()["error"]) == (413, "E_BACKUP_LARGE")
    for size in (0, -1, 1.5, "x"):
        assert sup.post(h, "/backup/restore/start", {"size": size}).status_code == 400
    r = sup.post(h, "/backup/restore/start", {"size": fmt.MAX_COPY_BYTES})
    assert (r.status_code, r.json().get("error")) in {(507, "E_BACKUP_SPACE"), (201, None)}


@BOTH
@pytest.mark.parametrize("path", _BACKUP_LIMITS)
def test_a_request_that_is_too_large(h: Harness, mode: Mode, path: str) -> None:
    r = h.call(
        "admin", "POST", path, data={"password": "x"},
        files={"file": ("a", bytes(_BACKUP_LIMITS[path] + 1), "application/octet-stream")},
    )  # fmt: skip
    assert r.status_code == 413
    assert tmp_files(h) == []


@BOTH
def test_something_else_is_refused_at_the_first_piece(h: Harness, mode: Mode) -> None:
    data = b"PK\x03\x04" + bytes(sup.CHUNK * 2)
    token = sup.post(h, "/backup/restore/start", {"size": len(data)}).json()["upload"]
    r = sup.send_piece(h, token, 0, data[: sup.CHUNK])
    assert (r.status_code, r.json()["error"]) == (400, "E_BACKUP_OPEN")
    assert tmp_files(h) == []


@BOTH
def test_what_was_received_lasts_an_hour(h: Harness, mode: Mode, copies: dict[Mode, bytes]) -> None:
    token = sup.send(h, copies[mode])
    backups = h.services.backups
    later = backups._clock() + service.KEEP_SECONDS
    backups._clock = lambda: later
    refused = sup.check(h, token)
    assert refused is not None
    assert refused["error"] == "E_BACKUP_EXPIRED"
    assert tmp_files(h) == []


@BOTH
def test_the_whole_file_in_one_form(h: Harness, mode: Mode, copies: dict[Mode, bytes]) -> None:
    """Without JavaScript."""
    r = h.call(
        "admin", "POST", "/backup/restore/upload", data={"password": sup.COPY_PASSWORD},
        files={"file": ("a", copies[mode], "application/octet-stream")},
        headers={"Accept": "application/json"},
    )  # fmt: skip
    assert r.status_code == 202, r.text
    assert sup.status(h)["error"] is None
    assert sup.preview(h)["movements"] == 3


# ------------------------------------------------------------------------------ restoring

DAY = date(2025, 1, 1)
KINDS: dict[str, Callable[[Session], Any]] = {
    "instrument": lambda s: factories.instrument(s),
    "asset": lambda s: s.add(
        m.Asset(name="Invented", asset_class=m.AssetClass.OTHER, subtype=m.AssetSubtype.LAND,
                currency="EUR", acquired_on=DAY, model=m.ValuationModelKind.NONE)
    ),
    "loan": lambda s: s.add(
        m.Loan(name="Invented", purpose=m.LoanPurpose.OTHER, currency="EUR", principal=Decimal(9),
               signed_on=DAY, first_payment_on=DAY, n_payments=1, initial_rate_pct=Decimal(0),
               frequency=m.LoanFrequency.MONTHLY, system=m.LoanSystem.FRENCH,
               rate_type=m.LoanRateType.FIXED, include_in_forecast=False)
    ),
}  # fmt: skip


@BOTH
def test_not_where_there_is_data(h: Harness, mode: Mode, copies: dict[Mode, bytes]) -> None:
    token = sup.send(h, copies[mode])
    assert sup.check(h, token) is None
    sup.fill(h, "Another Invented Bank")  # after having opened it
    for path in ("/backup/restore/confirm", "/backup/restore/start"):
        r = sup.post(h, path, POSTS[path])
        assert (r.status_code, r.json()["error"]) == (409, "E_BACKUP_NOT_EMPTY")
    assert not (h.services.paths.root / "restore").exists()


@BOTH
@pytest.mark.parametrize("kind", ["instrument", "asset", "loan"])
def test_anything_counts_as_data(h: Harness, mode: Mode, kind: str) -> None:
    with h.services.factory.begin() as s:
        KINDS[kind](s)
    r = sup.post(h, "/backup/restore/start", {"size": 100})
    assert (r.status_code, r.json()["error"]) == (409, "E_BACKUP_NOT_EMPTY")
    assert place._has_data(h.services.paths.db)  # the same rule, at the start


@BOTH
def test_data_added_before_the_restart_wins(
    h: Harness, mode: Mode, copies: dict[Mode, bytes]
) -> None:
    root = h.services.paths.root
    assert not place._has_data(h.services.paths.db)
    sup.restore(h, copies[mode])
    sup.fill(h, "Another Invented Bank")
    h.services.engine.dispose()
    app = sup.reopen(root, mode)
    assert app.state.services.paths.restored is place.Outcome.DISCARDED
    with app.state.services.factory() as s:
        assert [b.name for b in s.query(m.Institution)] == ["Another Invented Bank"]
    app.state.services.engine.dispose()
    assert not list(root.glob("restore*"))


@BOTH
def test_the_word(h: Harness, mode: Mode, copies: dict[Mode, bytes]) -> None:
    assert sup.check(h, sup.send(h, copies[mode])) is None
    r = sup.post(h, "/backup/restore/confirm", {**RESTORE, "word": "yes"})
    assert (r.status_code, r.json()["error"]) == (403, "E_CONFIRMATION_REQUIRED")
    assert sup.status(h)["working"] is None
    restarts: list[int] = []
    h.services.backups.restart = lambda: restarts.append(1)
    assert sup.post(h, "/backup/restore/confirm", {**RESTORE, "word": "Restore"}).status_code == 202
    assert sup.status(h)["working"] == "restore"  # until the process starts again
    assert restarts == [1]
    r = sup.post(h, "/backup/create", CREATE)
    assert (r.status_code, r.json()["error"]) == (409, "E_BACKUP_BUSY")


@BOTH
def test_nothing_to_confirm(h: Harness, mode: Mode) -> None:
    r = sup.post(h, "/backup/restore/confirm", RESTORE)
    assert (r.status_code, r.json()["error"]) == (409, "E_BACKUP_EXPIRED")


def test_another_administrator_does_not_see_it(tmp_path: Path, copies: dict[Mode, bytes]) -> None:
    h = sup.installation(tmp_path / "data", Mode.STANDALONE)
    with h.services.factory.begin() as s:
        s.query(m.AppUser).filter_by(username="bob").one().role = m.Role.ADMIN
    token = sup.send(h, copies[Mode.STANDALONE])
    assert sup.check(h, token) is None
    page = h.call("viewer", "GET", "/backup/status.json").json()
    assert (page["working"], page["error"]) == (None, None)
    r = sup.post(h, "/backup/restore/confirm", RESTORE, "viewer")
    assert (r.status_code, r.json()["error"]) == (409, "E_BACKUP_EXPIRED")
    sup.post(h, "/backup/restore/cancel", {}, "viewer")
    assert sup.preview(h)["movements"] == 3
    h.services.engine.dispose()


@BOTH
def test_wrong_passwords_wait_longer_each_time(
    h: Harness, mode: Mode, copies: dict[Mode, bytes]
) -> None:
    backups = h.services.backups
    now = [1000.0]
    backups._clock = lambda: now[0]
    token = sup.send(h, copies[mode])
    waits = []
    for _ in range(9):
        refused = sup.check(h, token, "not the password")
        assert refused is not None
        assert refused["error"] == "E_BACKUP_OPEN"
        r = sup.post(h, "/backup/restore/check", {"upload": token, "password": sup.COPY_PASSWORD})
        if r.status_code == 429:
            waits.append(int(r.headers["Retry-After"]))
            now[0] += waits[-1]
        else:  # the first ones are free
            pytest.fail("a failure always makes the next one wait")
    assert waits == sorted(waits)
    assert waits[-1] > waits[0]
    assert sup.check(h, token) is None


# ------------------------------------------------------------------------------ who restores


def _noted(h: Harness, root: Path, mode: Mode) -> tuple[m.AuditLog, Any]:
    """The entry of the restoration in the installation restored, and its user with that number."""
    h.services.engine.dispose()
    app = sup.reopen(root, mode)
    with app.state.services.factory() as s:
        row = s.query(m.AuditLog).filter_by(action="backup.restore").one()
        user = s.get(m.HaUser if mode is Mode.INGRESS else m.AppUser, int(row.actor_id))
        s.expunge_all()
    app.state.services.engine.dispose()
    return row, user


@BOTH
def test_the_audit_and_the_log_say_who_restored(
    h: Harness, mode: Mode, copies: dict[Mode, bytes], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    with h.services.factory() as s:
        if mode is Mode.INGRESS:
            me = s.query(m.HaUser).filter_by(bound_admin_name="alice").one()
            mine, kind = me.ha_user_id, "ha"
        else:
            me = s.query(m.AppUser).filter_by(username="alice").one()
            mine, kind = me.username, "user"
        number = me.id
    assert sup.check(h, sup.send(h, copies[mode])) is None
    sup.confirm(h)
    ready = next(r for r in caplog.records if r.getMessage() == "RESTORE_READY")
    fields = getattr(ready, _FIELDS_ATTR)
    assert (fields["actor_kind"], fields["actor_id"]) == (kind, number)
    row, user = _noted(h, h.services.paths.root, mode)
    assert row.actor_kind == kind
    if mode is Mode.INGRESS:  # who restores is in the copy too, and the number is the one there
        assert user.ha_user_id == mine
        assert row.detail is None
    else:  # the users are others: the number is the one of the installation replaced
        assert int(row.actor_id) == number
        assert "previous_installation" in str(row.detail)


def test_who_restored_when_the_users_of_here_stay(
    tmp_path: Path, copies: dict[Mode, bytes]
) -> None:
    h = sup.installation(tmp_path / "data", Mode.STANDALONE)
    assert sup.check(h, sup.send(h, copies[Mode.INGRESS])) is None
    sup.confirm(h)
    row, user = _noted(h, tmp_path / "data", Mode.STANDALONE)
    assert (row.actor_kind, user.username, row.detail) == ("user", "alice", None)


def test_every_administrator_is_shown(tmp_path: Path) -> None:
    source = sup.installation(tmp_path / "source", Mode.STANDALONE, data=True)
    names = [f"extra{n}<b>" for n in range(9)]
    with source.services.factory.begin() as s:
        alice = s.query(m.AppUser).filter_by(username="alice").one()
        for name in names:
            s.add(
                m.AppUser(
                    username=name, password_hash=alice.password_hash, role=m.Role.ADMIN,
                    locale="en", must_change_password=False,
                    password_changed_at=alice.password_changed_at,
                )
            )  # fmt: skip
    data = sup.make_copy(source)
    source.services.engine.dispose()
    h = sup.installation(tmp_path / "target", Mode.STANDALONE)
    assert sup.check(h, sup.send(h, data)) is None
    page = h.call("admin", "GET", "/backup/restore", headers={"Accept": "text/html"}).text
    assert [n for n in names if n.replace("<", "&lt;").replace(">", "&gt;") not in page] == []
    assert "<b>" not in page
    more = page.split('<details id="restore-administrators">')[1].split("</details>")[0]
    assert more.count("<li>") == 5  # ten in all, and five are always in sight
    h.services.engine.dispose()


# ------------------------------------------------------------------------------ secrets (5.e)


@BOTH
def test_no_password_or_key_is_written_anywhere(
    h: Harness, mode: Mode, copies: dict[Mode, bytes], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    wrong = "never this password 31"
    root = h.services.paths.root
    keys = [p.read_bytes() for p in root.glob("*.key")]
    source = fmt.Header.parse(copies[mode][: fmt.HEADER_BYTES])
    derived = fmt.derive_key(sup.COPY_PASSWORD, source)
    answers = [sup.make_copy(h).hex()]
    copied = (tmp_files(h)[0]).read_bytes()
    token = sup.send(h, copies[mode])
    for password in (wrong, sup.COPY_PASSWORD):
        h.services.backups._next_attempt = 0.0
        body = {"upload": token, "password": password}
        answers.append(sup.post(h, "/backup/restore/check", body).text)
        answers.append(str(sup.status(h)))
    answers.append(sup.post(h, "/backup/restore/check", {"upload": 1, "password": wrong}).text)
    answers.append(sup.post(h, "/backup/create", {**CREATE, "password": wrong, "x": wrong}).text)
    answers.append(str(sup.preview(h)))
    sup.confirm(h)
    with h.services.factory() as s:
        answers += [f"{r.action} {r.detail}" for r in s.query(m.AuditLog)]
    answers += [str(vars(r)) for r in caplog.records]
    text = "\n".join(answers)
    secrets = [wrong.encode(), sup.COPY_PASSWORD.encode(), derived, *keys]
    for secret in secrets:
        assert secret.decode("latin-1") not in text
        assert secret.hex() not in text
        assert secret not in copied
    for path in root.rglob("*"):
        if path.is_file():
            data = path.read_bytes()
            for secret in secrets[:3]:
                assert secret not in data, path
    assert tmp_files(h) == [h.services.paths.root / "tmp" / tmp_files(h)[0].name]  # the copy made
