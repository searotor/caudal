"""The `.caudal` file: what is written is read back, and anything else is refused (5.b, 5.h)."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import struct
from collections.abc import Iterator
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.backup import format as fmt

KEY = bytes(range(32))  # the format does not care where it comes from; argon2 has its own test
HEADER = fmt.Header(fmt.KdfParams(), b"s" * 16)
BLOCK = fmt.BLOCK_BYTES + 16


def sealed(content: bytes) -> bytes:
    return b"".join(fmt.seal(KEY, HEADER, [content]))


def opened(data: bytes, key: bytes = KEY) -> bytes:
    header = fmt.Header.parse(data[: fmt.HEADER_BYTES])
    return b"".join(fmt.unseal(key, header, io.BytesIO(data[fmt.HEADER_BYTES :])))


@pytest.mark.parametrize(
    "size", [0, 1, fmt.BLOCK_BYTES - 1, fmt.BLOCK_BYTES, fmt.BLOCK_BYTES + 1, 2 * fmt.BLOCK_BYTES]
)
def test_what_is_sealed_opens(size: int) -> None:
    content = hashlib.shake_128(b"content").digest(size)
    data = sealed(content)
    assert opened(data) == content
    blocks = max(1, -(-size // fmt.BLOCK_BYTES))
    assert len(data) == fmt.HEADER_BYTES + size + 16 * blocks


def test_the_header_says_nothing_else() -> None:
    """Mark, version, cost and salt: 35 bytes, no date and no name."""
    assert HEADER.pack() == b"CAUDALBK" + struct.pack(">HIIB", 1, 3, 65536, 4) + b"s" * 16
    assert fmt.Header.new().salt != fmt.Header.new().salt


CONTENT = hashlib.shake_128(b"three blocks").digest(2 * fmt.BLOCK_BYTES + 1000)
DATA = sealed(CONTENT)


def _parts() -> tuple[bytes, list[bytes]]:
    body = DATA[fmt.HEADER_BYTES :]
    return DATA[: fmt.HEADER_BYTES], [body[i : i + BLOCK] for i in range(0, len(body), BLOCK)]


@given(st.integers(0, len(DATA) * 8 - 1))
@settings(max_examples=60, deadline=None)
def test_one_changed_bit_is_refused(bit: int) -> None:
    changed = bytearray(DATA)
    changed[bit // 8] ^= 1 << (bit % 8)
    with pytest.raises((fmt.CopyError, fmt.NewerCopyError)):
        opened(bytes(changed))


def test_every_bit_of_the_header_counts() -> None:
    for bit in range(fmt.HEADER_BYTES * 8):
        changed = bytearray(DATA)
        changed[bit // 8] ^= 1 << (bit % 8)
        with pytest.raises((fmt.CopyError, fmt.NewerCopyError)):
            opened(bytes(changed))


def test_blocks_moved_repeated_missing_or_added_are_refused() -> None:
    head, (a, b, c) = _parts()
    for blocks in (
        [b, a, c],
        [a, a, b, c],
        [a, c],
        [b, c],
        [a, b],
        [a],
        [],
        [a, b, c, c],
        [a, b, b],
    ):
        with pytest.raises(fmt.CopyError):
            opened(head + b"".join(blocks))


@given(st.integers(0, len(DATA) - 1))
@settings(max_examples=40, deadline=None)
def test_a_cut_file_is_refused(size: int) -> None:
    with pytest.raises(fmt.CopyError):
        opened(DATA[:size])


def test_something_after_the_end_is_refused() -> None:
    with pytest.raises(fmt.CopyError):
        opened(DATA + b"\x00")


def test_another_key_does_not_open_it() -> None:
    with pytest.raises(fmt.CopyError):
        opened(DATA, key=bytes(32))


def test_no_nonce_is_used_twice() -> None:
    seen = {fmt._nonce(n, last) for n in range(3000) for last in (False, True)}
    assert len(seen) == 6000
    assert all(len(n) == 12 for n in seen)


# ------------------------------------------------------------------------------- the key


def test_the_key_depends_on_the_password_and_the_salt_only() -> None:
    header = fmt.Header.new()
    key = fmt.derive_key("contraseña de la copia", header)
    assert len(key) == 32
    decomposed = "contrasen\u0303a de la copia"  # the same letters, as a Mac may send them
    assert fmt.derive_key(decomposed, header) == key
    assert fmt.derive_key("contraseña de la copiA", header) != key
    assert fmt.derive_key("contraseña de la copia", fmt.Header.new()) != key


@pytest.mark.parametrize(
    ("time_cost", "memory", "lanes"),
    [(3, 2**32 - 1, 4), (3, 128 * 1024 + 1, 4), (2**32 - 1, 65536, 4), (7, 65536, 4),
     (3, 65536, 255), (3, 65536, 0), (0, 65536, 4), (3, 0, 4), (3, 1024, 4)],
)  # fmt: skip
def test_a_header_cannot_ask_for_any_cost(
    time_cost: int, memory: int, lanes: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Refused before anything is computed."""
    monkeypatch.setattr(fmt, "hash_secret_raw", lambda *_a, **_k: pytest.fail("computed"))
    data = fmt._HEADER.pack(fmt.MAGIC, 1, time_cost, memory, lanes, b"s" * 16)
    with pytest.raises(fmt.CopyError):
        fmt.Header.parse(data)


