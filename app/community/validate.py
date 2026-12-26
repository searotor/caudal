"""Validation of one downloaded catalog entry, inside Caudal, whatever GitHub's CI said.

The only parser that sees the bytes is the profile loader (a ``SafeLoader`` without anchors,
aliases, tags or duplicate keys, with depth and scalar limits) followed by the strict schema,
which has no field for code, a regular expression, a path or a URL. Nothing is evaluated.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterator, Mapping
from typing import Any, Final

from app.imports.catalog import (
    MAX_META_BYTES,
    MAX_PROFILE_BYTES,
    CatalogItem,
    parse_meta,
    valid_ref,
)
from app.imports.catalog_ci import has_yaml_comment
from app.imports.matching import match_is_specific
from app.imports.personal import scan_personal_data, scan_text
from app.imports.profile import CURRENT_SCHEMA, ImportProfile, load_profile_yaml
from app.imports.types import CatalogEntry, ProfileError

_BAD_CATEGORIES: Final = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"})
_ALLOWED_CONTROLS: Final = frozenset("\t\n\r")
# compatibility characters of ordinary Spanish text, which pass as they are
_PLAIN_COMPAT: Final = str.maketrans("", "", "\u00ba\u00aa\u2026")  # masculine, feminine, ellipsis
_LOOKALIKE_SCRIPTS: Final = frozenset({"CYRILLIC", "GREEK"})


class EntryRejected(ValueError):
    """The entry is not acceptable. The message is a short reason without any value."""


def name_key(name: str) -> str:
    """Comparison key of a profile name: compatibility form, case and spacing folded."""
    return " ".join(unicodedata.normalize("NFKC", name).casefold().split())


def looks_alike(text: str) -> bool:
    """Could ``text`` pass for another one on screen? True if it is not NFKC-stable (full-width,
    mathematical or ligature letters...) or mixes Latin with Cyrillic or Greek letters. A text
    written whole in one of those scripts is allowed."""
    plain = text.translate(_PLAIN_COMPAT)
    if not unicodedata.is_normalized("NFKC", plain):
        return True
    scripts = {unicodedata.name(ch, "").partition(" ")[0] for ch in plain if ch.isalpha()}
    return "LATIN" in scripts and bool(scripts & _LOOKALIKE_SCRIPTS)


def _plain_text(data: bytes) -> str:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise EntryRejected("encoding") from None
    for ch in text:
        if ch not in _ALLOWED_CONTROLS and unicodedata.category(ch) in _BAD_CATEGORIES:
            raise EntryRejected("control characters")
    if has_yaml_comment(text):
        raise EntryRejected("comment")
    if text.lstrip().startswith("%"):  # %TAG, %YAML: the canonical YAML has no directives
        raise EntryRejected("directive")
    return text


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for key, child in value.items():
            yield str(key)
            yield from _strings(child)
    elif isinstance(value, list | tuple):
        for child in value:
            yield from _strings(child)


def validate_entry(ref: str, profile_data: bytes, meta_data: bytes) -> CatalogItem:
    """The catalog item of the two files, or :class:`EntryRejected` (also for any error nobody
    foresaw: hostile input never gets further than a rejection, nor stops the application)."""
    try:
        return _validate(ref, profile_data, meta_data)
    except EntryRejected:
        raise
    except Exception as exc:  # noqa: BLE001 - hostile input: reject, never crash
        raise EntryRejected(type(exc).__name__) from None


def _validate(ref: str, profile_data: bytes, meta_data: bytes) -> CatalogItem:
    if not valid_ref(ref):
        raise EntryRejected("ref")
    if len(profile_data) > MAX_PROFILE_BYTES or len(meta_data) > MAX_META_BYTES:
        raise EntryRejected("size")
    profile_text = _plain_text(profile_data)
    meta_text = _plain_text(meta_data)
    try:
        if load_profile_yaml(profile_text).get("schema") != CURRENT_SCHEMA:
            raise EntryRejected("schema")
        profile = ImportProfile.from_yaml(profile_text)
        meta = parse_meta(meta_text)
    except ProfileError as exc:
        raise EntryRejected(exc.code) from None
    country = ref.split("/", 1)[0]
    if meta.country.lower() != country:
        raise EntryRejected("country")
    if profile.match is None or not match_is_specific(profile):
        raise EntryRejected("match")
    # escapes such as "\u202e" only become characters after parsing
    for value in _strings(profile.model_dump(mode="python", by_alias=True, exclude_none=True)):
        if any(unicodedata.category(ch) in _BAD_CATEGORIES for ch in value):
            raise EntryRejected("control characters")
    # what the catalog page and the profile list show
    shown = (profile.name, profile.description, meta.institution, meta.document)
    if any(looks_alike(t) for t in shown if t):
        raise EntryRejected("lookalike text")
    if scan_personal_data(profile, [], strict=True):
        raise EntryRejected("personal data")
    for key in ("institution", "document"):
        if scan_text(getattr(meta, key), key, strict=True):
            raise EntryRejected("personal data")
    entry = CatalogEntry(
        ref=ref,
        country=country,
        institution=meta.institution,
        document=meta.document,
        kind=profile.kind,
        sha256=profile.sha256(),
        tested_with=meta.tested_with,
    )
    return CatalogItem(entry, profile, meta)
