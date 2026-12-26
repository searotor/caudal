"""The persistent per-account login delay (AUT-S1): IP-independent, capped, never permanent."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.auth.throttle import ACCOUNT_FREE_FAILURES, MAX_DELAY, account_delay
from app.auth.users import AuthError
from app.db import models as m
from tests.api.conftest import PASSWORD, Harness

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


def test_account_delay_table() -> None:
    assert account_delay(ACCOUNT_FREE_FAILURES) == timedelta(0)
    assert account_delay(ACCOUNT_FREE_FAILURES + 1) == timedelta(seconds=1)
    assert account_delay(ACCOUNT_FREE_FAILURES + 4) == timedelta(seconds=8)
    assert account_delay(10_000) == MAX_DELAY == timedelta(minutes=15)


def _fail(h: Harness, name: str, n: int) -> None:
    throttle = h.services.throttle
    assert throttle is not None
    for _ in range(n):
        throttle.record_failure(name)


def test_after_free_failures_the_account_waits_whatever_the_ip(standalone: Harness) -> None:
    throttle, users = standalone.services.throttle, standalone.services.users
    assert throttle is not None and users is not None
    throttle._clock = lambda: NOW  # type: ignore[method-assign]
    _fail(standalone, "bob", ACCOUNT_FREE_FAILURES + 3)
    # a fresh address (no per-IP history) still waits, and even the right password
    with pytest.raises(AuthError) as err:
        users.authenticate("bob", PASSWORD, "10.77.0.1")
    assert err.value.code == "E_LOGIN_THROTTLED" and err.value.retry_after == 5  # 4 s + 1
    with standalone.services.factory() as s:
        row = s.scalar(select(m.AppUser).where(m.AppUser.username == "bob"))
        assert row is not None and row.next_attempt_at is not None
        assert row.failed_logins == ACCOUNT_FREE_FAILURES + 3 and not row.disabled
    # the delay ends by itself: nothing is locked for good, and a success clears the state
    throttle._clock = lambda: NOW + timedelta(seconds=6)  # type: ignore[method-assign]
    ok = users.authenticate("bob", PASSWORD, "10.77.0.2")
    assert ok.previous_failed_logins == ACCOUNT_FREE_FAILURES + 3
    with standalone.services.factory() as s:
        row = s.scalar(select(m.AppUser).where(m.AppUser.username == "bob"))
        assert row is not None and row.failed_logins == 0 and row.next_attempt_at is None


def test_the_account_delay_is_capped_at_fifteen_minutes(standalone: Harness) -> None:
    throttle, users = standalone.services.throttle, standalone.services.users
    assert throttle is not None and users is not None
    throttle._clock = lambda: NOW  # type: ignore[method-assign]
    _fail(standalone, "bob", ACCOUNT_FREE_FAILURES + 60)
    with pytest.raises(AuthError) as err:
        users.authenticate("bob", PASSWORD, "10.77.0.3")
    assert err.value.retry_after == int(MAX_DELAY.total_seconds()) + 1
    throttle._clock = lambda: NOW + MAX_DELAY + timedelta(seconds=1)  # type: ignore[method-assign]
    assert users.authenticate("bob", PASSWORD, "10.77.0.4").user_id > 0


def test_below_the_threshold_no_account_delay(standalone: Harness) -> None:
    throttle, users = standalone.services.throttle, standalone.services.users
    assert throttle is not None and users is not None
    throttle._clock = lambda: NOW  # type: ignore[method-assign]
    _fail(standalone, "bob", ACCOUNT_FREE_FAILURES)
    assert users.authenticate("bob", PASSWORD, "10.77.0.5").user_id > 0


def test_unknown_accounts_get_the_same_delay_and_answer(standalone: Harness) -> None:
    throttle, users = standalone.services.throttle, standalone.services.users
    assert throttle is not None and users is not None
    throttle._clock = lambda: NOW  # type: ignore[method-assign]
    _fail(standalone, "bob", ACCOUNT_FREE_FAILURES + 3)
    _fail(standalone, "nobody", ACCOUNT_FREE_FAILURES + 3)
    seen = []
    for name, ip in (("bob", "10.78.0.1"), ("nobody", "10.78.0.2")):
        with pytest.raises(AuthError) as err:
            users.authenticate(name, "wrong password 123", ip)
        seen.append((err.value.code, err.value.retry_after))
    assert seen[0] == seen[1] == ("E_LOGIN_THROTTLED", 5)
    # and a long time later the unknown account's memory is gone too
    throttle._clock = lambda: NOW + timedelta(days=2)  # type: ignore[method-assign]
    with pytest.raises(AuthError) as err2:
        users.authenticate("nobody", "wrong password 123", "10.78.0.3")
    assert err2.value.code == "E_LOGIN"
