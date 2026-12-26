"""Stateless CSRF tokens (SPEC 4.2, THREAT_MODEL WEB-S1): ``HMAC-SHA256(secret.key, id|exp)``."""

from __future__ import annotations

import hashlib
import hmac
import time
from collections.abc import Callable
from typing import Final

CSRF_TTL_SECONDS: Final = 12 * 3600
ANONYMOUS: Final = "anonymous"  # identity before a session exists (login, setup)


class HmacCsrfTokens:
    def __init__(self, secret: bytes, *, clock: Callable[[], float] = time.time) -> None:
        if len(secret) < 16:
            raise ValueError("secret too short")
        self._secret = secret
        self._clock = clock

    def _mac(self, identity: str, expires: int) -> str:
        msg = f"csrf|{identity}|{expires}".encode()
        return hmac.new(self._secret, msg, hashlib.sha256).hexdigest()

    def issue(self, identity: str) -> str:
        expires = int(self._clock()) + CSRF_TTL_SECONDS
        return f"{expires}.{self._mac(identity, expires)}"

    def verify(self, identity: str, token: str) -> bool:
        head, sep, mac = token.partition(".")
        if not sep or not (head.isascii() and head.isdigit()) or len(head) > 12 or len(mac) != 64:
            return False
        expires = int(head)
        if expires < int(self._clock()):
            return False
        return hmac.compare_digest(self._mac(identity, expires), mac)
