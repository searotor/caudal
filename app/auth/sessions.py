"""Server-side sessions of the standalone mode (SPEC 4.2, 8.6; THREAT_MODEL AUT-S4).

The cookie carries a 256-bit random token; only its SHA-256 is stored. A session expires after
30 minutes without activity and after 12 hours in absolute terms. The token is replaced on login
and on re-authentication; the session is shown in the UI by its ``public_id`` only.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final, cast

from sqlalchemy import CursorResult, delete, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.core.types import ROLE_RANK, Actor, Role
from app.db import models as m
from app.db.audit import AuditAction
from app.db.models import ActorKind, AuditLog, AuditOutcome

IDLE_TTL: Final = timedelta(minutes=30)
ABSOLUTE_TTL: Final = timedelta(hours=12)
REAUTH_WINDOW: Final = timedelta(minutes=5)
TOUCH_EVERY: Final = timedelta(seconds=60)  # `last_seen_at` is written at most once a minute
_UA_FAMILIES: Final = (
    ("Edg", "edge"),
    ("OPR", "opera"),
    ("Firefox", "firefox"),
    ("Chrome", "chrome"),
    ("Safari", "safari"),
)


def _fmt(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _parse(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=UTC)


def ua_family(user_agent: str | None) -> str | None:
    """Only the browser family is stored (never the full User-Agent)."""
    if not user_agent:
        return None
    for marker, family in _UA_FAMILIES:
        if re.search(rf"\b{marker}", user_agent[:300]):
            return family
    return "other"


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("ascii", "ignore")).hexdigest()


@dataclass(frozen=True)
class SessionInfo:
    public_id: str
    user_id: int
    created_at: datetime
    last_seen_at: datetime
    reauth_at: datetime | None
    user_agent_family: str | None

    def reauthenticated(self, now: datetime) -> bool:
        return self.reauth_at is not None and now - self.reauth_at <= REAUTH_WINDOW


@dataclass(frozen=True)
class LoadedSession:
    info: SessionInfo
    username: str
    role: Role
    locale: str
    must_change_password: bool


class SessionStore:
    def __init__(
        self, factory: sessionmaker[Session], *, clock: Callable[[], datetime] | None = None
    ) -> None:
        self._factory = factory
        self._clock = clock or (lambda: datetime.now(UTC))

    def _utcnow(self) -> datetime:
        return self._clock()

    def now(self) -> datetime:
        return self._clock()

    def create(
        self, user_id: int, user_agent_family: str | None, *, reauthenticated: bool = True
    ) -> tuple[str, SessionInfo]:
        token = secrets.token_urlsafe(32)
        now = self._utcnow()
        public_id = secrets.token_hex(16)
        with self._factory.begin() as session:
            session.add(
                m.UserSession(
                    token_sha256=token_hash(token),
                    public_id=public_id,
                    user_id=user_id,
                    created_at=_fmt(now),
                    last_seen_at=_fmt(now),
                    reauth_at=_fmt(now) if reauthenticated else None,
                    idle_expires_at=_fmt(now + IDLE_TTL),
                    absolute_expires_at=_fmt(now + ABSOLUTE_TTL),
                    user_agent_family=user_agent_family,
                )
            )
        return token, SessionInfo(
            public_id, user_id, now, now, now if reauthenticated else None, user_agent_family
        )

    def get(self, token: str) -> LoadedSession | None:
        """The live session of ``token`` (with its user's current level), or None."""
        if not 20 <= len(token) <= 100:
            return None
        now = self._utcnow()
        digest = token_hash(token)
        with self._factory() as session:
            row = session.execute(
                select(m.UserSession, m.AppUser)
                .join(m.AppUser, m.AppUser.id == m.UserSession.user_id)
                .where(m.UserSession.token_sha256 == digest)
            ).one_or_none()
            if row is None:
                return None
            us, user = row
            if user.disabled:
                return None
            if now >= _parse(us.idle_expires_at) or now >= _parse(us.absolute_expires_at):
                expired = True
            else:
                expired = False
            last_seen = _parse(us.last_seen_at)
            info = SessionInfo(
                us.public_id,
                us.user_id,
                _parse(us.created_at),
                last_seen,
                None if us.reauth_at is None else _parse(us.reauth_at),
                us.user_agent_family,
            )
            loaded = LoadedSession(
                info, user.username, user.role, user.locale.value, user.must_change_password
            )
            needs_touch = now - last_seen >= TOUCH_EVERY
        if expired:
            self._delete(digest)
            return None
        if needs_touch:
            self._touch(digest, now)
        return loaded

    def _touch(self, digest: str, now: datetime) -> None:
        with self._factory.begin() as session:
            row = session.get(m.UserSession, digest)
            if row is None:
                return
            idle = min(now + IDLE_TTL, _parse(row.absolute_expires_at))
            session.execute(
                update(m.UserSession)
                .where(m.UserSession.token_sha256 == digest)
                .values(last_seen_at=_fmt(now), idle_expires_at=_fmt(idle))
            )

    def _delete(self, digest: str) -> None:
        with self._factory.begin() as session:
            session.execute(delete(m.UserSession).where(m.UserSession.token_sha256 == digest))

    def mark_reauth_and_rotate(self, token: str) -> str | None:
        """Record the re-authentication and replace the token (same ``public_id``)."""
        old = token_hash(token)
        new_token = secrets.token_urlsafe(32)
        now = self._utcnow()
        with self._factory.begin() as session:
            row = session.get(m.UserSession, old)
            if row is None:
                return None
            session.execute(
                update(m.UserSession)
                .where(m.UserSession.token_sha256 == old)
                .values(
                    token_sha256=token_hash(new_token),
                    reauth_at=_fmt(now),
                    last_seen_at=_fmt(now),
                )
            )
        return new_token

    def logout(self, token: str) -> None:
        self._delete(token_hash(token))

    def list_for_user(self, user_id: int) -> list[SessionInfo]:
        now = _fmt(self._utcnow())
        with self._factory() as session:
            rows = session.scalars(
                select(m.UserSession)
                .where(
                    m.UserSession.user_id == user_id,
                    m.UserSession.idle_expires_at > now,
                    m.UserSession.absolute_expires_at > now,
                )
                .order_by(m.UserSession.created_at)
            )
            return [
                SessionInfo(
                    r.public_id,
                    r.user_id,
                    _parse(r.created_at),
                    _parse(r.last_seen_at),
                    None if r.reauth_at is None else _parse(r.reauth_at),
                    r.user_agent_family,
                )
                for r in rows
            ]

    def revoke(self, public_id: str, by: Actor, *, own_user_id: int | None = None) -> bool:
        """Close a session by its ``public_id``: your own, or any one if ``by`` is admin."""
        if not re.fullmatch(r"[0-9a-f]{32}", public_id):
            return False
        with self._factory.begin() as session:
            row = session.scalar(select(m.UserSession).where(m.UserSession.public_id == public_id))
            if row is None:
                return False
            if ROLE_RANK[by.role] < ROLE_RANK[Role.ADMIN] and row.user_id != own_user_id:
                return False
            session.delete(row)
            session.flush()
            session.add(
                AuditLog(
                    at=_fmt(self._utcnow()),
                    actor_kind=ActorKind(by.kind),
                    actor_id=by.id,
                    action=AuditAction.SESSION_REVOKE.value,
                    object_type="app_user",
                    object_id=row.user_id,
                    outcome=AuditOutcome.OK,
                    detail=None,
                )
            )
        return True

    def revoke_all_except(self, user_id: int, keep_public_id: str | None) -> int:
        with self._factory.begin() as session:
            stmt = delete(m.UserSession).where(m.UserSession.user_id == user_id)
            if keep_public_id is not None:
                stmt = stmt.where(m.UserSession.public_id != keep_public_id)
            return int(cast("CursorResult[Any]", session.execute(stmt)).rowcount or 0)

    def revoke_all(self) -> int:
        """Close every session of every user (operator CLI)."""
        with self._factory.begin() as session:
            return int(
                cast("CursorResult[Any]", session.execute(delete(m.UserSession))).rowcount or 0
            )

    def purge_expired(self) -> int:
        now = _fmt(self._utcnow())
        with self._factory.begin() as session:
            result = session.execute(
                delete(m.UserSession).where(
                    (m.UserSession.absolute_expires_at <= now)
                    | (m.UserSession.idle_expires_at <= now)
                )
            )
            return int(cast("CursorResult[Any]", result).rowcount or 0)
