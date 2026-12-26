"""CSV reader (IMPORT_PROFILES 5). Cells are text; empty fields become ``None``."""

from __future__ import annotations

import csv
import io
from typing import ClassVar

from app.core import csvlimit  # noqa: F401  (sets the process-wide field limit)
from app.imports.readers._common import (
    ALLOWED_ENCODINGS,
    E_FILE_ENCODING,
    check_text,
    limit_error,
    unsupported,
)
from app.imports.types import (
    CellValue,
    FileLimitExceeded,
    FileOptions,
    FileType,
    ImportError_,
    Limits,
    Sheet,
    UnsupportedFile,
    Workbook,
)

_DELIMITERS = frozenset({",", ";", "\t", "|"})
_QUOTES = frozenset({'"', "'"})


def decode_text(data: bytes, encoding: str | None) -> str:
    name = encoding or "utf-8"
    if name not in ALLOWED_ENCODINGS:
        raise UnsupportedFile(E_FILE_ENCODING, "unknown")
    if name == "utf-8":
        name = "utf-8-sig"  # a BOM is harmless and always dropped
    try:
        return data.decode(name)
    except (UnicodeError, LookupError):
        raise UnsupportedFile(E_FILE_ENCODING) from None


class CsvReader:
    file_type: ClassVar[FileType] = FileType.CSV

    def read(self, data: bytes, options: FileOptions, limits: Limits) -> Workbook:
        delimiter = options.delimiter or ","
        if delimiter not in _DELIMITERS:
            raise ImportError_("E_PROFILE_VALUE", "file.delimiter")
        quote = options.quote or '"'
        if quote != "none" and quote not in _QUOTES:
            raise ImportError_("E_PROFILE_VALUE", "file.quote")
        text = decode_text(data, options.encoding)
        if "\x00" in text:
            raise unsupported("nul")
        if quote == "none":
            reader = csv.reader(
                io.StringIO(text, newline=""), delimiter=delimiter, quoting=csv.QUOTE_NONE
            )
        else:
            reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, quotechar=quote)
        rows: list[tuple[CellValue, ...]] = []
        try:
            for record in reader:
                if len(rows) >= limits.max_rows:
                    raise limit_error("rows")
                if len(record) > limits.max_columns:
                    raise limit_error("columns")
                rows.append(tuple(check_text(c, limits) if c else None for c in record))
        except FileLimitExceeded:
            raise
        except csv.Error as exc:
            if "field larger than field limit" in str(exc):
                raise limit_error("cell_chars") from None
            raise unsupported("csv") from None
        return Workbook(FileType.CSV, (Sheet("csv", tuple(rows)),))
