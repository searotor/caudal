"""``profiles/community/index.json``: what the catalog holds, with the SHA-256 of every file.

The repository generates it (``scripts/build_community_index.py``) and the application parses it
strictly: any deviation rejects the whole index. The hashes are **not** a signature: they come
from the same source as the files and only detect a truncated, stale or mixed-up download.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.imports.catalog import MAX_META_BYTES, MAX_PROFILE_BYTES, valid_ref
from app.imports.catalog_ci import discover

INDEX_NAME: Final = "index.json"
PROFILE_NAME: Final = "profile.yaml"
META_NAME: Final = "meta.yaml"
MAX_INDEX_BYTES: Final = 256 * 1024
MAX_ENTRIES: Final = 500
MAX_TOTAL_BYTES: Final = 16 * 1024 * 1024

_SHA_PATTERN: Final = r"^[0-9a-f]{64}$"


class IndexInvalid(ValueError):
    """The index is not exactly what the generator writes. No values in the message."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, hide_input_in_errors=True)


class IndexEntry(_Strict):
    ref: str = Field(max_length=120)
    profile_sha256: str = Field(pattern=_SHA_PATTERN)
    profile_size: int = Field(ge=1, le=MAX_PROFILE_BYTES)
    meta_sha256: str = Field(pattern=_SHA_PATTERN)
    meta_size: int = Field(ge=1, le=MAX_META_BYTES)

    @field_validator("ref")
    @classmethod
    def _ref(cls, value: str) -> str:
        if not valid_ref(value):
            raise ValueError("ref")
        return value


class CatalogIndex(_Strict):
    version: Literal[1]
    profiles: list[IndexEntry] = Field(max_length=MAX_ENTRIES)


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def strict_json(data: bytes) -> Any:
    """UTF-8 JSON without duplicate keys, floats or constants; :class:`IndexInvalid` otherwise."""

    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        out = dict(items)
        if len(out) != len(items):
            raise ValueError("duplicate key")
        return out

    def refuse(_: str) -> Any:
        raise ValueError("number")

    try:
        return json.loads(
            data.decode("utf-8"),
            object_pairs_hook=pairs,
            parse_float=refuse,
            parse_constant=refuse,
        )
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise IndexInvalid("json") from None


def parse_index(data: bytes) -> CatalogIndex:
    if len(data) > MAX_INDEX_BYTES:
        raise IndexInvalid("size")
    try:
        index = CatalogIndex.model_validate(strict_json(data))
    except ValidationError:
        raise IndexInvalid("schema") from None
    refs = [e.ref for e in index.profiles]
    if len(set(refs)) != len(refs):
        raise IndexInvalid("duplicate ref")
    if sum(e.profile_size + e.meta_size for e in index.profiles) > MAX_TOTAL_BYTES:
        raise IndexInvalid("total size")
    return index


def build_index(root: Path) -> str:
    """The text of ``index.json`` for the catalog at ``root`` (deterministic).

    Raises :class:`IndexInvalid` if a folder lacks a file or the result would not parse.
    """
    leaves, _findings = discover(root)  # structure problems are reported by the catalog check
    entries = []
    for ref, folder in sorted(leaves):
        files = {}
        for name in (PROFILE_NAME, META_NAME):
            path = folder / name
            if path.is_symlink() or not path.is_file():
                raise IndexInvalid("missing file")
            files[name] = path.read_bytes()
        entries.append(
            {
                "ref": ref,
                "profile_sha256": sha256_hex(files[PROFILE_NAME]),
                "profile_size": len(files[PROFILE_NAME]),
                "meta_sha256": sha256_hex(files[META_NAME]),
                "meta_size": len(files[META_NAME]),
            }
        )
    text = json.dumps({"version": 1, "profiles": entries}, indent=2, sort_keys=True) + "\n"
    parse_index(text.encode("utf-8"))
    return text


def index_is_current(root: Path) -> bool:
    """True if the committed ``index.json`` is byte for byte what :func:`build_index` writes."""
    path = root / INDEX_NAME
    try:
        if path.is_symlink() or not path.is_file():
            return False
        return path.read_bytes() == build_index(root).encode("utf-8")
    except (OSError, IndexInvalid):
        return False