def test_a_later_format_is_told_apart() -> None:
    with pytest.raises(fmt.NewerCopyError):
        fmt.Header.parse(fmt._HEADER.pack(fmt.MAGIC, 2, 3, 65536, 4, b"s" * 16))


@given(st.binary(max_size=80))
@settings(max_examples=300, deadline=None)
def test_fuzz_header(data: bytes) -> None:
    for candidate in (data, fmt.MAGIC + data, (fmt.MAGIC + data)[: fmt.HEADER_BYTES]):
        with contextlib.suppress(fmt.CopyError, fmt.NewerCopyError):
            fmt.Header.parse(candidate)


# ------------------------------------------------------------------------------- the index


FILES = {"secret.key": b"k" * 32, "pepper.key": b"p" * 32, "caudal.db": b"d" * 4096}


def index_of(contents: dict[str, bytes], **changes: Any) -> dict[str, Any]:
    entries = [
        {"name": n, "size": len(d), "sha256": hashlib.sha256(d).hexdigest()}
        for n, d in contents.items()
    ]
    return {"version": "1.1.0", "revision": "0025", "files": entries, **changes}


def unpack(index: bytes, body: bytes) -> dict[str, bytes]:
    found: dict[str, bytes] = {}

    def write(name: str, chunks: Iterator[bytes]) -> None:
        found[name] = b"".join(chunks)

    data = struct.pack(">I", len(index)) + index + body
    fmt.unpack(iter([data[:50], data[50:]]), lambda _index: None, write)
    return found


def test_index_and_files_come_back() -> None:
    assert unpack(json.dumps(index_of(FILES)).encode(), b"".join(FILES.values())) == FILES


def _entry(name: str, size: int = 32) -> dict[str, Any]:
    return {"name": name, "size": size, "sha256": "0" * 64}


BAD_INDEXES: dict[str, dict[str, Any]] = {
    "path": index_of(FILES, files=[_entry("../secret.key"), *index_of(FILES)["files"][1:]]),
    "absolute": index_of(FILES, files=[_entry("/data/secret.key"), *index_of(FILES)["files"][1:]]),
    "other name": index_of(FILES, files=[*index_of(FILES)["files"], _entry("options.json")]),
    "tls": index_of(FILES, files=[*index_of(FILES)["files"], _entry("tls/key.pem")]),
    "twice": index_of(FILES, files=[_entry("secret.key"), *index_of(FILES)["files"]]),
    "no key": index_of(FILES, files=index_of(FILES)["files"][1:]),
    "short key": index_of({**FILES, "pepper.key": b"p" * 31}),
    "long key": index_of({**FILES, "secret.key": b"p" * 33}),
    "negative": index_of(FILES, files=[_entry("secret.key", -1), *index_of(FILES)["files"][1:]]),
    "huge": index_of(FILES, files=[*index_of(FILES)["files"][:2], _entry("caudal.db", 2**40)]),
    "more fields": index_of(FILES, path="/data"),
    "version": index_of(FILES, version="1.1.0\n<b>"),
    "revision": index_of(FILES, revision="../0025"),
    "no files": index_of(FILES, files=[]),
}


@pytest.mark.parametrize("name", BAD_INDEXES)
def test_an_index_that_is_not_ours_is_refused(name: str) -> None:
    with pytest.raises(fmt.CopyError):
        unpack(json.dumps(BAD_INDEXES[name]).encode(), b"".join(FILES.values()))


def test_the_files_have_to_be_what_the_index_says() -> None:
    index = json.dumps(index_of(FILES)).encode()
    body = b"".join(FILES.values())
    for wrong in (body[:-1], body + b"x", b"K" + body[1:], b""):
        with pytest.raises(fmt.CopyError):
            unpack(index, wrong)


def test_an_index_cannot_be_large() -> None:
    with pytest.raises(fmt.CopyError):
        unpack(b" " * (fmt.MAX_INDEX_BYTES + 1), b"")


_JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats() | st.text(max_size=10),
    lambda inner: st.lists(inner, max_size=4) | st.dictionaries(st.text(max_size=8), inner),
    max_leaves=10,
)


@given(
    st.binary(max_size=200)
    | st.dictionaries(st.sampled_from(["version", "revision", "files", "x"]), _JSON).map(
        lambda d: json.dumps(d).encode()
    )
    | st.lists(
        st.fixed_dictionaries(
            {
                "name": st.sampled_from([*fmt.NAMES, "x"]),
                "size": st.integers(-1, 2**70),
                "sha256": st.text("0123456789abcdef", min_size=64, max_size=64),
            }
        ),
        max_size=6,
    ).map(lambda files: json.dumps(index_of(FILES, files=files)).encode()),
    st.binary(max_size=200),
)
@settings(max_examples=300, deadline=None)
def test_fuzz_index(index: bytes, body: bytes) -> None:
    """Nothing but the closed error, and never a file with a name that is not ours."""
    with contextlib.suppress(fmt.CopyError):
        assert set(unpack(index, body)) <= set(fmt.NAMES)
