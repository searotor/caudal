"""One-time token of the first administrator (SPEC 4.2, AUT-S2).

128 random bits, written to the container log (or given in ``CAUDAL_SETUP_TOKEN``), valid 24 h;
only its SHA-256 is stored (``setting.setup_token_sha256`` and ``setup_token_expires_at``).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import secrets
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Final

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.db import models as m
from app.logging import log_event, log_for_operator

_log = logging.getLogger("caudal.setup")
TOKEN_TTL: Final = timedelta(hours=24)
_ENV_TOKEN_RE: Final = re.compile(r"[A-Za-z0-9]{24,128}")
_KEY_HASH: Final = "setup_token_sha256"
_KEY_EXPIRES: Final = "setup_token_expires_at"


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _put(session: Session, key: str, value: str) -> None:
    text = json.dumps(value)
    row = session.get(m.Setting, key)
    if row is None:
        session.add(m.Setting(key=key, value=text))
    else:
        row.value = text


def _get(session: Session, key: str) -> str | None:
    row = session.get(m.Setting, key)
    if row is None:
        return None
    value = json.loads(row.value)
    return value if isinstance(value, str) else None


class SetupToken:
    def __init__(
        self,
        factory: sessionmaker[Session],
        *,
        env_token: str | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._factory = factory
        self._env = env_token if env_token and _ENV_TOKEN_RE.fullmatch(env_token) else None
        self._clock = clock or (lambda: datetime.now(UTC))

    def has_users(self) -> bool:
        with self._factory() as session:
            return bool(session.scalar(select(func.count()).select_from(m.AppUser)))

    def ensure(self) -> str | None:
        """Create (and log) a token if there are no users and none valid exists."""
        now = self._clock()
        with self._factory.begin() as session:
            if session.scalar(select(func.count()).select_from(m.AppUser)):
                return None
            # Every start without users issues a new token and logs it: the old one is not
            # recoverable (only its hash is stored), so it is replaced, not kept.
            token = self._env or secrets.token_hex(16)
            digest = _digest(token)
            # The token of the environment is the same on every start: its 24 h run from the
            # first time it was stored and are not renewed by restarts (F5-B13). A random token
            # is new each time, so it gets a new expiry.
            keep = self._env is not None and _get(session, _KEY_HASH) == digest
            if not keep:
                _put(session, _KEY_HASH, digest)
                _put(session, _KEY_EXPIRES, (now + TOKEN_TTL).isoformat())
        if self._env is None:
            log_for_operator(_log, logging.WARNING, "SETUP_TOKEN", setup_token=token)
        else:
            log_event(_log, logging.WARNING, "SETUP_TOKEN_FROM_ENV")
        return token

    def check(self, session: Session, token: str) -> bool:
        """True if ``token`` is the stored, unexpired token (constant-time comparison)."""
        stored = _get(session, _KEY_HASH)
        expires = _get(session, _KEY_EXPIRES)
        if stored is None or expires is None or len(token) > 128:
            return False
        if datetime.fromisoformat(expires) <= self._clock():
            return False
        return hmac.compare_digest(stored, _digest(token))

    @staticmethod
    def consume(session: Session) -> None:
        for key in (_KEY_HASH, _KEY_EXPIRES):
            row = session.get(m.Setting, key)
            if row is not None:
                session.delete(row)
