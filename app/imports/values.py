"""Cell value readers: numbers, dates, currencies and free text (IMPORT_PROFILES 9 and 10).

Pure functions driven by a compiled :class:`~app.imports.profile.FormatsSpec`. They raise
:class:`CellError` (a stable ``E_*`` code, never the offending text). Dates never use the system
locale: month names come from closed tables and the format string is only a matcher, never a
template.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Final

from app.core.numbers import NumberError, parse_scaled
from app.core.textcheck import BIDI_CONTROLS, is_unstorable
from app.imports.cells import cell_text
from app.imports.personal import iban_spans
from app.imports.profile import FormatsSpec
from app.imports.readers._common import serial_to_value
from app.imports.textnorm import normalize_text
from app.imports.types import CellValue

MIN_DATE: Final = date(1900, 1, 1)
SCALE_MONEY: Final = 4
SCALE_UNITS: Final = 8
SCALE_PRICE: Final = 8
_NBSPS: Final = ("\u00a0", "\u202f", "\u2007")
_MINUS: Final = ("-", "\u2212")


class CellError(ValueError):
    """A cell cannot be read. ``code`` is an ``E_*`` code; the message holds no cell content."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


# --------------------------------------------------------------------------- numbers


@dataclass(frozen=True, slots=True)
class NumFmt:
    decimal: str
    thousands: str  # "" for none; " " covers NBSP and the narrow NBSP
    leading: bool
    trailing: bool
    parentheses: bool
    strip: tuple[str, ...]
    empties: frozenset[str]

    @classmethod
    def of(cls, formats: FormatsSpec) -> NumFmt:
        return cls(
            decimal=formats.decimal,
            thousands="" if formats.thousands == "none" else formats.thousands,
            leading="leading_minus" in formats.negative,
            trailing="trailing_minus" in formats.negative,
            parentheses="parentheses" in formats.negative,
            strip=formats.strip,
            empties=frozenset(normalize_text(v) for v in formats.empty_values),
        )


def read_number(value: CellValue, fmt: NumFmt, scale: int) -> Decimal | None:
    """Read a number (``None`` for an empty cell). ``E_NUMBER``, ``E_RANGE`` or ``E_SCALE``."""
    if value is None:
        return None
    if isinstance(value, Decimal):
        if not value.is_finite() or (value and not -14 < value.adjusted() < 18):
            raise CellError("E_NUMBER")
        return _scaled(format(value, "f"), scale)
    if not isinstance(value, str):
        raise CellError("E_NUMBER")  # bool, date
    text = value.strip()
    if not text or normalize_text(text) in fmt.empties:
        return None
    if len(text) > 60:
        raise CellError("E_NUMBER")
    for junk in fmt.strip:
        text = text.replace(junk, "")
    text = text.strip()
    if not text:
        return None
    for nb in _NBSPS:
        text = text.replace(nb, " ")
    negative = False
    if fmt.parentheses and len(text) > 2 and text[0] == "(" and text[-1] == ")":
        negative = True
        text = text[1:-1].strip()
    elif fmt.trailing and text[-1] in _MINUS:
        negative = True
        text = text[:-1].strip()
    elif fmt.leading and text[0] in ("+", *_MINUS):
        negative = text[0] in _MINUS
        text = text[1:].lstrip()
    int_part, sep, frac = text.partition(fmt.decimal)
    if sep and not (frac.isascii() and frac.isdigit()):
        raise CellError("E_NUMBER")
    if fmt.thousands:
        if fmt.thousands in frac:
            raise CellError("E_NUMBER")
        groups = int_part.split(fmt.thousands)
        if len(groups) > 1:
            if not 1 <= len(groups[0]) <= 3 or any(len(g) != 3 for g in groups[1:]):
                raise CellError("E_NUMBER")
            int_part = "".join(groups)
    if not int_part and sep:
        int_part = "0"
    if not (int_part.isascii() and int_part.isdigit()):
        raise CellError("E_NUMBER")
    number = int_part + ("." + frac if sep else "")
    return _scaled(("-" if negative else "") + number, scale)


