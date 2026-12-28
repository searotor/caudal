"""The ``.caudal`` file: a header in clear and one encrypted stream (docs/BACKUP.md).

    header   magic (8) | format version | argon2id time, memory (KiB), lanes | salt (16)
    blocks   AES-256-GCM of 1 MiB of content each; the last one may be shorter
    content  length of the index (4) | index (JSON) | the files, in the order of the index

The key is argon2id(password, salt) and the salt is new in every file, so a key encrypts one file
only. The nonce of a block is its number and a mark of "last block", as in the STREAM
construction: a block that is changed, repeated, moved or missing, or a file cut anywhere, does
not decrypt. The header is the associated data of every block.

A file that does not open always gives the same error, whatever the reason: ``reason`` is for the
log only.
"""

from __future__ import annotations

import hashlib
import secrets
import struct
import unicodedata
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from typing import BinaryIO, Final, Literal, Self

from argon2.exceptions import HashingError
from argon2.low_level import Type, hash_secret_raw
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

MAGIC: Final = b"CAUDALBK"
FORMAT_VERSION: Final = 1
BLOCK_BYTES: Final = 2**20
_TAG_BYTES: Final = 16
_SALT_BYTES: Final = 16
_KEY_BYTES: Final = 32
_HEADER: Final = struct.Struct(f">8sHIIB{_SALT_BYTES}s")
HEADER_BYTES: Final = _HEADER.size
_LENGTH: Final = struct.Struct(">I")

DATABASE: Final = "caudal.db"
SECRET: Final = "secret.key"  # noqa: S105 - a file name
PEPPER: Final = "pepper.key"
PROVIDER_KEYS: Final = "provider_keys.json"
INSTALL_ID: Final = "install_id"
# The only names a copy may hold, in the order in which they come.
NAMES: Final = (SECRET, PEPPER, PROVIDER_KEYS, INSTALL_ID, DATABASE)
_REQUIRED: Final = frozenset({SECRET, PEPPER, DATABASE})
MAX_DATABASE_BYTES: Final = 4 * 2**30
MAX_PROVIDER_KEYS_BYTES: Final = 64 * 1024
_SIZES: Final[Mapping[str, tuple[int, int]]] = {
    SECRET: (32, 32),
    PEPPER: (32, 32),
    INSTALL_ID: (16, 16),
    PROVIDER_KEYS: (1, MAX_PROVIDER_KEYS_BYTES),
    DATABASE: (512, MAX_DATABASE_BYTES),
}
MAX_INDEX_BYTES: Final = 16 * 1024
# A whole file can never be larger than this: header, tags, index and the largest of each part.
MAX_COPY_BYTES: Final = MAX_DATABASE_BYTES + 8 * 2**20


