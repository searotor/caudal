"""Password hashing and policy (SPEC 4.2, 8.6; THREAT_MODEL AUT-S1, AUT-S3, AUT-I1).

``argon2id(HMAC-SHA256(pepper.key, password))``. The pepper is a 32-byte file next to the
database, so a stolen copy of the database alone cannot be attacked offline.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import threading
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from itertools import pairwise

from argon2 import PasswordHasher as _Argon2
from argon2 import Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

MIN_LENGTH = 12
MAX_LENGTH = 128
# At most this many argon2 operations at once (each reserves 64 MiB) and how long a request
# waits for a free slot before it is answered with 503 E_LOGIN_BUSY (F5-M1).
MAX_CONCURRENT_HASHES = 2
BUSY_WAIT_SECONDS = 2.0

# Local list (no external lookup). Only entries that reach the minimum length matter.
_COMMON = frozenset(
    {
        "password1234",
        "password12345",
        "passw0rd1234",
        "1234567890123",
        "123456789012",
        "1234567890ab",
        "qwertyuiop12",
        "qwertyuiopas",
        "qwertyuiop123",
        "asdfghjkl123",
        "iloveyou1234",
        "letmein12345",
        "welcome12345",
        "changeme1234",
        "administrator",
        "adminadmin12",
        "adminadmin123",
        "passwordpassword",
        "contrasena1234",
        "contrasena12345",
        "contraseña1234",
        "contraseña12345",
        "micontrasena",
        "micontraseña",
        "bienvenido123",
        "caudal123456",
        "caudalcaudal",
        "homeassistant",
        "home-assistant",
        "correcthorsebatterystaple",
        "trustno1trustno1",
        "abcdefghijkl",
        "abcdefghijklm",
        "abcd12345678",
        "000000000000",
        "111111111111",
        "aaaaaaaaaaaa",
        "123123123123",
        "121212121212",
        "112233445566",
        "654321654321",
        "987654321098",
        "monkey123456",
        "dragon123456",
        "football1234",
        "baseball1234",
        "superman1234",
        "mastermaster",
        "princess1234",
        "sunshine1234",
        "shadow123456",
        "michael12345",
        "charlie12345",
        "jennifer1234",
        "hunter123456",
        "ashley123456",
        "default12345",
        "testtest1234",
        "usuario12345",
        "usuariousuario",
        "contrasenacontrasena",
    }
)


class PasswordPolicyError(ValueError):
    """The password is refused; ``code`` is closed and never carries the password."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class HasherBusyError(Exception):
    """No argon2 slot became free in time: the caller answers 503 and the client retries."""

    code = "E_LOGIN_BUSY"
    retry_after = 1

    def __init__(self) -> None:
        super().__init__(self.code)


def _sequential_run(text: str) -> int:
    """The longest run of characters whose code points go up or down by exactly one."""
    best = run = 1
    direction = 0
    for prev, cur in pairwise(text):
        step = ord(cur) - ord(prev)
        if step in (1, -1) and (direction in (0, step)):
            run += 1
            direction = step
        elif step in (1, -1):
            run, direction = 2, step
        else:
            run, direction = 1, 0
        best = max(best, run)
    return best


def _is_repetition(text: str) -> bool:
    """The whole password is one short block repeated (``abcabcabcabc``)."""
    n = len(text)
    return any(n % size == 0 and text == text[:size] * (n // size) for size in range(1, n // 2 + 1))


_KEYBOARD_ROWS = ("qwertyuiop", "asdfghjkl", "zxcvbnm", "1234567890", "qazwsxedcrfv")


def _too_predictable(folded: str) -> bool:
    letters = "".join(c for c in folded if not c.isspace())
    if _is_repetition(letters):
        return True
    if _sequential_run(letters) * 2 >= len(letters) and _sequential_run(letters) >= 6:
        return True
    rows = _KEYBOARD_ROWS + tuple(r[::-1] for r in _KEYBOARD_ROWS)
    return any(
        len(piece) * 2 >= len(letters)
        for row in rows
        for piece in [_longest_common_run(letters, row)]
        if len(piece) >= 6
    )


def _longest_common_run(text: str, row: str) -> str:
    best = ""
    for size in range(6, len(row) + 1):
        for start in range(len(row) - size + 1):
            if row[start : start + size] in text:
                best = row[start : start + size]
    return best


def _similar_to_username(folded: str, username: str) -> bool:
    user = unicodedata.normalize("NFKC", username).casefold()
    if not user:
        return False
    stripped = "".join(c for c in folded if c.isalpha())
    if folded == user or stripped == user or folded[::-1] == user:
        return True
    # the user name inside the password with little else around it (``alice-2024-a``)
    return len(user) >= 4 and user in folded and len(folded) - len(user) < MIN_LENGTH


def check_policy(password: str, username: str | None = None) -> None:
    """Length 12..128 characters, Unicode, no composition rules; not common, not the username."""
    if not isinstance(password, str):
        raise PasswordPolicyError("E_PASSWORD_TYPE")
    n = len(unicodedata.normalize("NFKC", password))
    if n < MIN_LENGTH:
        raise PasswordPolicyError("E_PASSWORD_SHORT")
    if n > MAX_LENGTH:
        raise PasswordPolicyError("E_PASSWORD_LONG")
    folded = unicodedata.normalize("NFKC", password).casefold()
    if folded in _COMMON or len(set(folded)) <= 2:
        raise PasswordPolicyError("E_PASSWORD_COMMON")
    if username is not None and _similar_to_username(folded, username):
        raise PasswordPolicyError("E_PASSWORD_COMMON")
    if _too_predictable(folded):
        raise PasswordPolicyError("E_PASSWORD_COMMON")


class Argon2PasswordHasher:
    """RFC 9106 option 2 (t=3, m=64 MiB, p=4) over the peppered password."""

    def __init__(
        self,
        pepper: bytes,
        *,
        time_cost: int = 3,
        memory_cost: int = 65536,
        parallelism: int = 4,
    ) -> None:
        if len(pepper) < 16:
            raise ValueError("pepper too short")
        self._pepper = pepper
        self._argon = _Argon2(
            time_cost=time_cost,
            memory_cost=memory_cost,
            parallelism=parallelism,
            type=Type.ID,
        )
        self._slots = threading.BoundedSemaphore(MAX_CONCURRENT_HASHES)
        # A hash of a random value, so verifying an unknown user costs the same (AUT-I1).
        self._dummy = self._argon.hash(self._prepare(base64.b64encode(pepper).decode()))

    def _prepare(self, password: str) -> str:
        mac = hmac.new(self._pepper, password.encode("utf-8"), hashlib.sha256).digest()
        return base64.b64encode(mac).decode("ascii")

    @contextmanager
    def slot(self) -> Iterator[None]:
        """One of the places for argon2, also for the key of a copy (app/backup)."""
        if not self._slots.acquire(timeout=BUSY_WAIT_SECONDS):
            raise HasherBusyError
        try:
            yield
        finally:
            self._slots.release()

    def hash(self, password: str) -> str:
        with self.slot():
            return self._argon.hash(self._prepare(password))

    def verify(self, stored: str, password: str) -> bool:
        with self.slot():
            try:
                return bool(self._argon.verify(stored, self._prepare(password)))
            except (VerifyMismatchError, VerificationError, InvalidHashError):
                return False

    def verify_dummy(self, password: str) -> None:
        """Spend the time of a real verification (unknown user)."""
        self.verify(self._dummy, password)

    def needs_rehash(self, stored: str) -> bool:
        return self._argon.check_needs_rehash(stored)