def _scaled(text: str, scale: int) -> Decimal:
    try:
        return parse_scaled(text, scale)
    except NumberError as exc:
        raise CellError(exc.code) from None


# --------------------------------------------------------------------------- dates

_EN_ABBR: Final = (
    "jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec",
)  # fmt: skip
_EN_FULL: Final = (
    "january", "february", "march", "april", "may", "june", "july", "august", "september",
    "october", "november", "december",
)  # fmt: skip
_ES_ABBR: Final = (
    "ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic",
)  # fmt: skip
_ES_FULL: Final = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
    "octubre", "noviembre", "diciembre",
)  # fmt: skip


# Month names by language and directive, in order (also to write invented sample dates).
MONTH_NAMES: Final[Mapping[str, Mapping[str, tuple[str, ...]]]] = {
    "en": {"b": _EN_ABBR, "B": _EN_FULL},
    "es": {"b": _ES_ABBR, "B": _ES_FULL},
}


def _month_table(names: tuple[str, ...], extra: dict[str, int]) -> dict[str, int]:
    table = {name: i + 1 for i, name in enumerate(names)}
    table.update(extra)
    return table


_MONTHS: Final[dict[str, dict[str, dict[str, int]]]] = {
    "en": {
        "b": _month_table(_EN_ABBR, {"sept": 9}),
        "B": _month_table(_EN_FULL, {}),
    },
    "es": {
        "b": _month_table(_ES_ABBR, {"sept": 9, "set": 9}),
        "B": _month_table(_ES_FULL, {"setiembre": 9}),
    },
}

_Token = tuple[str, str]  # ("lit", char) | ("dir", directive letter)


def _tokens(fmt: str) -> tuple[_Token, ...]:
    out: list[_Token] = []
    i = 0
    while i < len(fmt):
        if fmt[i] == "%":
            out.append(("dir", fmt[i + 1]))
            i += 2
        else:
            out.append(("lit", fmt[i]))
            i += 1
    return tuple(out)


@dataclass(frozen=True, slots=True)
class DateFmt:
    formats: tuple[tuple[_Token, ...], ...]
    months: str
    excel_serial: bool
    max_general: date
    max_operation: date
    today: date

    @classmethod
    def of(cls, formats: FormatsSpec, today: date) -> DateFmt:
        return cls(
            formats=tuple(_tokens(f) for f in formats.date),
            months=formats.month_names,
            excel_serial=formats.excel_serial_dates,
            max_general=_plus_year(today),
            max_operation=today + timedelta(days=7),
            today=today,
        )


def _plus_year(day: date) -> date:
    try:
        return day.replace(year=day.year + 1)
    except ValueError:  # 29 February
        return day.replace(year=day.year + 1, day=28)


def _digits(text: str, pos: int, lo: int, hi: int) -> tuple[int, int] | None:
    end = pos
    while end < len(text) and end - pos < hi and text[end].isascii() and text[end].isdigit():
        end += 1
    if end - pos < lo:
        return None
    return int(text[pos:end]), end


def _match(text: str, tokens: tuple[_Token, ...], months: dict[str, dict[str, int]]) -> date | None:
    pos = 0
    vals: dict[str, int] = {}
    for ti, (kind, arg) in enumerate(tokens):
        if kind == "lit":
            if pos >= len(text) or text[pos] != arg:
                return None
            pos += 1
            continue
        if arg in "bB":
            end = pos
            while end < len(text) and text[end].isalpha() and end - pos < 12:
                end += 1
            month = months[arg].get(text[pos:end].casefold())
            if month is None:
                return None
            vals["m"] = month
            pos = end
            continue
        if arg == "Y":
            got = _digits(text, pos, 4, 4)
        elif arg == "y":
            got = _digits(text, pos, 2, 2)
        else:
            packed = ti + 1 < len(tokens) and tokens[ti + 1][0] == "dir"
            got = _digits(text, pos, 2 if packed else 1, 2)
        if got is None:
            return None
        vals[arg], pos = got
    if pos != len(text):
        return None
    if "y" in vals:
        vals["Y"] = 2000 + vals["y"] if vals["y"] <= 68 else 1900 + vals["y"]
    if vals.get("H", 0) > 23 or vals.get("M", 0) > 59 or vals.get("S", 0) > 59:
        return None
    try:
        return date(vals["Y"], vals["m"], vals["d"])
    except (KeyError, ValueError):
        return None


