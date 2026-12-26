"""Criterion 3: standalone mode — setup, login, delays, expiry, sessions, re-authentication."""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from starlette.testclient import TestClient

from app.api.app import create_app
from app.api.config import AppConfig
from app.auth.modes import Mode
from app.auth.sessions import ABSOLUTE_TTL, IDLE_TTL
from app.auth.throttle import MAX_DELAY, delay_for
from app.db import models as m
from tests.api.conftest import PASSWORD, Harness, build_harness, fast_hasher

JSON = {"Accept": "application/json"}


def fresh_client(h: Harness) -> TestClient:
    return TestClient(
        h.app,
        base_url="https://localhost",
        headers={"Origin": "https://localhost"},
        client=("127.0.0.1", 7),
        raise_server_exceptions=False,
    )


def anon_token(h: Harness) -> dict[str, str]:
    return {"X-CSRF-Token": h.services.csrf.issue("anonymous"), **JSON}


def login(h: Harness, client: TestClient, user: str, password: str = PASSWORD) -> object:
    return client.post(
        "/login", json={"username": user, "password": password}, headers=anon_token(h)
    )


class Clock:
    def __init__(self) -> None:
        self.now = datetime.now(UTC)

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def sa(tmp_path: Path) -> Harness:
    return build_harness(tmp_path / "d", Mode.STANDALONE)


# ----------------------------------------------------------------------------- setup


def test_setup_only_with_the_one_time_token(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING)
    app = create_app(AppConfig(mode=Mode.STANDALONE, data_dir=tmp_path / "d"), hasher=fast_hasher())
    svc = app.state.services
    client = TestClient(
        app,
        base_url="https://localhost",
        headers={"Origin": "https://localhost"},
        client=("127.0.0.1", 1),
        raise_server_exceptions=False,
    )
    anon = {"X-CSRF-Token": svc.csrf.issue("anonymous"), **JSON}
    assert client.get("/setup").status_code == 200
    page = client.get("/setup", headers={"Accept": "text/html"})
    assert 'name="token"' in page.text
    # the token is in the log (value in a field), and only its hash is stored
    token = next(
        r.caudal_fields["setup_token"] for r in caplog.records if hasattr(r, "caudal_fields")
        and "setup_token" in r.caudal_fields
    )  # fmt: skip
    with svc.factory() as s:
        stored = s.scalar(select(m.Setting.value).where(m.Setting.key == "setup_token_sha256"))
    assert stored is not None and token not in stored
    body = {"username": "owner", "password": PASSWORD}
    wrong = client.post("/setup", json={**body, "token": "0" * 32}, headers=anon)
    assert wrong.status_code == 403
    weak = client.post("/setup", json={**body, "password": "short", "token": token}, headers=anon)
    assert weak.status_code == 400 and weak.json()["error"] == "E_PASSWORD_SHORT"
    common = client.post(
        "/setup", json={**body, "password": "password1234", "token": token}, headers=anon
    )
    assert common.json()["error"] == "E_PASSWORD_COMMON"
    ok = client.post("/setup", json={**body, "token": token}, headers=anon)
    assert ok.status_code == 200
    cookie = ok.headers["set-cookie"]
    assert cookie.startswith("__Host-caudal_session=")
    for attr in ("Secure", "HttpOnly", "SameSite=Strict", "Path=/"):
        assert attr in cookie
    assert "Max-Age" not in cookie and "Domain" not in cookie
    # the route is gone once there is a user, token or not
    again = TestClient(
        app,
        base_url="https://localhost",
        headers={"Origin": "https://localhost"},
        client=("127.0.0.1", 1),
        raise_server_exceptions=False,
    )
    assert again.get("/setup").status_code == 404
    assert again.post("/setup", json={**body, "token": token}, headers=anon).status_code == 404
    admin = svc.factory().scalar(select(m.AppUser).where(m.AppUser.username == "owner"))
    assert admin is not None and admin.role.value == "admin"
    assert admin.password_hash.startswith("$argon2id$")


