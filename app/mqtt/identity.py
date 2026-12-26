"""The random ``install_id`` that names the HA device and the topics (SPEC 11)."""

from __future__ import annotations

import os
import re
import secrets
from pathlib import Path
from typing import Final

_ID_RE = re.compile(r"[0-9a-f]{16}")
FILE_NAME: Final = "install_id"


class InstallIdError(RuntimeError):
    pass


def ensure_install_id(data_root: Path) -> str:
    """Read ``<data>/install_id`` or create it (0600, never overwritten)."""
    path = data_root / FILE_NAME
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags, 0o600)
    except FileExistsError:
        if path.is_symlink() or not path.is_file():
            raise InstallIdError("E_INSTALL_ID_INVALID") from None
        value = path.read_text(encoding="ascii", errors="replace").strip()
        if not _ID_RE.fullmatch(value):
            raise InstallIdError("E_INSTALL_ID_INVALID") from None
        return value
    value = secrets.token_hex(8)
    try:
        os.write(fd, value.encode("ascii"))
    finally:
        os.close(fd)
    return value
