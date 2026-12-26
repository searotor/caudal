"""File readers (CSV, XLS, XLSX, HTML table) and type detection (SPEC 8.2)."""

from __future__ import annotations

from app.imports.readers._common import limit_error, unsupported
from app.imports.readers.csv_reader import CsvReader
from app.imports.readers.html_table import HtmlTableReader
from app.imports.readers.sniff import sniff
from app.imports.readers.xls import XlsReader
from app.imports.readers.xlsx import XlsxReader
from app.imports.types import FileOptions, FileType, Limits, Workbook

_Reader = CsvReader | XlsReader | XlsxReader | HtmlTableReader

__all__ = ["read_workbook", "sniff"]

_READERS: dict[FileType, type[_Reader]] = {
    FileType.CSV: CsvReader,
    FileType.XLS: XlsReader,
    FileType.XLSX: XlsxReader,
    FileType.HTML_TABLE: HtmlTableReader,
}


def read_workbook(
    data: bytes, file_type: FileType, options: FileOptions, limits: Limits
) -> Workbook:
    """Read ``data`` as ``file_type`` in the current process (the sandbox calls this).

    ``PP_XML`` is flattened into typed tables by ``app.imports.pp.reader`` (SPEC 6.1); the
    importer in ``app.imports.pp`` interprets them.
    """
    if file_type is FileType.PP_XML:
        from app.imports.pp.reader import read_pp_workbook

        return read_pp_workbook(data, limits)
    reader_cls = _READERS.get(file_type)
    if reader_cls is None:
        raise unsupported("not_tabular")
    if len(data) > limits.max_bytes:
        raise limit_error("bytes")
    return reader_cls().read(data, options, limits)