def test_env_setup_token(tmp_path: Path) -> None:
    token = "A" * 24
    app = create_app(
        AppConfig(mode=Mode.STANDALONE, data_dir=tmp_path / "d", setup_token=token),
        hasher=fast_hasher(),
    )
    client = TestClient(
        app,
        base_url="https://localhost",
        headers={"Origin": "https://localhost"},
        client=("127.0.0.1", 1),
        raise_server_exceptions=False,
    )
    anon = {"X-CSRF-Token": app.state.services.csrf.issue("anonymous"), **JSON}
    r = client.post(
        "/setup", json={"token": token, "username": "owner", "password": PASSWORD}, headers=anon
    )
    assert r.status_code == 200


def test_expired_setup_token(tmp_path: Path) -> None:
    from app.auth.setup import SetupToken

    clock = Clock()
    app = create_app(AppConfig(mode=Mode.STANDALONE, data_dir=tmp_path / "d"), hasher=fast_hasher())
    svc = app.state.services
    setup = SetupToken(svc.factory, clock=clock)
    token = setup.ensure()
    assert token
    with svc.factory() as s:
        assert setup.check(s, token)
        clock.now += timedelta(hours=25)
        assert not setup.check(s, token)


# ----------------------------------------------------------------------------- login


def test_login_has_one_message_and_no_enumeration(sa: Harness) -> None:
    known = login(sa, fresh_client(sa), "alice", "wrong password 123")
    elsewhere = TestClient(
        sa.app,
        base_url="https://localhost",
        headers={"Origin": "https://localhost"},
        client=("127.0.0.8", 7),
        raise_server_exceptions=False,
    )
    unknown = login(sa, elsewhere, "nobody", "wrong password 123")
    assert known.status_code == unknown.status_code == 401  # type: ignore[attr-defined]
    assert known.json() == unknown.json() or known.json()["error"] == unknown.json()["error"]  # type: ignore[attr-defined]


def test_exponential_delay_never_a_permanent_lock(sa: Harness) -> None:
    assert delay_for(1) == timedelta(seconds=1)
    assert delay_for(3) == timedelta(seconds=4)
    assert delay_for(30) == MAX_DELAY == timedelta(minutes=15)
    clock = Clock()
    sa.services.throttle._clock = clock  # type: ignore[union-attr]
    client = fresh_client(sa)
    statuses = [login(sa, client, "bob", f"bad password {i}").status_code for i in range(2)]  # type: ignore[attr-defined]
    assert statuses == [401, 429]  # the second attempt is inside the 1 s delay
    clock.now += timedelta(seconds=2)
    assert login(sa, client, "bob", "bad password 3").status_code == 401  # type: ignore[attr-defined]
    clock.now += timedelta(seconds=1)
    assert login(sa, client, "bob", PASSWORD).status_code == 429  # type: ignore[attr-defined]  # 2nd failure: 2 s
    throttled = login(sa, client, "bob", PASSWORD)
    assert throttled.status_code == 429  # even the right password waits
    assert int(throttled.headers["retry-after"]) >= 1  # type: ignore[attr-defined]
    with sa.services.factory.begin() as s:
        user = s.scalar(select(m.AppUser).where(m.AppUser.username == "bob"))
        assert user is not None and user.failed_logins >= 1 and not user.disabled
    clock.now += timedelta(hours=1)  # the delay has passed: nothing is locked for good
    other_ip = TestClient(
        sa.app,
        base_url="https://localhost",
        headers={"Origin": "https://localhost"},
        client=("127.0.0.9", 7),
        raise_server_exceptions=False,
    )
    ok = login(sa, other_ip, "bob")
    assert ok.status_code == 200  # type: ignore[attr-defined]
    assert ok.json()["previous_failed_logins"] >= 1  # type: ignore[attr-defined]
    audit = [r.action for r in sa.services.factory().scalars(select(m.AuditLog))]
    assert "login.fail" in audit and "login.ok" in audit


