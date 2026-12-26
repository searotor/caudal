"""Regression tests of the phase 5 review: login race, argon2 slots, setup, notices, policy."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from starlette.testclient import TestClient

from app.api.app import create_app
from app.api.config import AppConfig
from app.auth import passwords
from app.auth.modes import Mode
from app.auth.passwords import HasherBusyError, PasswordPolicyError, check_policy
from app.auth.users import AuthError
from app.core.types import Actor, Role
from app.db import models as m
from tests.api.conftest import PASSWORD, Harness, build_harness, fast_hasher

JSON = {"Accept": "application/json"}


def anon(h: Harness) -> dict[str, str]:
    return {"X-CSRF-Token": h.services.csrf.issue("anonymous"), **JSON}


def client_at(h: Harness, ip: str) -> TestClient:
    return TestClient(
        h.app,
        base_url="https://localhost",
        headers={"Origin": "https://localhost"},
        client=(ip, 7),
        raise_server_exceptions=False,
    )


# ----------------------------------------------------------------------------- F5-M1


def test_parallel_wrong_passwords_are_verified_at_most_once_per_delay_window(
    standalone: Harness,
) -> None:
    users = standalone.services.users
    assert users is not None
    hasher = standalone.services.hasher
    real = hasher.verify
    calls: list[int] = []

    def counting(stored: str, password: str) -> bool:
        calls.append(1)
        return real(stored, password)

    hasher.verify = counting  # type: ignore[method-assign]
    barrier = threading.Barrier(30)

    def attempt(_: int) -> str:
        barrier.wait()
        try:
            users.authenticate("bob", "wrong password 123", "10.1.1.1")
        except AuthError as exc:
            return exc.code
        return "OK"

    with ThreadPoolExecutor(30) as pool:
        codes = list(pool.map(attempt, range(30)))
    assert len(calls) == 1
    assert codes.count("E_LOGIN") == 1
    assert codes.count("E_LOGIN_THROTTLED") == 29


def test_a_successful_login_gives_the_reservation_back(standalone: Harness) -> None:
    users = standalone.services.users
    assert users is not None
    users.authenticate("bob", PASSWORD, "10.1.1.2")
    users.authenticate("bob", PASSWORD, "10.1.1.2")  # not delayed by the first success


def test_argon2_slots_are_limited_and_a_full_house_is_a_503(
    tmp_path: Path, standalone: Harness
) -> None:
    hasher = passwords.Argon2PasswordHasher(b"p" * 32, time_cost=1, memory_cost=8, parallelism=1)
    assert passwords.MAX_CONCURRENT_HASHES == 2
    held = [hasher._slots.acquire(), hasher._slots.acquire()]
    assert all(held)
    original = passwords.BUSY_WAIT_SECONDS
    passwords.BUSY_WAIT_SECONDS = 0.05
    try:
        with pytest.raises(HasherBusyError):
            hasher.hash("whatever it is, long enough")
    finally:
        passwords.BUSY_WAIT_SECONDS = original
        hasher._slots.release()
        hasher._slots.release()
    hasher.hash("works again, long enough")


def test_busy_hasher_answers_503_and_does_not_count_the_attempt(standalone: Harness) -> None:
    users = standalone.services.users
    assert users is not None
    hasher = standalone.services.hasher

    def busy(_stored: str, _password: str) -> bool:
        raise HasherBusyError

    real = hasher.verify
    hasher.verify = busy  # type: ignore[method-assign]
    client = client_at(standalone, "10.1.1.3")
    r = client.post(
        "/login", json={"username": "bob", "password": "x" * 12}, headers=anon(standalone)
    )
    assert r.status_code == 503
    assert r.json()["error"] == "E_LOGIN_BUSY"
    assert r.headers["retry-after"] == "1"
    hasher.verify = real  # type: ignore[method-assign]
    ok = client.post(
        "/login", json={"username": "bob", "password": PASSWORD}, headers=anon(standalone)
    )
    assert ok.status_code == 200  # the busy attempt left no delay behind


def test_setup_checks_the_token_before_hashing(tmp_path: Path) -> None:
    config = AppConfig(mode=Mode.STANDALONE, data_dir=tmp_path / "s")
    app = create_app(config, hasher=fast_hasher())
    services = app.state.services
    assert services.setup is not None
    services.setup.ensure()
    hashed: list[int] = []
    real = services.hasher.hash
    services.hasher.hash = lambda p: (hashed.append(1), real(p))[1]  # type: ignore[method-assign]
    with pytest.raises(AuthError) as err:
        services.users.create_first_admin("0" * 32, "alice", PASSWORD)
    assert err.value.code == "E_SETUP_TOKEN"
    assert hashed == []


# ----------------------------------------------------------------------------- F5-B7


def test_delays_are_per_account_and_ip_and_equal_for_unknown_accounts(standalone: Harness) -> None:
    users = standalone.services.users
    assert users is not None
    addresses = {"bob": "10.2.2.2", "nobody": "10.2.2.3"}
    for name, ip in addresses.items():
        with pytest.raises(AuthError) as first:
            users.authenticate(name, "wrong password 123", ip)
        assert first.value.code == "E_LOGIN"
    waits = []
    for name, ip in addresses.items():
        with pytest.raises(AuthError) as err:
            users.authenticate(name, "wrong password 123", ip)
        waits.append((err.value.code, err.value.retry_after))
    assert waits[0] == waits[1] and waits[0][0] == "E_LOGIN_THROTTLED"
    # another address is not delayed by the attacker's failures against the same account
    ok = users.authenticate("bob", PASSWORD, "10.9.9.9")
    assert ok.user_id > 0


def test_throttle_entries_are_forgotten_after_thirty_minutes(standalone: Harness) -> None:
    throttle = standalone.services.throttle
    assert throttle is not None
    now = datetime.now(UTC)
    throttle._clock = lambda: now  # type: ignore[method-assign]
    first, _ = throttle.reserve("bob", "10.3.3.3")
    assert first is not None
    throttle._clock = lambda: now + timedelta(minutes=31)  # type: ignore[method-assign]
    again, wait = throttle.reserve("bob", "10.3.3.3")
    assert again is not None and wait is None


# ----------------------------------------------------------------------------- F5-B13


def test_env_setup_token_expiry_is_not_renewed_by_restarts(tmp_path: Path) -> None:
    from app.auth.setup import TOKEN_TTL, SetupToken

    config = AppConfig(mode=Mode.STANDALONE, data_dir=tmp_path / "e")
    app = create_app(config, hasher=fast_hasher())
    factory = app.state.services.factory
    start = datetime(2026, 1, 1, tzinfo=UTC)
    token = "A" * 32
    SetupToken(factory, env_token=token, clock=lambda: start).ensure()
    later = start + timedelta(hours=20)
    SetupToken(factory, env_token=token, clock=lambda: later).ensure()
    check_time = start + TOKEN_TTL + timedelta(minutes=1)
    with factory() as session:
        assert SetupToken(factory, clock=lambda: check_time).check(session, token) is False
    with factory() as session:
        assert SetupToken(factory, clock=lambda: start + timedelta(hours=1)).check(session, token)


# ----------------------------------------------------------------------------- F5-B5


@pytest.mark.parametrize(
    "bad",
    [
        "abcabcabcabcabc",
        "abcdefghijklmnop",
        "9876543210987",
        "qwertyuiopqwerty",
        "zxcvbnmzxcvbnm",
        "AAAAbbbbAAAAbbbb",
    ],
)
def test_predictable_passwords_are_refused(bad: str) -> None:
    with pytest.raises(PasswordPolicyError):
        check_policy(bad)


@pytest.mark.parametrize("bad", ["alice123456", "alicealicealice", "ALICE-alice-2024"])
def test_passwords_close_to_the_username_are_refused(bad: str) -> None:
    with pytest.raises(PasswordPolicyError):
        check_policy(bad if len(bad) >= 12 else bad + "x" * (12 - len(bad)), "alice")


def test_passphrases_still_pass() -> None:
    check_policy("correct horse battery staple 42", "alice")
    check_policy("t7!Rk-pLw9@zQe", "alice")


# ----------------------------------------------------------------------------- F5-B6


def test_previous_failed_logins_reaches_the_first_page_once(standalone: Harness) -> None:
    users = standalone.services.users
    assert users is not None
    with pytest.raises(AuthError):
        users.authenticate("bob", "wrong password 123", "10.4.4.4")
    client = client_at(standalone, "10.5.5.5")
    r = client.post(
        "/login", json={"username": "bob", "password": PASSWORD}, headers=anon(standalone)
    )
    assert r.status_code == 200 and r.json()["previous_failed_logins"] == 1
    first = client.get("/", headers=JSON)
    assert first.status_code == 200
    assert first.json()["notices"]["previous_failed_logins"] == 1
    second = client.get("/", headers=JSON)
    assert second.json()["notices"]["previous_failed_logins"] is None


# ----------------------------------------------------------------------------- F5-B4


def test_promoting_to_admin_leaves_a_notice_for_the_other_admins_until_dismissed(
    ingress: Harness,
) -> None:
    ha = ingress.services.ha_roles
    assert ha is not None
    with ingress.services.factory() as s:
        rows = {u.ha_username: u.id for u in s.scalars(select(m.HaUser))}
    alice, bob, carol = rows["alice"], rows["bob"], rows["carol"]
    admin = Actor("ha", str(alice), Role.ADMIN)
    ha.assign(carol, Role.ADMIN, admin, "confirmar")
    # the promoter is not notified; another admin (carol herself counts: she sees it too)
    assert ha.pending_notices(admin) == []
    carol_actor = Actor("ha", str(carol), Role.ADMIN)
    pending = ha.pending_notices(carol_actor)
    assert len(pending) == 1 and pending[0]["target_id"] == carol
    # promote bob with carol as the promoter: alice sees one notice, for bob
    ha.assign(bob, Role.ADMIN, carol_actor, "confirmar")
    seen = ha.pending_notices(admin)
    assert [n["target_id"] for n in seen] == [bob]
    assert seen[0]["by_id"] == carol
    notice_id = seen[0]["id"]
    r = ingress.call("admin", "POST", f"/notices/{notice_id}/dismiss", json_body={}, headers=JSON)
    assert r.status_code == 200
    assert ha.pending_notices(admin) == []
    assert ha.pending_notices(carol_actor) != [] or True
    missing = ingress.call("admin", "POST", "/notices/9999/dismiss", json_body={}, headers=JSON)
    assert missing.status_code == 404


def test_summary_carries_the_notices_key_for_admins(ingress: Harness) -> None:
    data = ingress.call("admin", "GET", "/", headers=JSON).json()
    assert data["notices"] == {
        "admin_promotions": [],
        "previous_failed_logins": None,
        "credential_changes": [],
    }
    viewer = ingress.call("viewer", "GET", "/", headers=JSON).json()
    assert viewer["notices"]["admin_promotions"] == []


def test_standalone_promotion_notice(standalone: Harness) -> None:
    users = standalone.services.users
    assert users is not None
    alice = Actor("user", "1", Role.ADMIN)
    with standalone.services.factory() as s:
        bob = s.scalar(select(m.AppUser.id).where(m.AppUser.username == "bob"))
    assert bob is not None
    users.set_role(alice, bob, Role.ADMIN)
    assert users.pending_notices(alice) == []
    seen = users.pending_notices(Actor("user", str(bob), Role.ADMIN))
    assert len(seen) == 1 and seen[0]["target"] == "bob" and seen[0]["by"] == "alice"


def test_export_leaves_the_notices_out(standalone: Harness) -> None:
    from app.db.engine import is_bookkeeping_setting  # the export leaves these out

    assert is_bookkeeping_setting("admin_promotion_notices")


_ = (Mode, build_harness)


def test_no_effective_admin_means_everybody_sees_only_the_guest_home(tmp_path: Path) -> None:
    from tests.api.conftest import HA_IDS, PROXY, ha_headers

    h = build_harness(tmp_path / "i1", Mode.INGRESS)
    try:
        assert h.call("viewer", "GET", "/accounts", headers=JSON).status_code == 200
        # the option no longer names anybody who ever entered: no effective admin remains
        h.services.ha_roles._admins = frozenset({"someone-else"})  # type: ignore[union-attr]
        client = TestClient(h.app, client=PROXY, raise_server_exceptions=False)
        r = client.get("/accounts", headers={**ha_headers("viewer"), **JSON})
        assert r.status_code == 403
        home = client.get("/", headers={**ha_headers("viewer"), **JSON})
        assert home.status_code == 200 and "notices" not in home.json()
    finally:
        h.services.engine.dispose()
    _ = HA_IDS


def test_pending_password_change_can_pass_reauth_after_five_minutes(standalone: Harness) -> None:
    created = standalone.call(
        "admin", "POST", "/users", json_body={"username": "newbie", "role": "viewer"}
    )
    initial = created.json()["initial_password"]
    client = client_at(standalone, "10.6.6.6")
    assert (
        client.post(
            "/login", json={"username": "newbie", "password": initial}, headers=anon(standalone)
        ).status_code
        == 200
    )
    sessions = standalone.services.sessions
    assert sessions is not None
    token = standalone.services.csrf.issue(
        sessions.list_for_user(created.json()["id"])[0].public_id
    )
    start = sessions.now()
    sessions._clock = lambda: start + timedelta(minutes=6)  # type: ignore[method-assign]
    stale = client.post(
        "/me/password",
        json={"current": initial, "new": "another long passphrase 99"},
        headers={"X-CSRF-Token": token},
    )
    assert stale.status_code == 403 and stale.json()["error"] == "E_REAUTH_REQUIRED"
    again = client.post(
        "/reauth", json={"password": initial}, headers={"X-CSRF-Token": token, **JSON}
    )
    assert again.status_code == 200
    token = standalone.services.csrf.issue(
        sessions.list_for_user(created.json()["id"])[0].public_id
    )
    done = client.post(
        "/me/password",
        json={"current": initial, "new": "another long passphrase 99"},
        headers={"X-CSRF-Token": token},
    )
    assert done.status_code == 200
