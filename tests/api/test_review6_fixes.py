"""Fixes of the delta security review (THREAT_MODEL 8.6.1): F5d-M1, B1, B2, I1."""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime, timedelta

import pytest

from app.api.denials import DENIALS
from app.api.errors import domain_error
from app.auth.throttle import ACCOUNT_FREE_FAILURES, LoginThrottle
from app.auth.users import AuthError
from tests.api.conftest import PASSWORD, Harness

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
JSON = {"Accept": "application/json", "Content-Type": "application/json"}


def _post_raw(h: Harness, raw: str) -> tuple[int, str, float]:
    start = time.perf_counter()
    r = h.call("admin", "POST", "/forecast/items", data=raw.encode(), headers=JSON)
    return r.status_code, r.text, time.perf_counter() - start


@pytest.mark.parametrize(
    "raw",
    [
        '{"category_id": 1e10000000}',
        '{"category_id": ' + "9" * 5000 + "}",
        '{"category_id": 1e31}',
        '{"category_id": ' + "1" * 41 + "}",
        '{"category_id": NaN}',
        '{"category_id": Infinity}',
    ],
    ids=["huge-exponent", "5000-digits", "exp31", "41-digits", "nan", "inf"],
)
def test_huge_json_numbers_are_a_fast_400(harness: Harness, raw: str) -> None:
    status, text, took = _post_raw(harness, raw)
    assert status == 400 and "E_BODY_INVALID" in text
    assert took < 0.5  # 50 ms of work; the rest is the test client


def test_the_number_parser_is_fast_and_keeps_small_decimals() -> None:
    from decimal import Decimal

    from app.api.body import _parse_float, _parse_int

    start = time.perf_counter()
    for text in ("1e10000000", "1" * 5000):
        with pytest.raises(ValueError):
            (_parse_float if "e" in text else _parse_int)(text)
    assert time.perf_counter() - start < 0.05
    assert _parse_float("12.50") == Decimal("12.50") and _parse_int("42") == 42
    assert _parse_float("1e30") == Decimal("1e30")


def test_duplicate_json_keys_are_refused(harness: Harness) -> None:
    status, text, _ = _post_raw(harness, '{"display_name": "A", "display_name": "B"}')
    r = harness.call(
        "admin", "POST", "/holders", data=b'{"display_name":"A","display_name":"B"}', headers=JSON
    )
    assert r.status_code == 400 and "E_BODY_INVALID" in r.text
    assert status == 400 and text


def test_domain_permission_errors_are_logged_as_level_denials(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    DENIALS._state.clear()
    error = domain_error(PermissionError("E_FORBIDDEN"))
    assert error is not None and error.status == 403
    reasons = [
        r.caudal_fields["reason"]  # type: ignore[attr-defined]
        for r in caplog.records
        if r.getMessage() == "ACCESS_DENIED"
    ]
    assert reasons == ["level"]


# ----------------------------------------------------------------------------- F5d-B1


def _fail(h: Harness, name: str, n: int) -> None:
    throttle = h.services.throttle
    assert throttle is not None
    for _ in range(n):
        throttle.record_failure(name)


def _answers(h: Harness, later: datetime) -> list[tuple[str, int | None]]:
    throttle, users = h.services.throttle, h.services.users
    assert throttle is not None and users is not None
    throttle._clock = lambda: later  # type: ignore[method-assign]
    seen: list[tuple[str, int | None]] = []
    for name in ("bob", "nobody"):
        for n in range(2):
            with pytest.raises(AuthError) as err:
                users.authenticate(name, "wrong password 123", f"10.9.{len(seen)}.{n}")
            seen.append((err.value.code, err.value.retry_after))
    return seen


def test_after_25_hours_known_and_unknown_accounts_answer_alike(standalone: Harness) -> None:
    throttle = standalone.services.throttle
    assert throttle is not None
    throttle._clock = lambda: NOW  # type: ignore[method-assign]
    _fail(standalone, "bob", 30)
    _fail(standalone, "nobody", 30)
    seen = _answers(standalone, NOW + timedelta(hours=25))
    assert seen[0] == seen[2] and seen[1] == seen[3]
    assert [code for code, _ in seen] == ["E_LOGIN"] * 4


def test_the_aviso_counter_is_unchanged_by_the_window(standalone: Harness) -> None:
    throttle, users = standalone.services.throttle, standalone.services.users
    assert throttle is not None and users is not None
    throttle._clock = lambda: NOW  # type: ignore[method-assign]
    _fail(standalone, "bob", 30)
    throttle._clock = lambda: NOW + timedelta(hours=25)  # type: ignore[method-assign]
    assert users.authenticate("bob", PASSWORD, "10.8.0.1").previous_failed_logins == 30


def test_a_restart_forgets_the_same_as_the_clock(standalone: Harness) -> None:
    throttle = standalone.services.throttle
    assert throttle is not None
    throttle._clock = lambda: NOW  # type: ignore[method-assign]
    _fail(standalone, "bob", ACCOUNT_FREE_FAILURES + 5)
    later = NOW + timedelta(hours=25)
    fresh = LoginThrottle(standalone.services.factory, clock=lambda: later)
    for n, name in enumerate(("bob", "nobody")):
        reservation, wait = fresh.reserve(name, f"10.7.0.{n + 10}")
        assert reservation is not None and wait is None
    # inside the window the persistent layer keeps its memory across a restart
    soon = LoginThrottle(standalone.services.factory, clock=lambda: NOW + timedelta(seconds=1))
    assert soon.reserve("bob", "10.7.0.2")[1] is not None
