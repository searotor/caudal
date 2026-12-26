"""Delimiter and encoding detection for a CSV sample (profile wizard, IMPORT_PROFILES 5).

The file is hostile: only a bounded prefix is parsed, with the ``csv`` module (no ``eval``, no
format sniffing library), and the only failures are closed ``UnsupportedFile`` codes. Nothing
here logs and no cell content leaves this module: the result is two short fixed strings.
"""

from __future__ import annotations

import csv
import io
from collections import Counter
from typing import Final

from app.imports.readers._common import E_FILE_ENCODING
from app.imports.types import UnsupportedFile

# Candidate delimiters in order of preference on a tie (``;`` before ``,``: Spanish decimal commas).
CANDIDATES: Final = (";", "\t", "|", ",")
SAMPLE_BYTES: Final = 128 * 1024
ENCODING_BYTES: Final = 1024 * 1024
SAMPLE_RECORDS: Final = 50
_UTF16_BOMS: Final = (b"\xff\xfe", b"\xfe\xff")


def _decodes(data: bytes, name: str, *, truncated: bool) -> bool:
    """True if ``data`` decodes as ``name``; a prefix may end inside a multi-byte character."""
    for cut in range(5 if truncated else 1):
        try:
            data[: len(data) - cut].decode(name)
            return True
        except UnicodeError:
            continue
    return False


def detect_encoding(data: bytes) -> str:
    """``utf-16`` with a BOM, ``utf-8`` if the prefix decodes (a BOM is dropped by the reader),
    else ``cp1252`` (the usual Western encoding), else ``iso-8859-1`` (never fails).

    Only the first ``ENCODING_BYTES`` are examined (cut at a character boundary).
    """
    prefix = data[:ENCODING_BYTES]
    truncated = len(data) > len(prefix)
    if prefix.startswith(_UTF16_BOMS):
        if not _decodes(prefix, "utf-16", truncated=truncated):
            raise UnsupportedFile(E_FILE_ENCODING)
        return "utf-16"
    if _decodes(prefix, "utf-8-sig", truncated=truncated):
        return "utf-8"
    if _decodes(prefix, "cp1252", truncated=truncated):
        return "cp1252"
    return "iso-8859-1"


def _records(text: str, delimiter: str, quote: str | None) -> list[int]:
    """Field counts of the first non-empty records of ``text`` read with ``delimiter``."""
    # the process-wide csv field limit is not touched here; an oversized field is a csv.Error
    options: dict[str, object] = (
        {"quoting": csv.QUOTE_NONE} if quote == "none" else {"quotechar": quote or '"'}
    )
    counts: list[int] = []
    try:
        for record in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, **options):  # type: ignore[arg-type]
            if not any(c.strip() for c in record):
                continue
            counts.append(len(record))
            if len(counts) >= SAMPLE_RECORDS:
                break
    except csv.Error:
        return []
    return counts


def detect_delimiter(text: str, quote: str | None = None) -> str:
    """The delimiter whose most common field count (above 1) covers most of the first records.

    Lines with other counts (a preamble before the header, a footer) do not decide. Ties go by
    ``CANDIDATES`` order. A file where no candidate splits anything is read with ``,``.
    """
    best: tuple[int, int] = (0, -len(CANDIDATES))
    chosen = ","
    for rank, delimiter in enumerate(CANDIDATES):
        counts = _records(text, delimiter, quote)
        if not counts:
            continue
        multi = Counter(c for c in counts if c > 1)
        if not multi:
            continue
        _, covered = multi.most_common(1)[0]
        score = (covered, -rank)
        if score > best:
            best, chosen = score, delimiter
    return chosen


def detect_csv(
    data: bytes, *, encoding: str | None = None, quote: str | None = None
) -> tuple[str, str]:
    """``(delimiter, encoding)`` of a CSV file; ``encoding`` given is kept as it is."""
    name = encoding or detect_encoding(data)
    sample = data[:SAMPLE_BYTES]
    py_name = "utf-8-sig" if name == "utf-8" else name
    for cut in range(5):  # a multi-byte character cut at the end of the sample: drop the tail
        try:
            text = (sample[: len(sample) - cut] if cut else sample).decode(py_name)
            break
        except UnicodeError:
            continue
        except LookupError:
            raise UnsupportedFile(E_FILE_ENCODING, "unknown") from None
    else:
        raise UnsupportedFile(E_FILE_ENCODING) from None
    return detect_delimiter(text.replace("\x00", ""), quote), name