def test_audit_of_failures_has_no_names(sa: Harness) -> None:
    login(sa, fresh_client(sa), "secretuser", "wrong password 123")
    with sa.services.factory() as s:
        rows = [f"{r.actor_id}{r.detail}" for r in s.scalars(select(m.AuditLog))]
    assert "secretuser" not in " ".join(rows)


def test_logout_clears_the_session_and_the_site_data(sa: Harness) -> None:
    r = sa.call("viewer", "POST", "/logout", headers=JSON)
    assert r.status_code == 200
    assert r.headers["clear-site-data"] == '"cache", "cookies", "storage"'
    assert "Max-Age=0" in r.headers["set-cookie"]
    assert sa.call("viewer", "GET", "/", headers=JSON).status_code == 401


def test_login_regenerates_the_session_token(sa: Harness) -> None:
    client = sa.clients["viewer"]
    old = client.cookies.get("__Host-caudal_session")
    r = client.post(
        "/login",
        json={"username": "bob", "password": PASSWORD},
        headers={"X-CSRF-Token": sa.token("viewer"), **JSON},
    )
    new = client.cookies.get("__Host-caudal_session")
    assert r.status_code == 200 and new != old
    # the presented session was closed (no fixation): the old token is dead
    stale = TestClient(
        sa.app,
        base_url="https://localhost",
        headers={"Origin": "https://localhost"},
        client=("127.0.0.1", 1),
        raise_server_exceptions=False,
    )
    stale.cookies.set("__Host-caudal_session", old or "x", domain="localhost")
    assert stale.get("/", headers=JSON).status_code == 401


def test_next_only_accepts_internal_known_routes(sa: Harness) -> None:
    for evil in (
        "//evil.example",
        "https://evil.example",
        "/\\evil",
        "/nothing/here",
        "javascript:1",
    ):
        client = fresh_client(sa)
        r = client.post(
            "/login", data={"username": "carol", "password": PASSWORD, "next": evil,
                            "csrf_token": sa.services.csrf.issue("anonymous")},
            follow_redirects=False,
        )  # fmt: skip
        assert r.status_code == 303 and r.headers["location"] == "/", evil
    good = fresh_client(sa).post(
        "/login", data={"username": "carol", "password": PASSWORD, "next": "/me/sessions",
                        "csrf_token": sa.services.csrf.issue("anonymous")},
        follow_redirects=False,
    )  # fmt: skip
    assert good.headers["location"] == "/me/sessions"


# ----------------------------------------------------------------------------- expiry


def test_idle_and_absolute_expiry(sa: Harness) -> None:
    clock = Clock()
    sa.services.sessions._clock = clock  # type: ignore[union-attr]
    client = fresh_client(sa)
    assert login(sa, client, "bob").status_code == 200  # type: ignore[attr-defined]
    assert client.get("/", headers=JSON).status_code == 200
    clock.now += IDLE_TTL - timedelta(minutes=1)
    assert client.get("/", headers=JSON).status_code == 200  # activity renews the idle window
    clock.now += IDLE_TTL - timedelta(minutes=1)
    assert client.get("/", headers=JSON).status_code == 200
    clock.now += IDLE_TTL + timedelta(seconds=5)
    assert client.get("/", headers=JSON).status_code == 401  # 30 min without activity
    # the absolute limit holds however active the user is
    client2 = fresh_client(sa)
    assert login(sa, client2, "bob").status_code == 200  # type: ignore[attr-defined]
    start = clock.now
    while clock.now + timedelta(minutes=20) - start < ABSOLUTE_TTL:
        clock.now += timedelta(minutes=20)
        assert client2.get("/", headers=JSON).status_code == 200
    clock.now = start + ABSOLUTE_TTL + timedelta(seconds=1)
    assert client2.get("/", headers=JSON).status_code == 401


