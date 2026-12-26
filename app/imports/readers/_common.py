"""Helpers shared by the file readers (SPEC 8.2, IMPORT_PROFILES 5 and 18).

Error messages never contain cell contents or file names (THREAT_MODEL SUB-I*).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, localcontext

from app.imports.types import (
    CellValue,
    FileLimitExceeded,
    ImportError_,
    Limits,
    SheetSelector,
    UnsupportedFile,
)

E_FILE_TYPE = "E_FILE_TYPE"
E_FILE_LIMIT = "E_FILE_LIMIT"
E_FILE_ENCODING = "E_FILE_ENCODING"
E_SHEET_NOT_FOUND = "E_SHEET_NOT_FOUND"
W_FORMULA_NOT_EVALUATED = "W_FORMULA_NOT_EVALUATED"

ALLOWED_ENCODINGS = frozenset(
    {"utf-8", "utf-8-sig", "utf-16", "cp1252", "iso-8859-1", "iso-8859-15"}
)

_NUMBER_RE = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d{1,4})?")
_MAX_EXPONENT = 400


def limit_error(what: str) -> FileLimitExceeded:
    return FileLimitExceeded(E_FILE_LIMIT, what)


def unsupported(what: str) -> UnsupportedFile:
    return UnsupportedFile(E_FILE_TYPE, what)


def normalize_name(text: str) -> str:
    """Normalisation of IMPORT_PROFILES 2 (used to compare sheet names)."""
    text = unicodedata.normalize("NFC", text).replace("\ufeff", "").replace("\xa0", " ")
    return " ".join(text.split()).casefold()


def select_sheets(names: Sequence[str], selector: SheetSelector, limits: Limits) -> list[int]:
    """Return the 0-based indexes of the selected sheets, in file order.

    ``SheetSelector.index`` is 0-based (the profile's 1-based index is converted by whoever
    builds ``FileOptions``). The total number of sheets is checked against ``max_sheets``
    before selecting. Nothing matching raises ``E_SHEET_NOT_FOUND``.
    """
    if len(names) > limits.max_sheets:
        raise limit_error("sheets")
    if selector.all:
        chosen = list(range(len(names)))
    elif selector.name is not None:
        wanted = normalize_name(selector.name)
        chosen = [i for i, n in enumerate(names) if normalize_name(n) == wanted][:1]
    elif selector.name_starts_with is not None:
        prefix = normalize_name(selector.name_starts_with)
        chosen = [i for i, n in enumerate(names) if normalize_name(n).startswith(prefix)]
    else:
        index = 0 if selector.index is None else selector.index
        chosen = [index] if 0 <= index < len(names) else []
    if not chosen:
        raise ImportError_(E_SHEET_NOT_FOUND)
    return chosen


def check_text(value: str, limits: Limits) -> str:
    if len(value) > limits.max_cell_chars:
        raise limit_error("cell_chars")
    return value


def trim_row(row: list[CellValue]) -> tuple[CellValue, ...]:
    end = len(row)
    while end and row[end - 1] is None:
        end -= 1
    return tuple(row[:end])


def parse_number(text: str, limits: Limits) -> Decimal | str:
    """Literal numeric text -> ``Decimal`` without ``float``; anything odd stays text.

    The ``<v>`` of an XLSX number is the serialization of an IEEE double, sometimes with 17
    significant digits (``1234.5600000000001``). Excel itself keeps 15, so the value is rounded
    to 15 significant digits exactly like the XLS reader (SPEC 6, step 2), working on the text
    and never through ``float``.
    """
    text = text.strip()
    if len(text) > limits.max_cell_chars:
        raise limit_error("cell_chars")
    if not _NUMBER_RE.fullmatch(text):
        return text
    try:
        value = Decimal(text)
    except InvalidOperation:
        return text
    if not value.is_finite() or abs(value.adjusted()) > _MAX_EXPONENT:
        return text
    return _fifteen_digits(value)


def _fifteen_digits(value: Decimal) -> Decimal:
    """Round to 15 significant digits; no trailing zeros and no positive exponent."""
    with localcontext() as ctx:
        ctx.prec = 15
        value = (+value).normalize()
    if value.as_tuple().exponent > 0:  # type: ignore[operator]
        return Decimal(int(value))
    return value


def float_to_decimal(x: float) -> Decimal | None:
    """BIFF floats: ``Decimal(repr(x))`` rounded to 15 significant digits (SPEC 6, step 2).

    Trailing zeros are removed and no exponent is left, so 0.1 stays ``0.1``. Non-finite -> None.
    """
    try:
        value = Decimal(repr(x))
    except InvalidOperation:
        return None
    if not value.is_finite():
        return None
    return _fifteen_digits(value)


_EPOCH_1900 = date(1899, 12, 30)  # serials >= 61 (Excel's fake 29 February 1900 is serial 60)
_EPOCH_1900_EARLY = date(1899, 12, 31)
_EPOCH_1904 = date(1904, 1, 1)
_DAY = Decimal(1)


def serial_to_value(serial: Decimal, *, date1904: bool) -> date | datetime | Decimal:
    """Excel serial -> ``date`` (whole day) or ``datetime`` (rounded to the second).

    Values that are not a valid date (time only, negative, out of range, the fake
    29 February 1900) are returned unchanged as ``Decimal``.
    """
    days = int(serial)
    if serial < 1 or serial >= 2_958_466 or (days == 60 and not date1904):
        return serial
    seconds = int(((serial - days) * 86_400).to_integral_value())
    epoch = _EPOCH_1900_EARLY if days < 60 else _EPOCH_1900
    if date1904:
        epoch = _EPOCH_1904
    try:
        moment = datetime.combine(epoch, datetime.min.time()) + timedelta(
            days=days, seconds=seconds
        )
    except OverflowError:
        return serial
    if moment.time() == datetime.min.time():
        return moment.date()
    return moment
