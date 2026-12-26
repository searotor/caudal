"""Exponential login delay per (account, IP), per IP and per account; never a permanent lock.

Two layers. The fast one lives in memory and is keyed by (account, IP) and by IP: ``2^(n-1)`` s
from the first failure, forgotten after 30 minutes. The slow one is per account **whatever the IP**
and survives a restart: from the 21st failure since the last successful sign-in the account waits
``2^(n-21)`` s, at most 15 minutes (``app_user.failed_logins`` and ``next_attempt_at``). It slows a
distributed guessing attack that the per-IP tables do not see, and it never locks permanently: a
success, the end of the wait or a password reset by an administrator clears it. An unknown account
goes through an in-memory copy of the same rule, so the answer is identical.

An attempt is *reserved* before the password is verified: the failure is counted under one lock,
so parallel requests see the delay of the first one and at most one verification runs per delay
window (F5-M1). A successful attempt gives its reservation back. Known and unknown accounts go
through the same table, so the delay (and ``Retry-After``) is identical for both (F5-B7).
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from app.db import models as m

MAX_DELAY: Final = timedelta(minutes=15)
_FORGET_AFTER: Final = timedelta(minutes=30)
_MAX_ENTRIES: Final = 10_000
# Failures since the last success before the per-account delay starts (AUT-S1).
ACCOUNT_FREE_FAILURES: Final = 20
_ACCOUNT_FORGET_AFTER: Final = timedelta(hours=24)  # unknown accounts only


def delay_for(failures: int) -> timedelta:
    """1 s after the first failure, doubling, capped at 15 minutes."""
    if failures <= 0:
        return timedelta(0)
    seconds = 2 ** min(failures - 1, 20)
    return min(timedelta(seconds=seconds), MAX_DELAY)


def account_delay(failures: int) -> timedelta:
    """Per-account delay: none up to ``ACCOUNT_FREE_FAILURES``, then 1 s doubling, max 15 min."""
    return delay_for(failures - ACCOUNT_FREE_FAILURES)


def _fmt(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _parse(text: str) -> datetime | None:
    try:
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=UTC)
    except ValueError:
        return None


@dataclass
class _Entry:
    failures: int
    next_at: datetime
    last: datetime


class _Table:
    """A bounded in-memory table; every method is called with the throttle lock held."""

    def __init__(self, forget_after: timedelta = _FORGET_AFTER) -> None:
        self._data: OrderedDict[str, _Entry] = OrderedDict()
        self._forget_after = forget_after

    def get(self, key: str, now: datetime) -> _Entry | None:
        entry = self._data.get(key)
        if entry is not None and now - entry.last > self._forget_after:
            del self._data[key]
            return None
        return entry

    def wait(self, key: str, now: datetime) -> timedelta | None:
        entry = self.get(key, now)
        if entry is None or entry.next_at <= now:
            return None
        return entry.next_at - now

    def bump(
        self,
        key: str,
        now: datetime,
        delay: Callable[[int], timedelta] = delay_for,
    ) -> tuple[_Entry | None, _Entry]:
        """Count one failure; returns the previous entry and the new one (to undo it)."""
        previous = self.get(key, now)
        failures = 1 if previous is None else previous.failures + 1
        created = _Entry(failures, now + delay(failures), now)
        self._data.pop(key, None)
        self._data[key] = created
        while len(self._data) > _MAX_ENTRIES:
            self._data.popitem(last=False)
        return previous, created

    def restore(self, key: str, previous: _Entry | None, created: _Entry) -> None:
        """Undo ``bump`` only if nobody counted another failure since (never forgive more)."""
        if self._data.get(key) is not created:
            return
        if previous is None:
            del self._data[key]
        else:
            self._data[key] = previous

    def drop(self, key: str) -> None:
        self._data.pop(key, None)


@dataclass(frozen=True)
class Reservation:
    """A counted attempt: ``LoginThrottle.release`` gives it back (success or aborted)."""

    pair: str
    ip: str
    previous_ip: _Entry | None
    created_ip: _Entry
    previous_pair: _Entry | None
    created_pair: _Entry


class LoginThrottle:
    """Per (account, client IP) and per client IP; ``app_user.failed_logins`` is only a counter."""

    def __init__(
        self, factory: sessionmaker[Session], *, clock: Callable[[], datetime] | None = None
    ) -> None:
        self._factory = factory
        self._clock = clock or (lambda: datetime.now(UTC))
        self._lock = threading.Lock()
        self._ips = _Table()
        self._pairs = _Table()
        self._unknown = _Table(_ACCOUNT_FORGET_AFTER)  # accounts without a row (same rule)

    @staticmethod
    def _pair(username_norm: str, client_ip: str) -> str:
        return f"{client_ip}\x00{username_norm}"

    def reserve(
        self, username_norm: str, client_ip: str
    ) -> tuple[Reservation | None, timedelta | None]:
        """Count this attempt as a failure unless a delay is pending.

        Returns ``(reservation, None)`` when the attempt may go on and ``(None, wait)`` when it
        must wait. Check and count happen under one lock.
        """
        now = self._clock()
        pair = self._pair(username_norm, client_ip)
        account_wait = self._account_wait(username_norm, now)
        with self._lock:
            waits = [
                w
                for w in (self._ips.wait(client_ip, now), self._pairs.wait(pair, now))
                if w is not None
            ]
            if account_wait is not None:
                waits.append(account_wait)
            if waits:
                return None, max(waits)
            previous_ip, created_ip = self._ips.bump(client_ip, now)
            previous_pair, created_pair = self._pairs.bump(pair, now)
        return Reservation(
            pair, client_ip, previous_ip, created_ip, previous_pair, created_pair
        ), None

    def release(self, reservation: Reservation, *, success: bool) -> None:
        """Give the attempt back: a success forgets the pair and restores the IP's state; an
        attempt that was never verified (server busy) restores both."""
        with self._lock:
            self._ips.restore(reservation.ip, reservation.previous_ip, reservation.created_ip)
            if success:
                self._pairs.drop(reservation.pair)
            else:
                self._pairs.restore(
                    reservation.pair, reservation.previous_pair, reservation.created_pair
                )

    def _account_wait(self, username_norm: str, now: datetime) -> timedelta | None:
        """The pending per-account delay, whatever the IP (None when there is none)."""
        with self._factory() as session:
            row = session.execute(
                select(m.AppUser.next_attempt_at).where(m.AppUser.username == username_norm)
            ).one_or_none()
        if row is None:
            with self._lock:
                return self._unknown.wait(username_norm, now)
        until = None if row[0] is None else _parse(row[0])
        if until is None or until <= now:
            return None
        return until - now

    def record_failure(self, username_norm: str) -> None:
        """Count the failure of the account: the persistent counter shown after the next
        successful sign-in (ASVS 2.2.3) and, past the free failures, the account delay."""
        now = self._clock()
        with self._factory.begin() as session:
            user_id = session.scalar(
                select(m.AppUser.id).where(m.AppUser.username == username_norm)
            )
            known = user_id is not None
            if user_id is not None:
                row = session.execute(
                    select(m.AppUser.slow_failures, m.AppUser.last_failed_at).where(
                        m.AppUser.id == user_id
                    )
                ).one()
                last = None if row[1] is None else _parse(row[1])
                # Same rule as the in-memory copy of unknown accounts: a failure more than 24 h
                # after the previous one starts the delay count again (F5d-B1).
                stale = last is None or now - last > _ACCOUNT_FORGET_AFTER
                slow = 1 if stale else row[0] + 1
                values: dict[str, object] = {
                    "failed_logins": m.AppUser.failed_logins + 1,  # ASVS 2.2.3 notice, unchanged
                    "slow_failures": slow,
                    "last_failed_at": _fmt(now),
                }
                delay = account_delay(slow)
                if delay > timedelta(0):
                    values["next_attempt_at"] = _fmt(now + delay)
                session.execute(update(m.AppUser).where(m.AppUser.id == user_id).values(**values))
        if not known:
            with self._lock:
                self._unknown.bump(username_norm, now, account_delay)
