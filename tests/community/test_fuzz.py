"""Hostile bytes into the three readers of the download (COM-D2, COM-D7): they only ever answer
with their own refusal."""

from __future__ import annotations

import contextlib
import json
from pathlib import Path
from typing import Any

from hypothesis import given, settings
from hypothesis import strategies as st

from app.community.cache import CACHE_DIR, CACHE_FILE, CachedCatalog, CatalogCache
from app.community.index import IndexInvalid, parse_index
from app.community.validate import EntryRejected, validate_entry
from tests.community.fake import META_C, PROFILE_C, REF_C

FUZZ = settings(max_examples=200, deadline=None)

_JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats() | st.text(max_size=20),
    lambda inner: (
        st.lists(inner, max_size=4)
        | st.dictionaries(
            st.sampled_from(["version", "profiles", "entries", "last", "ref", "profile", "meta",
                             "profile_sha256", "profile_size", "x"]),
            inner,
            max_size=6,
        )
    ),
    max_leaves=20,
)  # fmt: skip
_BYTES = st.one_of(st.binary(max_size=600), _JSON.map(lambda v: json.dumps(v).encode()))


def _mutated(valid: str) -> st.SearchStrategy[bytes]:
    """A valid file with one slice replaced, or anything at all."""

    def splice(at: int, drop: int, insert: str) -> bytes:
        return (valid[:at] + insert + valid[at + drop :]).encode("utf-8", "surrogatepass")

    return st.one_of(
        st.binary(max_size=600),
        st.builds(splice, st.integers(0, len(valid)), st.integers(0, 40), st.text(max_size=30)),
    )


@given(data=_BYTES)
@FUZZ
def test_parse_index(data: bytes) -> None:
    with contextlib.suppress(IndexInvalid):
        parse_index(data)


@given(profile=_mutated(PROFILE_C), meta=_mutated(META_C))
@FUZZ
def test_validate_entry(profile: bytes, meta: bytes) -> None:
    with contextlib.suppress(EntryRejected):
        assert validate_entry(REF_C, profile, meta).entry.ref == REF_C


@given(data=_BYTES)
@FUZZ
def test_cache_read(data: bytes, tmp_path_factory: Any) -> None:
    folder: Path = tmp_path_factory.getbasetemp() / "fuzz-cache"
    (folder / CACHE_DIR).mkdir(parents=True, exist_ok=True)
    (folder / CACHE_DIR / CACHE_FILE).write_bytes(data)
    found = CatalogCache(folder).read()
    assert found is None or isinstance(found, CachedCatalog)