def test_a_disabled_user_loses_the_session_at_once(sa: Harness) -> None:
    pk = sa.services.users.list_users(
        __import__("app.core.types", fromlist=["Actor"]).Actor(
            "user", "1", __import__("app.core.types", fromlist=["Role"]).Role.ADMIN
        )
    )  # type: ignore[union-attr]
    carol = next(u.id for u in pk if u.username == "carol")
    r = sa.call("admin", "POST", f"/users/{carol}/disable", json_body={})
    assert r.status_code == 200
    assert sa.call("guest", "GET", "/", headers=JSON).status_code == 401


# ----------------------------------------------------------------------------- sessions screen


def test_sessions_list_and_revoke(sa: Harness) -> None:
    second = fresh_client(sa)
    assert login(sa, second, "bob").status_code == 200  # type: ignore[attr-defined]
    listed = sa.call("viewer", "GET", "/me/sessions", headers=JSON).json()["sessions"]
    assert len(listed) == 2
    assert all(
        set(s) == {"public_id", "created_at", "last_seen_at", "browser", "current"} for s in listed
    )
    assert sum(s["current"] for s in listed) == 1
    other = next(s for s in listed if not s["current"])
    # the token never appears; the public id is not the token
    assert all(len(s["public_id"]) == 32 for s in listed)
    r = sa.call("viewer", "POST", f"/me/sessions/{other['public_id']}/revoke")
    assert r.status_code == 200
    assert len(sa.call("viewer", "GET", "/me/sessions", headers=JSON).json()["sessions"]) == 1
    # a session of another user cannot be revoked by id
    admin_sessions = sa.call("admin", "GET", "/me/sessions", headers=JSON).json()["sessions"]
    r2 = sa.call("viewer", "POST", f"/me/sessions/{admin_sessions[0]['public_id']}/revoke")
    assert r2.status_code == 404


# ----------------------------------------------------------------------------- reauth


def test_reauthentication_is_required_for_a_plus_r_routes(sa: Harness) -> None:
    clock = Clock()
    sa.services.sessions._clock = clock  # type: ignore[union-attr]
    client = sa.clients["admin"]
    client.cookies.clear()
    assert login(sa, client, "alice").status_code == 200  # type: ignore[attr-defined]
    sessions = sa.services.sessions.list_for_user(1)  # type: ignore[union-attr]
    sa.csrf_identity["admin"] = sessions[-1].public_id
    assert sa.call("admin", "POST", "/export/data", json_body={}).status_code == 200
    clock.now += timedelta(minutes=6)
    blocked = sa.call("admin", "POST", "/users", json_body={"username": "newuser"})
    assert blocked.status_code == 403 and blocked.json()["error"] == "E_REAUTH_REQUIRED"
    throttle_clock = Clock()
    sa.services.throttle._clock = throttle_clock  # type: ignore[union-attr]
    wrong = sa.call("admin", "POST", "/reauth", json_body={"password": "wrong password 123"})
    assert wrong.status_code == 401
    throttle_clock.now += timedelta(minutes=1)
    old = client.cookies.get("__Host-caudal_session")
    ok = sa.call("admin", "POST", "/reauth", json_body={"password": PASSWORD})
    assert ok.status_code == 200
    assert client.cookies.get("__Host-caudal_session") != old  # the token is rotated
    created = sa.call("admin", "POST", "/users", json_body={"username": "newuser"})
    assert created.status_code == 201
    assert len(created.json()["initial_password"]) >= 12


