"""XLS (BIFF) reader on top of ``xlrd`` (SPEC 6 step 2; THREAT_MODEL SUB-T2).

``xlrd`` never evaluates formulas; macros, OLE objects and external links are ignored. Floats
become ``Decimal(repr(x))`` rounded to 15 significant digits. ``xlrd`` is known to raise a wide
range of exceptions on corrupt input, so everything unexpected is mapped to ``UnsupportedFile``.
"""

from __future__ import annotations

import io
from typing import ClassVar

import xlrd

from app.imports.readers._common import (
    check_text,
    float_to_decimal,
    limit_error,
    select_sheets,
    serial_to_value,
    trim_row,
    unsupported,
)
from app.imports.types import (
    CellValue,
    FileOptions,
    FileType,
    ImportError_,
    Limits,
    Sheet,
    Workbook,
)


class XlsReader:
    file_type: ClassVar[FileType] = FileType.XLS

    def read(self, data: bytes, options: FileOptions, limits: Limits) -> Workbook:
        try:
            return self._read(data, options, limits)
        except ImportError_:
            raise
        except MemoryError:
            raise
        except Exception:  # noqa: BLE001  (xlrd raises many types on corrupt input)
            raise unsupported("xls") from None

    def _read(self, data: bytes, options: FileOptions, limits: Limits) -> Workbook:
        book = xlrd.open_workbook(
            file_contents=data,
            logfile=io.StringIO(),
            on_demand=True,
            formatting_info=True,
            ragged_rows=True,
        )
        try:
            names = list(book.sheet_names())
            chosen = select_sheets(names, options.sheets, limits)
            date1904 = book.datemode == 1
            sheets = []
            for i in chosen:
                sheet = book.sheet_by_index(i)
                if sheet.nrows > limits.max_rows:
                    raise limit_error("rows")
                rows: list[tuple[CellValue, ...]] = []
                for r in range(sheet.nrows):
                    cells = sheet.row(r)
                    if len(cells) > limits.max_columns:
                        raise limit_error("columns")
                    rows.append(trim_row([self._cell(c, date1904, limits) for c in cells]))
                merged = tuple(
                    (rlo, clo, min(rhi, limits.max_rows) - 1, min(chi, limits.max_columns) - 1)
                    for rlo, rhi, clo, chi in sheet.merged_cells
                )
                sheets.append(Sheet(names[i], tuple(rows), merged))
                book.unload_sheet(i)
        finally:
            book.release_resources()
        return Workbook(FileType.XLS, tuple(sheets))

    @staticmethod
    def _cell(cell: xlrd.sheet.Cell, date1904: bool, limits: Limits) -> CellValue:
        ctype, value = cell.ctype, cell.value
        if ctype == xlrd.XL_CELL_TEXT:
            return check_text(str(value), limits) or None
        if ctype in (xlrd.XL_CELL_NUMBER, xlrd.XL_CELL_DATE):
            number = float_to_decimal(float(value))
            if number is None:
                return None
            if ctype == xlrd.XL_CELL_DATE:
                return serial_to_value(number, date1904=date1904)
            return number
        if ctype == xlrd.XL_CELL_BOOLEAN:
            return bool(value)
        return None  # empty, blank and error cells
