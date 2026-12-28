"""The file with the keys of the price providers, which may be damaged: in an installation, where
it is one more file that somebody can change, and in a copy, where it comes from outside."""

from __future__ import annotations

import os
import stat
from pathlib import Path

from pydantic import ValidationError

from app.backup.format import MAX_PROVIDER_KEYS_BYTES, PROVIDER_KEYS
from app.prices.keys import _KEYED, _File


def usable(raw: bytes) -> bool:
    """The key store of the application would accept it."""
    try:
        return all(provider in _KEYED for provider in _File.model_validate_json(raw).keys)
    except ValidationError:
        return False


def read(root: Path) -> bytes | None:
    """The file in the data directory, whatever its permissions (in the copy it has none); None if
    it cannot be used: a link, something else than a file, too large or damaged.
    ``FileNotFoundError``: there is none."""
    try:
        # O_NONBLOCK: opening a pipe would wait for somebody to write in it
        fd = os.open(root / PROVIDER_KEYS, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        raise
    except OSError:
        return None
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        return None
    with os.fdopen(fd, "rb") as handle:
        try:
            raw = handle.read(MAX_PROVIDER_KEYS_BYTES + 1)
        except OSError:
            return None
    return raw if len(raw) <= MAX_PROVIDER_KEYS_BYTES and usable(raw) else None
