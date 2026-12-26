"""XLS (BIFF8) reader on hand-built files."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

import pytest

from app.imports.readers import read_workbook
from app.imports.readers._common import float_to_decimal
from app.imports.types import (
    FileLimitExceeded,
    FileOptions,
    FileType,
    Limits,
    SheetSelector,
    UnsupportedFile,
)
from tests.imports.builders import make_xls

LIMITS = Limits()
OPTS = FileOptions()


def xls_read(data: bytes, opts: FileOptions = OPTS, limits: Limits = LIMITS):
    return read_workbook(data, FileType.XLS, opts, limits)


def test_values_and_exact_decimals() -> None:
    book = xls_read(
        make_xls([["a", 0.1, True], [0.30000000000000004, 1234567.891, 100.0], [None, 1e20, 0.0]])
    )
    rows = book.sheets[0].rows
    assert rows[0] == ("a", Decimal("0.1"), True)
    assert str(rows[0][1]) == "0.1"  # not 0.1000000000000000055...
    assert rows[1] == (Decimal("0.3"), Decimal("1234567.891"), Decimal(100))
    assert rows[2][1] == Decimal(10**20)
    assert rows[2][2] == Decimal(0)
    assert book.sheets[0].name == "Sheet1"


def test_float_to_decimal_rounds_to_15_significant_digits() -> None:
    assert float_to_decimal(0.1 + 0.2) == Decimal("0.3")
    assert float_to_decimal(float("nan")) is None
    assert float_to_decimal(float("inf")) is None
    assert str(float_to_decimal(1e-7)) == "1E-7"  # no exponent trick needed below zero


def test_dates_and_datemode() -> None:
    serial = float((date(2024, 3, 15) - date(1899, 12, 30)).days)
    rows = xls_read(make_xls([[serial, serial + 0.5]], dates=[(0, 0), (0, 1)])).sheets[0].rows
    assert rows[0] == (date(2024, 3, 15), datetime(2024, 3, 15, 12, 0))
    rows = xls_read(make_xls([[1.0]], dates=[(0, 0)], date1904=True)).sheets[0].rows
    assert rows[0] == (date(1904, 1, 2),)


def test_merged_cells() -> None:
    sheet = xls_read(make_xls([["h", None, None], ["x", "y", "z"]], merged=[(0, 0, 0, 2)])).sheets[
        0
    ]
    assert sheet.merged == ((0, 0, 0, 2),)
    assert sheet.rows == (("h",), ("x", "y", "z"))


def test_selection_and_limits() -> None:
    data = make_xls([["a", "b", "c"], ["d"]])
    with pytest.raises(Exception) as exc:
        xls_read(data, FileOptions(sheets=SheetSelector(index=1)))
    assert getattr(exc.value, "code", "") == "E_SHEET_NOT_FOUND"
    assert xls_read(data, FileOptions(sheets=SheetSelector(name="sheet1"))).sheets[0].rows[1] == (
        "d",
    )
    with pytest.raises(FileLimitExceeded):
        xls_read(data, limits=replace(LIMITS, max_columns=2))
    with pytest.raises(FileLimitExceeded):
        xls_read(data, limits=replace(LIMITS, max_rows=1))
    with pytest.raises(FileLimitExceeded):
        xls_read(make_xls([["x" * 5000]]))


def test_garbage_and_html_disguised_are_unsupported() -> None:
    for data in (
        b"",
        b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 600,
        b"<table></table>",
        make_xls([["a"]])[:900],
    ):
        with pytest.raises(UnsupportedFile):
            xls_read(data)
