"""CSV, XLSX and ODS of a table (SPEC 5.11 «Exportación»): amounts as numbers and dates as dates,
every text that could be read as a formula prefixed with ``'`` (SPEC 9, the rule of the other
exports). With ``locale="es"`` the CSV uses ``;`` and a decimal comma, as a spreadsheet in Spanish
expects (0.1.0.dev15)."""

from __future__ import annotations

import csv
import io
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Final, Literal

from app.core.textcheck import is_invisible
from app.reports.ods_writer import MIMETYPE as ODS_TYPE
from app.reports.ods_writer import write_ods
from app.reports.xlsx_writer import _ILLEGAL, write_xlsx

_FORMULA_START: Final = ("=", "+", "-", "@", "\t", "\r", "\n")
CSV_TYPE: Final = "text/csv; charset=utf-8"
XLSX_TYPE: Final = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@dataclass(frozen=True)
class ReportTable:
    header: Sequence[str]
    rows: Sequence[Sequence[str | Decimal | date | None]]  # None = not computable (empty cell)


class _Plain(Decimal):
    """A Decimal that prints without an exponent."""

    def __str__(self) -> str:
        return format(self, "f")


CENT: Final = Decimal("0.01")


def money_cell(value: Decimal | None) -> Decimal | None:
    """An amount for a sheet: two decimals, or exact when it has more significant ones."""
    if value is None:
        return None
    rounded = value.quantize(CENT)
    return rounded if rounded == value else value.normalize()


def calc_cell(value: Decimal | None) -> Decimal | None:
    """A computed amount (value, cost, gain): rounded to the cent like the screen."""
    return None if value is None else value.quantize(CENT)


def _skip_invisible(value: str) -> str:
    """`value` without its leading blanks, separators and format characters (BOM, zero width)."""
    for index, char in enumerate(value):
        category = unicodedata.category(char)
        if not (char.isspace() or category == "Cf" or category[0] == "Z" or is_invisible(char)):
            return value[index:]
    return ""


def protect(value: str) -> str:
    """``'`` before text that starts like a formula, also after leading blanks and invisible
    characters, and when the sign is a compatibility form of one (full-width, small: audit H4-5).
    The characters the sheet writers drop are removed first, so none of them can hide that
    start."""
    value = _ILLEGAL.sub("", value)
    sign = unicodedata.normalize("NFKC", _skip_invisible(value)[:1])
    if value.startswith(_FORMULA_START) or sign.startswith(_FORMULA_START):
        return f"'{value}"
    return value


ExportFormat = Literal["csv", "xlsx", "ods"]
EXTENSIONS: Final = {"csv": "csv", "xlsx": "xlsx", "ods": "ods"}


def export_table(
    report: str, table: ReportTable, fmt: ExportFormat, *, locale: str | None = None
) -> tuple[bytes, str]:
    """(content, media type) of the table of `report`."""
    header = [protect(h) for h in table.header]
    rows: list[list[str | Decimal | date]] = [
        ["" if v is None else protect(v) if isinstance(v, str) else v for v in row]
        for row in table.rows
    ]
    if fmt == "xlsx":
        return write_xlsx(header, rows), XLSX_TYPE
    if fmt == "ods":
        return write_ods(header, rows), ODS_TYPE
    spanish = locale == "es"
    out = io.StringIO()
    # Every text cell went through protect (formula prefix), as defusedcsv would do.
    # nosemgrep: python.lang.security.use-defusedcsv.use-defusedcsv
    writer = csv.writer(out, delimiter=";" if spanish else ",", quoting=csv.QUOTE_NONNUMERIC)
    writer.writerow(header)
    for row in rows:
        writer.writerow([_csv_value(v, spanish) for v in row])
    # A BOM so that spreadsheets read UTF-8.
    return out.getvalue().encode("utf-8-sig"), CSV_TYPE


def _csv_value(value: str | Decimal | date, spanish: bool) -> str | Decimal:
    if isinstance(value, date):
        return value.strftime("%d/%m/%Y") if spanish else value.isoformat()
    if isinstance(value, Decimal):
        # A quoted text in Spanish (the comma is the decimal mark), a bare number otherwise.
        return format(value, "f").replace(".", ",") if spanish else _Plain(value)
    return value
