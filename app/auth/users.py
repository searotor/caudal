"""Local users of the standalone mode (SPEC 9.1, 8.6; THREAT_MODEL AUT-*, WEB-E3)."""

from __future__ import annotations

import logging
import secrets
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.auth import notices
from app.auth.audit import audit
from app.auth.modes import normalize_name
from app.auth.passwords import Argon2PasswordHasher, HasherBusyError, check_policy
from app.auth.sessions import SessionStore
from app.auth.setup import SetupToken
from app.auth.throttle import LoginThrottle, Reservation
from app.core.roles import require_admin
from app.core.types import Actor, Role
from app.db import models as m
from app.db.audit import AuditAction, acting_as
from app.db.models import AuditOutcome, Locale
from app.logging import log_event

_log = logging.getLogger("caudal.auth")
INITIAL_PASSWORD_TTL: Final = timedelta(hours=72)
MAX_USERS: Final = 200


class AuthError(Exception):
    """A refused authentication operation; ``code`` is closed and carries no data."""

    def __init__(self, code: str, retry_after: int | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.retry_after = retry_after


@dataclass(frozen=True)
class LoginResult:
    user_id: int
    role: Role
    locale: str
    must_change_password: bool
    previous_failed_logins: int  # failures since the last successful login (ASVS 2.2.3)


@dataclass(frozen=True)
class UserView:
    id: int
    username: str
    role: Role
    locale: str
    disabled: bool
    must_change_password: bool
    last_login_at: str | None


def check_username(raw: str) -> str:
    """The stored (normalised) form of a username, or ``AuthError``."""
    if not isinstance(raw, str):
        raise AuthError("E_USERNAME")
    norm = normalize_name(raw)
    if not 3 <= len(norm) <= 64 or any(unicodedata.category(c)[0] in "CZ" for c in norm):
        raise AuthError("E_USERNAME")
    return norm


def _fmt(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _parse(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=UTC)


class UserService:
    def __init__(
        self,
        factory: sessionmaker[Session],
        hasher: Argon2PasswordHasher,
        throttle: LoginThrottle,
        sessions: SessionStore,
        setup: SetupToken,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._factory = factory
        self._hasher = hasher
        self._throttle = throttle
        self._sessions = sessions
        self._setup = setup
        self._clock = clock or (lambda: datetime.now(UTC))

    # ------------------------------------------------------------------ first administrator

    def create_first_admin(
        self, token: str, username: str, password: str, locale: str = "es"
    ) -> int:
        """``/setup``: only with the one-time token and only while there are no users."""
        norm = check_username(username)
        check_policy(password, norm)
        loc = _locale(locale)
        # The token is checked before the 64 MiB hash is computed, so an anonymous request
        # without it costs nothing (F5-M1); it is checked again in the writing transaction.
        with self._factory() as session:
            self._require_setup_open(session, token)
        digest = self._hasher.hash(password)  # outside the write lock: it is slow
        now = _fmt(self._clock())
        with self._factory.begin() as session:
            self._require_setup_open(session, token)
            self._setup.consume(session)
            user = m.AppUser(
                username=norm,
                password_hash=digest,
                role=Role.ADMIN,
                locale=loc,
                must_change_password=False,
                password_changed_at=now,
            )
            with acting_as(Actor("system", None, Role.ADMIN)):
                session.add(user)
                session.flush()
            audit(
                session,
                AuditAction.SETUP_DONE,
                Actor("user", str(user.id), Role.ADMIN),
                object_type="app_user",
                object_id=user.id,
            )
            return user.id

    def _require_setup_open(self, session: Session, token: str) -> None:
        if session.scalar(select(func.count()).select_from(m.AppUser)):
            raise AuthError("E_SETUP_CLOSED")
        if not self._setup.check(session, token):
            raise AuthError("E_SETUP_TOKEN")

    # ------------------------------------------------------------------ login

    def authenticate(self, username: str, password: str, client_ip: str) -> LoginResult:
        norm = normalize_name(username)[:80] if isinstance(username, str) else ""
        reservation = self._reserve(norm, client_ip)
        password = password if isinstance(password, str) and len(password) <= 1024 else ""
        with self._factory() as session:
            user = session.scalar(select(m.AppUser).where(m.AppUser.username == norm))
            snapshot = None
            if user is not None:
                snapshot = (
                    user.id,
                    user.password_hash,
                    user.disabled,
                    user.initial_password_expires_at,
                    user.role,
                    user.locale.value,
                    user.must_change_password,
                    user.failed_logins,
                )
        ok = False
        try:
            if snapshot is None:
                self._hasher.verify_dummy(password)
            else:
                uid, stored, disabled, expires, role, locale, must_change, failed = snapshot
                ok = self._hasher.verify(stored, password) and not disabled
                if ok and expires is not None and _parse(expires) <= self._clock():
                    ok = False  # an expired initial password is refused (ASVS 2.3.1)
        except HasherBusyError:
            self._throttle.release(reservation, success=False)  # it was never verified
            raise AuthError("E_LOGIN_BUSY", retry_after=HasherBusyError.retry_after) from None
        if snapshot is None or not ok:
            self._throttle.record_failure(norm)  # the attempt was counted when it was reserved
            with self._factory.begin() as session:
                actor = Actor("user", None if snapshot is None else str(snapshot[0]), Role.GUEST)
                audit(session, AuditAction.LOGIN_FAIL, actor, outcome=AuditOutcome.DENIED)
            log_event(_log, logging.INFO, "LOGIN_FAIL")
            raise AuthError("E_LOGIN")
        self._throttle.release(reservation, success=True)
        new_hash = None
        if self._hasher.needs_rehash(stored):
            try:
                new_hash = self._hasher.hash(password)
            except HasherBusyError:
                new_hash = None  # the next sign-in upgrades it
        with self._factory.begin() as session:
            row = session.get(m.AppUser, uid)
            if row is None:
                raise AuthError("E_LOGIN")
            row.failed_logins = 0
            row.next_attempt_at = None
            row.slow_failures = 0
            row.last_failed_at = None
            row.last_login_at = _fmt(self._clock())
            if new_hash is not None:
                row.password_hash = new_hash
            audit(session, AuditAction.LOGIN_OK, Actor("user", str(uid), role))
        log_event(_log, logging.INFO, "LOGIN_OK")
        return LoginResult(uid, role, locale, must_change, failed)

    def reauthenticate(self, user_id: int, password: str, client_ip: str) -> None:
        """``/reauth``: the password of the signed-in user, with the same delay on failures."""
        with self._factory() as session:
            norm = session.scalar(select(m.AppUser.username).where(m.AppUser.id == user_id))
        if norm is None:
            raise AuthError("E_LOGIN")
        reservation = self._reserve(norm, client_ip)
        try:
            verified = self.verify_password(user_id, password)
        except HasherBusyError:
            self._throttle.release(reservation, success=False)
            raise AuthError("E_LOGIN_BUSY", retry_after=HasherBusyError.retry_after) from None
        if not verified:
            self._throttle.record_failure(norm)
            with self._factory.begin() as session:
                audit(
                    session,
                    AuditAction.LOGIN_FAIL,
                    Actor("user", str(user_id), Role.GUEST),
                    outcome=AuditOutcome.DENIED,
                )
            raise AuthError("E_LOGIN")
        self._throttle.release(reservation, success=True)

    def _reserve(self, norm: str, client_ip: str) -> Reservation:
        reservation, wait = self._throttle.reserve(norm, client_ip)
        if reservation is None:
            assert wait is not None  # noqa: S101  # nosec B101
            raise AuthError("E_LOGIN_THROTTLED", retry_after=max(1, int(wait.total_seconds()) + 1))
        return reservation

    def verify_password(self, user_id: int, password: str) -> bool:
        """Re-authentication (``/reauth``): the password of the signed-in user."""
        with self._factory() as session:
            stored = session.scalar(select(m.AppUser.password_hash).where(m.AppUser.id == user_id))
        if stored is None:
            self._hasher.verify_dummy(password)
            return False
        return self._hasher.verify(stored, password if len(password) <= 1024 else "")

    # ------------------------------------------------------------------ own password

    def change_password(
        self, user_id: int, current: str, new: str, keep_public_id: str | None
    ) -> None:
        if not self.verify_password(user_id, current):
            raise AuthError("E_PASSWORD_CURRENT")
        with self._factory() as session:
            username = session.scalar(select(m.AppUser.username).where(m.AppUser.id == user_id))
        check_policy(new, username)
        digest = self._hasher.hash(new)
        with self._factory.begin() as session:
            row = session.get(m.AppUser, user_id)
            if row is None:
                raise AuthError("E_NOT_FOUND")
            forced = row.must_change_password  # the user is only finishing a reset or creation
            row.password_hash = digest
            row.password_changed_at = _fmt(self._clock())
            row.must_change_password = False
            row.initial_password_expires_at = None
            audit(
                session,
                AuditAction.PASSWORD_CHANGE,
                Actor("user", str(user_id), row.role),
                object_type="app_user",
                object_id=user_id,
            )
            if not forced:
                notices.add_credential_change(session, user_id=user_id, kind="password_changed")
        self._sessions.revoke_all_except(user_id, keep_public_id)

    # ------------------------------------------------------------------ administration

    def list_users(self, by: Actor) -> list[UserView]:
        require_admin(by)
        with self._factory() as session:
            rows = session.scalars(select(m.AppUser).order_by(m.AppUser.id))
            return [_view(u) for u in rows]

    def get_user(self, by: Actor, user_id: int) -> UserView:
        require_admin(by)
        with self._factory() as session:
            user = session.get(m.AppUser, user_id)
            if user is None:
                raise AuthError("E_USER_NOT_FOUND")
            return _view(user)

    def create_user(
        self, by: Actor, username: str, role: Role = Role.GUEST, locale: str = "es"
    ) -> tuple[int, str]:
        """New user with a random initial password (shown once; 72 h; change at first login)."""
        require_admin(by)
        norm = check_username(username)
        loc = _locale(locale)
        initial = secrets.token_urlsafe(12)
        digest = self._hasher.hash(initial)
        now = self._clock()
        with acting_as(by), self._factory.begin() as session:
            if (session.scalar(select(func.count()).select_from(m.AppUser)) or 0) >= MAX_USERS:
                raise AuthError("E_USERS_LIMIT")
            if session.scalar(select(m.AppUser.id).where(m.AppUser.username == norm)):
                raise AuthError("E_USER_EXISTS")
            user = m.AppUser(
                username=norm,
                password_hash=digest,
                initial_password_expires_at=_fmt(now + INITIAL_PASSWORD_TTL),
                role=role,
                locale=loc,
                must_change_password=True,
                password_changed_at=_fmt(now),
            )
            session.add(user)
            session.flush()
            if role is not Role.GUEST:
                audit(
                    session,
                    AuditAction.ROLE_CHANGE,
                    by,
                    object_type="app_user",
                    object_id=user.id,
                    detail={"from": Role.GUEST.value, "to": role.value},
                )
            if role is Role.ADMIN:
                self._notify_promotion(session, by, user)
            return user.id, initial

    def set_role(self, by: Actor, target_id: int, role: Role) -> None:
        """Change a level: nobody changes their own; there is always at least one admin."""
        require_admin(by)
        if by.id == str(target_id):
            raise AuthError("E_SELF_ROLE_CHANGE")
        with acting_as(by), self._factory.begin() as session:
            user = session.get(m.AppUser, target_id)
            if user is None:
                raise AuthError("E_USER_NOT_FOUND")
            previous = user.role
            if previous is role:
                return
            user.role = role
            session.flush()
            self._require_admin_left(session)
            audit(
                session,
                AuditAction.ROLE_CHANGE,
                by,
                object_type="app_user",
                object_id=target_id,
                detail={"from": previous.value, "to": role.value},
            )
            if role is Role.ADMIN:
                self._notify_promotion(session, by, user)

    def _notify_promotion(self, session: Session, by: Actor, target: m.AppUser) -> None:
        promoter = session.get(m.AppUser, int(by.id)) if by.id is not None else None
        notices.add_promotion(
            session,
            kind="user",
            target_id=target.id,
            target_label=target.username,
            by_id=int(by.id) if by.id is not None else 0,
            by_label=None if promoter is None else promoter.username,
        )

    def take_credential_changes(self, user_id: int) -> list[dict[str, str]]:
        with self._factory.begin() as session:
            return notices.take_credential_changes(session, user_id=user_id)

    def pending_notices(self, by: Actor) -> list[dict[str, Any]]:
        require_admin(by)
        with self._factory() as session:
            return notices.pending_for(session, kind="user", admin_id=int(by.id or 0))

    def dismiss_notice(self, by: Actor, notice_id: int) -> bool:
        require_admin(by)
        with self._factory.begin() as session:
            return notices.dismiss(
                session, kind="user", admin_id=int(by.id or 0), notice_id=notice_id
            )

    def set_disabled(self, by: Actor, target_id: int, disabled: bool) -> None:
        require_admin(by)
        if by.id == str(target_id):
            raise AuthError("E_SELF_ROLE_CHANGE")
        with acting_as(by), self._factory.begin() as session:
            user = session.get(m.AppUser, target_id)
            if user is None:
                raise AuthError("E_USER_NOT_FOUND")
            user.disabled = disabled
            session.flush()
            self._require_admin_left(session)
            audit(
                session,
                AuditAction.USER_DISABLE,
                by,
                object_type="app_user",
                object_id=target_id,
                detail={"disabled": disabled},
            )
        if disabled:
            self._sessions.revoke_all_except(target_id, None)

    def reset_password(self, by: Actor, target_id: int) -> str:
        require_admin(by)
        return self._reset(by, target_id)

    def reset_password_by_name(self, username: str, *, enable: bool = False) -> str:
        """Container CLI (SPEC decision 22): same as an administrator's reset, actor ``system``.

        A disabled user is refused (``E_USER_DISABLED``) unless ``enable`` is set: then the user
        is enabled first (audited as ``user.disable`` with ``disabled: false``) and reset."""
        norm = check_username(username)
        system = Actor("system", None, Role.ADMIN)
        with self._factory() as session:
            row = session.execute(
                select(m.AppUser.id, m.AppUser.disabled).where(m.AppUser.username == norm)
            ).one_or_none()
        if row is None:
            raise AuthError("E_USER_NOT_FOUND")
        target, disabled = int(row[0]), bool(row[1])
        if disabled:
            if not enable:
                raise AuthError("E_USER_DISABLED")
            with acting_as(system), self._factory.begin() as session:
                user = session.get(m.AppUser, target)
                if user is None:
                    raise AuthError("E_USER_NOT_FOUND")
                user.disabled = False
                audit(
                    session,
                    AuditAction.USER_DISABLE,
                    system,
                    object_type="app_user",
                    object_id=target,
                    detail={"disabled": False, "via": "cli"},
                )
        return self._reset(system, target, via="cli")

    def _reset(self, by: Actor, target_id: int, *, via: str | None = None) -> str:
        initial = secrets.token_urlsafe(12)
        digest = self._hasher.hash(initial)
        now = self._clock()
        with acting_as(by), self._factory.begin() as session:
            user = session.get(m.AppUser, target_id)
            if user is None:
                raise AuthError("E_USER_NOT_FOUND")
            user.password_hash = digest
            user.must_change_password = True
            user.initial_password_expires_at = _fmt(now + INITIAL_PASSWORD_TTL)
            user.password_changed_at = _fmt(now)
            user.failed_logins = 0
            user.next_attempt_at = None
            user.slow_failures = 0
            user.last_failed_at = None
            audit(
                session,
                AuditAction.PASSWORD_RESET,
                by,
                object_type="app_user",
                object_id=target_id,
                detail=None if via is None else {"via": via},
            )
            notices.add_credential_change(session, user_id=target_id, kind="password_reset")
        self._sessions.revoke_all_except(target_id, None)
        return initial

    @staticmethod
    def _require_admin_left(session: Session) -> None:
        count = session.scalar(
            select(func.count())
            .select_from(m.AppUser)
            .where(m.AppUser.role == Role.ADMIN, m.AppUser.disabled.is_(False))
        )
        if not count:
            raise AuthError("E_LAST_ADMIN")  # the transaction is rolled back by the raise


def _view(u: m.AppUser) -> UserView:
    return UserView(
        u.id,
        u.username,
        u.role,
        u.locale.value,
        u.disabled,
        u.must_change_password,
        u.last_login_at,
    )


def _locale(value: str) -> Locale:
    try:
        return Locale(value)
    except ValueError:
        raise AuthError("E_LOCALE") from None
