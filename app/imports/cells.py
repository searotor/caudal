"""Small helpers shared by the extractor and the row parser (pure, no I/O, no logging).

Nothing here ever puts a cell value in an exception message or a log line.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal

from app.imports.textnorm import normalize_text
from app.imports.types import CellValue

_ISIN_CANDIDATE = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]{2}[A-Za-z0-9]{9}[0-9](?![A-Za-z0-9])")


def cell_text(value: CellValue) -> str:
    """Text form of a cell (``""`` for an empty cell). Decimals never use an exponent."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return ""  # pragma: no cover - CellValue is closed


def is_blank(value: CellValue, empties: frozenset[str] = frozenset()) -> bool:
    """Empty cell: ``None``, whitespace only or one of the profile's ``empty_values``."""
    if value is None:
        return True
    if isinstance(value, str):
        text = value.strip()
        return not text or (bool(empties) and normalize_text(text) in empties)
    return False


def valid_isin(code: str) -> bool:
    """ISIN shape (2 letters, 9 alphanumerics, 1 digit) and Luhn check digit."""
    if len(code) != 12 or not code.isascii() or not code.isalnum():
        return False
    if not (code[:2].isalpha() and code[2:11].isalnum() and code[11].isdigit()):
        return False
    digits = "".join(str(int(ch, 36)) for ch in code.upper())
    total = 0
    for pos, ch in enumerate(reversed(digits)):
        n = int(ch)
        if pos % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def find_isin(text: str) -> str | None:
    """First 12-character sequence in ``text`` with ISIN shape and a valid check digit."""
    for match in _ISIN_CANDIDATE.finditer(text):
        candidate = match.group(0).upper()
        if valid_isin(candidate):
            return candidate
    return None


def strip_affixes(text: str, prefix: str | None, suffix: str | None) -> str:
    """Remove a literal prefix and suffix (compared after the section 2 normalisation)."""
    out = text.strip()
    if prefix:
        want = normalize_text(prefix)
        for cut in range(1, min(len(out), len(prefix) + 8) + 1):
            if normalize_text(out[:cut]) == want:
                out = out[cut:].strip()
                break
    if suffix:
        want = normalize_text(suffix)
        for cut in range(1, min(len(out), len(suffix) + 8) + 1):
            if normalize_text(out[len(out) - cut :]) == want:
                out = out[: len(out) - cut].strip()
                break
    return out


def need[T](value: T | None) -> T:
    """Unwrap a value that the profile validation guarantees (never an input check)."""
    if value is None:
        raise AssertionError("validated by the profile")
    return value
