"""User API keys of price providers: `/data/provider_keys.json` (SPEC 4.2, THREAT_MODEL PRE-I2).

Never in the database, exports, logs, `audit_log` (only `provider_secret.set|delete`, without the
value) or HTTP responses. File mode 0600, atomic replacement. In standalone mode a Docker secret
`/run/secrets/caudal_<provider>` takes precedence ("managed outside").

Re-authentication (A+R) for setting or changing a key is enforced by the API layer (phase 5);
this module requires an administrator actor.
"""

from __future__ import annotations

import json
import logging
import os
import re
import stat
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy.orm import Session, sessionmaker

from app.core.types import Actor
from app.db.audit import AuditAction, write_audit
from app.db.datadir import make_private
from app.logging import log_event
from app.prices.registry import PROVIDERS
from app.prices.settings import require_admin
from app.prices.types import ApiKey

FILE_NAME = "provider_keys.json"
FILE_MODE = 0o600
MAX_FILE_BYTES = 64 * 1024
DEFAULT_SECRETS_DIR = Path("/run/secrets")
_KEY_RE = re.compile(r"[\x21-\x7e]{8,128}")
_log = logging.getLogger("caudal.prices")
_KEYED = frozenset(p.id for p in PROVIDERS if p.needs_api_key)


class KeyStoreError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class _Entry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    key: str = Field(repr=False)
    set_at: str

    @field_validator("key")
    @classmethod
    def _key_ok(cls, v: str) -> str:
        if _KEY_RE.fullmatch(v) is None:
            raise ValueError("E_KEY_FORMAT")
        return v

    @field_validator("set_at")
    @classmethod
    def _date_ok(cls, v: str) -> str:
        datetime.fromisoformat(v)  # ValueError: the page of the providers shows it
        return v


class _File(BaseModel):
    model_config = ConfigDict(extra="forbid")
    keys: dict[str, _Entry] = Field(default_factory=dict, repr=False)


def valid_key_text(value: str) -> bool:
    return isinstance(value, str) and _KEY_RE.fullmatch(value) is not None


class FileProviderKeyStore:
    def __init__(
        self,
        data_dir: Path,
        factory: sessionmaker[Session],
        *,
        secrets_dir: Path | None = DEFAULT_SECRETS_DIR,
    ) -> None:
        self._path = data_dir / FILE_NAME
        self._factory = factory
        self._secrets_dir = secrets_dir

    @property
    def path(self) -> Path:
        return self._path

    def _load(self) -> _File:
        if self._path.is_symlink():
            raise KeyStoreError("E_KEYS_SYMLINK")
        try:
            # O_NOFOLLOW and the descriptor: what is checked and repaired is what is read
            fd = os.open(self._path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        except FileNotFoundError:
            return _File()
        except OSError:
            raise KeyStoreError("E_KEYS_INVALID") from None
        if not stat.S_ISREG(os.fstat(fd).st_mode):  # a folder, a pipe...
            os.close(fd)
            raise KeyStoreError("E_KEYS_INVALID")
        with os.fdopen(fd, "rb") as handle:
            try:
                if make_private(fd):
                    log_event(_log, logging.WARNING, "W_KEYS_MODE_FIXED", which="providers")
            except OSError:
                raise KeyStoreError("E_KEYS_MODE") from None
            raw = handle.read(MAX_FILE_BYTES + 1)
        if len(raw) > MAX_FILE_BYTES:
            raise KeyStoreError("E_KEYS_INVALID")
        data: _File | None
        try:
            data = _File.model_validate_json(raw)
        except ValidationError:
            data = None
        # Raised outside `except`: a pydantic error would carry the key in its message.
        if data is None:
            raise KeyStoreError("E_KEYS_INVALID")
        if any(p not in _KEYED for p in data.keys):
            raise KeyStoreError("E_KEYS_INVALID")
        return data

    def _save(self, data: _File) -> None:
        text = json.dumps(
            {"keys": {k: v.model_dump() for k, v in sorted(data.keys.items())}},
            separators=(",", ":"),
        )
        # mkstemp: unique name, O_EXCL, mode 0600, so a temporary file left by a crash never
        # blocks the next save; it is removed if anything fails before the rename.
        fd, name = tempfile.mkstemp(prefix=f".{FILE_NAME}.", suffix=".tmp", dir=self._path.parent)
        tmp = Path(name)
        try:
            try:
                payload = text.encode("utf-8")
                written = 0
                while written < len(payload):
                    written += os.write(fd, payload[written:])
                os.fsync(fd)
            finally:
                os.close(fd)
            tmp.chmod(FILE_MODE)
            tmp.replace(self._path)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        dir_fd = os.open(self._path.parent, os.O_RDONLY)
        try:
            os.fsync(dir_fd)  # the rename itself survives a power cut
        finally:
            os.close(dir_fd)

    def _docker_secret(self, provider: str) -> ApiKey | None:
        if self._secrets_dir is None:
            return None
        path = self._secrets_dir / f"caudal_{provider}"
        try:
            value = path.read_text("utf-8").strip()
        except (FileNotFoundError, NotADirectoryError, PermissionError, IsADirectoryError):
            return None
        return ApiKey(value) if valid_key_text(value) else None

    def managed_outside(self, provider: str) -> bool:
        return self._docker_secret(provider) is not None

    def get(self, provider: str) -> ApiKey | None:
        outside = self._docker_secret(provider)
        if outside is not None:
            return outside
        entry = self._load().keys.get(provider)
        return ApiKey(entry.key) if entry else None

    def is_set(self, provider: str) -> tuple[bool, datetime | None]:
        if self._docker_secret(provider) is not None:
            return True, None
        entry = self._load().keys.get(provider)
        if entry is None:
            return False, None
        return True, datetime.fromisoformat(entry.set_at)

    def set(self, provider: str, key: ApiKey | None, actor: Actor) -> None:
        """Store (or, with None, delete) a key; overwrites without history (PRE-S1)."""
        require_admin(actor)
        if provider not in _KEYED:
            raise KeyStoreError("E_PROVIDER_NO_KEY_NEEDED")
        damaged = False
        try:
            data = self._load()
        except KeyStoreError:  # the way out of a file that cannot be used is a new one
            data, damaged = _File(), True
        if key is None:
            if data.keys.pop(provider, None) is None and not damaged:
                return
            action = AuditAction.PROVIDER_SECRET_DELETE
        else:
            if not valid_key_text(key.reveal()):
                raise KeyStoreError("E_KEY_FORMAT")
            data.keys[provider] = _Entry(
                key=key.reveal(), set_at=datetime.now(UTC).isoformat(timespec="seconds")
            )
            action = AuditAction.PROVIDER_SECRET_SET
        try:
            self._save(data)
        except OSError:  # a folder in its place, no space, a file system that cannot be written
            raise KeyStoreError("E_KEYS_SAVE") from None
        with self._factory.begin() as session:
            write_audit(
                session.connection(),
                action,
                object_type="provider",
                detail={"provider": provider},
                actor=actor,
            )