def read_date(value: CellValue, fmt: DateFmt, *, limit: str = "general") -> date | None:
    """Read a date (``None`` for an empty cell).

    ``limit``: ``general`` (1900-01-01 to today + 1 year), ``operation`` (to today + 7 days) or
    ``past`` (to today). Codes: ``E_DATE`` (unreadable) and ``E_DATE_RANGE``.
    """
    if value is None:
        return None
    result: date | None
    if isinstance(value, datetime):
        result = value.date()
    elif isinstance(value, date):
        result = value
    elif isinstance(value, Decimal):
        if not fmt.excel_serial:
            raise CellError("E_DATE")
        converted = serial_to_value(value, date1904=False)
        if isinstance(converted, datetime):
            converted = converted.date()
        if not isinstance(converted, date):
            raise CellError("E_DATE")
        result = converted
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if len(text) > 40:
            raise CellError("E_DATE")
        for nb in _NBSPS:
            text = text.replace(nb, " ")
        text = " ".join(text.split())
        months = _MONTHS[fmt.months]
        result = None
        for tokens in fmt.formats:
            result = _match(text, tokens, months)
            if result is not None:
                break
        if result is None:
            raise CellError("E_DATE")
    else:
        raise CellError("E_DATE")
    upper = {"general": fmt.max_general, "operation": fmt.max_operation, "past": fmt.today}[limit]
    if result < MIN_DATE or result > min(upper, fmt.max_general):
        raise CellError("E_DATE_RANGE")
    return result


# --------------------------------------------------------------------------- currency

_CURRENCY_SYMBOLS: Final = {"€": "EUR", "$": "USD", "£": "GBP"}


def read_currency(value: CellValue) -> str | None:
    """ISO 4217 shape (three ASCII letters) or one of the closed list of symbols."""
    text = cell_text(value).strip()
    if not text:
        return None
    if text in _CURRENCY_SYMBOLS:
        return _CURRENCY_SYMBOLS[text]
    code = text.upper()
    if len(code) == 3 and code.isascii() and code.isalpha():
        return code
    raise CellError("E_CURRENCY")


# --------------------------------------------------------------------------- text

_LINE_BREAKS: Final = frozenset("\r\n\x0b\x0c\x85\u2028\u2029")


@dataclass(frozen=True, slots=True)
class CleanText:
    text: str
    truncated: bool = False
    bidi: bool = False


def mask_ibans(text: str) -> str:
    """Every IBAN-shaped sequence becomes an ellipsis and its last four characters."""
    if len(text) < 15:
        return text
    spans = iban_spans(text)
    if not spans:
        return text
    out: list[str] = []
    last = 0
    for start, end in spans:
        compact = "".join(ch for ch in text[start:end] if ch.isalnum())
        out.append(text[last:start])
        out.append("\u2026" + compact[-4:])
        last = end
    out.append(text[last:])
    return "".join(out)


def clean_text(value: CellValue, max_len: int, *, mask_iban: bool = False) -> CleanText | None:
    """Free text: NFC, line breaks to spaces, C0 and C1 controls removed (tab kept), bidirectional
    characters kept and reported, IBANs masked if asked, cut to ``max_len`` (``truncated``)."""
    text = cell_text(value)
    if not text.strip():
        return None
    if not (text.isascii() and text.isprintable()):
        text = unicodedata.normalize("NFC", text)
        text = "".join(
            " " if ch in _LINE_BREAKS else ch
            for ch in text
            if (ch == "\t" or ch in _LINE_BREAKS or unicodedata.category(ch) != "Cc")
            and not is_unstorable(ch)
        )
    bidi = any(ch in BIDI_CONTROLS for ch in text) if not text.isascii() else False
    text = text.strip()
    if not text:
        return None
    if mask_iban:
        text = mask_ibans(text)
    truncated = len(text) > max_len
    if truncated:
        text = text[:max_len].rstrip()
    return CleanText(text, truncated, bidi)
