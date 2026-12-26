"""Bounded CSV parsing for provider responses and price files (THREAT_MODEL PRE-T6, SUB-D1)."""

from __future__ import annotations

import csv
import io

from app.core import csvlimit as _csvlimit  # noqa: F401 - sets the csv limit
from app.prices.types import ProviderError

MAX_ROWS = 100_000
MAX_FIELD = 4096
MAX_COLUMNS = 64


def read_rows(
    text: str, *, delimiter: str = ",", max_rows: int = MAX_ROWS, code: str = "E_PROVIDER_FORMAT"
) -> list[list[str]]:
    """Split `text` into rows. Too many rows, columns or oversized fields raise `code`."""
    rows: list[list[str]] = []
    try:
        for row in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True):
            if len(row) > MAX_COLUMNS or any(len(v) > MAX_FIELD for v in row):
                raise ProviderError(code)
            rows.append(row)
            if len(rows) > max_rows + 1:
                raise ProviderError(code)
    except csv.Error:
        raise ProviderError(code) from None
    return rows


def header_index(header: list[str], required: tuple[str, ...], code: str) -> dict[str, int]:
    index = {name: i for i, name in enumerate(header)}
    if any(name not in index for name in required):
        raise ProviderError(code)
    return {name: index[name] for name in required}
