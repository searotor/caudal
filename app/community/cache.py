"""The downloaded catalog on disk: one file, ``<data>/catalog-cache/catalog.json``.

One file and not a tree, so that no name received from the network is ever part of a path, and a
replacement is one atomic ``os.replace``. Directory 0700, file 0600, symlinks refused. What is
read back is validated again exactly as a download (a tampered or old file changes nothing).
"""

from __future__ import annotations

import json
import os
import secrets
import stat
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.community.index import MAX_ENTRIES, IndexInvalid, strict_json

CACHE_DIR: Final = "catalog-cache"
CACHE_FILE: Final = "catalog.json"
_TEMP_PREFIX: Final = ".catalog."
MAX_CACHE_BYTES: Final = 48 * 1024 * 1024


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, hide_input_in_errors=True)


class CachedEntry(_Strict):
    ref: str = Field(max_length=120)
    profile: str = Field(max_length=65_536)
    meta: str = Field(max_length=4_096)


class LastCheck(_Strict):
    checked_at: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:.]{8,15}Z$")
    new: int = Field(ge=0, le=MAX_ENTRIES)
    updated: int = Field(ge=0, le=MAX_ENTRIES)
    rejected: int = Field(ge=0, le=MAX_ENTRIES)


class CachedCatalog(_Strict):
    version: int = Field(ge=1, le=1)
    last: LastCheck
    entries: list[CachedEntry] = Field(max_length=MAX_ENTRIES)


@dataclass(frozen=True, slots=True)
class CatalogCache:
    data_dir: Path

    @property
    def folder(self) -> Path:
        return self.data_dir / CACHE_DIR

    def read(self) -> CachedCatalog | None:
        """The cache, or ``None`` if there is none or it is not exactly what was written."""
        if self.folder.is_symlink():
            return None
        try:
            fd = os.open(self.folder / CACHE_FILE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except OSError:
            return None
        try:
            with os.fdopen(fd, "rb") as handle:
                if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                    return None
                data = handle.read(MAX_CACHE_BYTES + 1)
            if len(data) > MAX_CACHE_BYTES:
                return None
            return CachedCatalog.model_validate(strict_json(data))
        except (OSError, IndexInvalid, ValidationError):
            return None

    def write(self, catalog: Mapping[str, object]) -> None:
        """Replace the cache atomically. Raises ``OSError``; the old file stays on failure."""
        CachedCatalog.model_validate(catalog)
        data = json.dumps(catalog, ensure_ascii=False, sort_keys=True).encode("utf-8")
        if len(data) > MAX_CACHE_BYTES:
            raise OSError("cache too large")
        self._prepare_folder()
        temp = self.folder / f"{_TEMP_PREFIX}{secrets.token_hex(8)}"
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(fd, "wb") as handle:
                os.fchmod(handle.fileno(), 0o600)
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            temp.replace(self.folder / CACHE_FILE)
        finally:
            temp.unlink(missing_ok=True)

    def clear(self) -> None:
        """Remove the cache (and leftovers of an interrupted write). Raises ``OSError``."""
        if self.folder.is_symlink():
            raise OSError("cache folder is a link")
        if not self.folder.is_dir():
            return
        for path in (self.folder / CACHE_FILE, *self.folder.glob(f"{_TEMP_PREFIX}*")):
            path.unlink(missing_ok=True)

    def _prepare_folder(self) -> None:
        if self.folder.is_symlink():
            raise OSError("cache folder is a link")
        self.folder.mkdir(mode=0o700, exist_ok=True)
        self.folder.chmod(0o700)
        for path in self.folder.glob(f"{_TEMP_PREFIX}*"):
            path.unlink(missing_ok=True)