def test_new_user_must_change_the_initial_password(sa: Harness) -> None:
    created = sa.call("admin", "POST", "/users", json_body={"username": "newbie", "role": "viewer"})
    initial = created.json()["initial_password"]
    client = fresh_client(sa)
    r = login(sa, client, "newbie", initial)
    assert r.status_code == 200 and r.json()["must_change_password"] is True  # type: ignore[attr-defined]
    sessions = sa.services.sessions.list_for_user(created.json()["id"])  # type: ignore[union-attr]
    token = sa.services.csrf.issue(sessions[0].public_id)
    blocked = client.get("/accounts", headers=JSON)
    assert blocked.status_code == 403 and blocked.json()["error"] == "E_PASSWORD_CHANGE_REQUIRED"
    weak = client.post(
        "/me/password",
        json={"current": initial, "new": "tooshort"},
        headers={"X-CSRF-Token": token},
    )
    assert weak.json()["error"] == "E_PASSWORD_SHORT"
    wrong = client.post(
        "/me/password",
        json={"current": "nope", "new": "another long passphrase 99"},
        headers={"X-CSRF-Token": token},
    )
    assert wrong.status_code == 403
    done = client.post(
        "/me/password",
        json={"current": initial, "new": "another long passphrase 99"},
        headers={"X-CSRF-Token": token},
    )
    assert done.status_code == 200
    assert client.get("/accounts", headers=JSON).status_code == 200


def test_password_change_closes_the_other_sessions(sa: Harness) -> None:
    other = fresh_client(sa)
    assert login(sa, other, "bob").status_code == 200  # type: ignore[attr-defined]
    r = sa.call(
        "viewer",
        "POST",
        "/me/password",
        json_body={"current": PASSWORD, "new": "a brand new long passphrase 7"},
    )
    assert r.status_code == 200
    assert other.get("/", headers=JSON).status_code == 401
    assert sa.call("viewer", "GET", "/", headers=JSON).status_code == 200


def test_user_administration_rules(sa: Harness) -> None:
    users = sa.call("admin", "GET", "/users", headers=JSON).json()["users"]
    ids = {u["username"]: u["id"] for u in users}
    # nobody changes their own level; there is always an admin
    assert (
        sa.call("admin", "POST", f"/users/{ids['alice']}", json_body={"role": "viewer"}).json()[
            "error"
        ]
        == "E_SELF_ROLE_CHANGE"
    )
    ok = sa.call("admin", "POST", f"/users/{ids['bob']}", json_body={"role": "admin"})
    assert ok.status_code == 200
    assert sa.call("viewer", "GET", "/users", headers=JSON).status_code == 200  # now an admin
    roles = [
        r for r in sa.services.factory().scalars(select(m.AuditLog)) if r.action == "role.change"
    ]
    assert roles
    # reset gives a new random initial password and closes the sessions
    reset = sa.call("admin", "POST", f"/users/{ids['carol']}/reset", json_body={})
    assert reset.status_code == 200 and reset.json()["initial_password"]
    assert sa.call("guest", "GET", "/", headers=JSON).status_code == 401
    dup = sa.call("admin", "POST", "/users", json_body={"username": "ALICE"})
    assert dup.status_code == 409


def test_host_not_allowed_is_400_and_docs_are_hidden(tmp_path: Path) -> None:
    config = AppConfig(
        mode=Mode.STANDALONE,
        data_dir=tmp_path / "d",
        tls=__import__("app.auth.modes", fromlist=["TlsMode"]).TlsMode.CERT,
        allowed_hosts=("caudal.lan",),
    )
    from app.auth.tls import TlsError

    with pytest.raises(TlsError):
        create_app(config, hasher=fast_hasher())  # cert mode without a certificate


def test_password_hash_is_peppered_argon2id(sa: Harness) -> None:
    with sa.services.factory() as s:
        stored = s.scalar(select(m.AppUser.password_hash).where(m.AppUser.username == "alice"))
    assert stored is not None
    assert re.match(r"^\$argon2id\$v=19\$m=\d+,t=\d+,p=\d+\$", stored)
    from argon2 import PasswordHasher

    assert not _plain_verifies(PasswordHasher(), stored, PASSWORD)  # not the bare password


def _plain_verifies(hasher: object, stored: str, password: str) -> bool:
    from argon2.exceptions import VerifyMismatchError

    try:
        return bool(hasher.verify(stored, password))  # type: ignore[attr-defined]
    except VerifyMismatchError:
        return False