class CopyError(Exception):
    """The file cannot be opened. ``reason`` is a closed word for the log, never for the user."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class NewerCopyError(Exception):
    """The file was made by a later version (``version`` is None if only the format says so)."""

    def __init__(self, version: str | None = None) -> None:
        super().__init__("newer")
        self.version = version


@dataclass(frozen=True)
class KdfParams:
    """The second recommended option of RFC 9106, the one of the user passwords."""

    time_cost: int = 3
    memory_kib: int = 64 * 1024
    lanes: int = 4


# What a file may ask for: never less than what Caudal writes, never enough to exhaust memory.
_TIME: Final = range(3, 7)
_MEMORY_KIB: Final = range(64 * 1024, 128 * 1024 + 1)
_LANES: Final = range(1, 5)


@dataclass(frozen=True)
class Header:
    params: KdfParams
    salt: bytes

    @classmethod
    def new(cls) -> Self:
        return cls(KdfParams(), secrets.token_bytes(_SALT_BYTES))

    def pack(self) -> bytes:
        p = self.params
        return _HEADER.pack(MAGIC, FORMAT_VERSION, p.time_cost, p.memory_kib, p.lanes, self.salt)

    @classmethod
    def parse(cls, data: bytes) -> Self:
        """Read and check a header before anything is computed from it."""
        if len(data) != HEADER_BYTES:
            raise CopyError("header_short")
        magic, version, time_cost, memory, lanes, salt = _HEADER.unpack(data)
        if magic != MAGIC or version == 0:
            raise CopyError("header_magic")
        if version > FORMAT_VERSION:
            raise NewerCopyError
        if time_cost not in _TIME or memory not in _MEMORY_KIB or lanes not in _LANES:
            raise CopyError("header_params")
        return cls(KdfParams(time_cost, memory, lanes), salt)


def derive_key(password: str, header: Header) -> bytes:
    """argon2id of the password in NFKC, as the policy counts it: the same words typed on another
    keyboard give the same key. The caller holds one of the argon2 slots of the application."""
    p = header.params
    try:
        return hash_secret_raw(
            unicodedata.normalize("NFKC", password).encode("utf-8"),
            header.salt,
            time_cost=p.time_cost,
            memory_cost=p.memory_kib,
            parallelism=p.lanes,
            hash_len=_KEY_BYTES,
            type=Type.ID,
        )
    except (HashingError, UnicodeEncodeError):
        raise CopyError("key") from None


# --------------------------------------------------------------------------- blocks


def _nonce(number: int, last: bool) -> bytes:
    return number.to_bytes(11, "big") + (b"\x01" if last else b"\x00")


def _blocks(chunks: Iterable[bytes]) -> Iterator[bytes]:
    """The same bytes in pieces of exactly ``BLOCK_BYTES``, except the last one."""
    held = bytearray()
    for chunk in chunks:
        held += chunk
        while len(held) > BLOCK_BYTES:
            yield bytes(held[:BLOCK_BYTES])
            del held[:BLOCK_BYTES]
    yield bytes(held)


def seal(key: bytes, header: Header, content: Iterable[bytes]) -> Iterator[bytes]:
    """The bytes of the file. ``key`` comes from this very header, which is used once."""
    cipher, aad = AESGCM(key), header.pack()
    yield aad
    pending: bytes | None = None
    number = 0
    for block in _blocks(content):
        if pending is not None:
            yield cipher.encrypt(_nonce(number, False), pending, aad)
            number += 1
        pending = block
    yield cipher.encrypt(_nonce(number, True), pending or b"", aad)


def unseal(key: bytes, header: Header, stream: BinaryIO) -> Iterator[bytes]:
    """The content, block by block; ``stream`` is right after the header."""
    cipher, aad = AESGCM(key), header.pack()
    block = stream.read(BLOCK_BYTES + _TAG_BYTES)
    number = 0
    while True:
        following = stream.read(BLOCK_BYTES + _TAG_BYTES)
        last = not following
        try:
            plain = cipher.decrypt(_nonce(number, last), block, aad)
        except (InvalidTag, ValueError):
            raise CopyError("block") from None
        yield plain
        if last:
            return
        block = following
        number += 1


# --------------------------------------------------------------------------- content


class Entry(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, hide_input_in_errors=True)

    name: Literal["secret.key", "pepper.key", "provider_keys.json", "install_id", "caudal.db"]
    size: int = Field(ge=0, le=MAX_DATABASE_BYTES)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}\z")

    @model_validator(mode="after")
    def _size_of_its_kind(self) -> Self:
        low, high = _SIZES[self.name]
        if not low <= self.size <= high:
            raise ValueError("size")
        return self


class Index(BaseModel):
    """What the copy says it is. Everything here was encrypted with the password."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, hide_input_in_errors=True)

    version: str = Field(max_length=32, pattern=r"^[0-9]{1,4}(\.[0-9]{1,4}){2}[.a-z0-9]{0,16}\z")
    revision: str = Field(pattern=r"^[0-9A-Za-z_]{1,32}\z")
    files: tuple[Entry, ...] = Field(min_length=1, max_length=len(NAMES))

    @model_validator(mode="after")
    def _known_order(self) -> Self:
        names = [e.name for e in self.files]
        if names != [n for n in NAMES if n in names] or not set(names) >= _REQUIRED:
            raise ValueError("files")
        return self


def content(index: Index, files: Iterable[Iterable[bytes]]) -> Iterator[bytes]:
    """The content of a copy: the index and then every file."""
    text = index.model_dump_json().encode("utf-8")
    yield _LENGTH.pack(len(text)) + text
    for chunks in files:
        yield from chunks


class _Reader:
    def __init__(self, blocks: Iterator[bytes]) -> None:
        self._blocks = blocks
        self._held = memoryview(b"")

    def upto(self, limit: int) -> bytes:
        """Between 1 and ``limit`` bytes; empty only at the end."""
        while not self._held:
            block = next(self._blocks, None)
            if block is None:
                return b""
            self._held = memoryview(block)
        piece, self._held = self._held[:limit], self._held[limit:]
        return bytes(piece)

    def exactly(self, size: int) -> bytes:
        out = bytearray()
        while len(out) < size:
            piece = self.upto(size - len(out))
            if not piece:
                raise CopyError("content_short")
            out += piece
        return bytes(out)


def unpack(
    blocks: Iterator[bytes],
    check: Callable[[Index], None],
    write: Callable[[str, Iterator[bytes]], None],
) -> Index:
    """Read the index, let ``check`` refuse it, and hand each file to ``write`` in pieces.

    ``write`` receives a name of ``NAMES``, never a path. The digest of a file is compared after
    its last piece, so what was written is only good if this returns."""
    reader = _Reader(blocks)
    (length,) = _LENGTH.unpack(reader.exactly(_LENGTH.size))
    if length > MAX_INDEX_BYTES:
        raise CopyError("index_size")
    try:
        index = Index.model_validate_json(reader.exactly(length))
    except ValidationError:
        raise CopyError("index") from None
    check(index)

    def pieces(entry: Entry) -> Iterator[bytes]:
        digest, left = hashlib.sha256(), entry.size
        while left:
            piece = reader.upto(min(left, BLOCK_BYTES))
            if not piece:
                raise CopyError("content_short")
            digest.update(piece)
            left -= len(piece)
            yield piece
        if digest.hexdigest() != entry.sha256:
            raise CopyError("digest")

    for entry in index.files:
        write(entry.name, pieces(entry))
    if reader.upto(1):
        raise CopyError("content_long")
    return index
