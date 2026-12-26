"""HTML table reader (THREAT_MODEL SUB-T3).

Uses the standard library ``html.parser``: no scripts, no styles, no network, nothing is ever
executed or rendered. Only the text of ``<table>`` cells is kept; each table is one sheet, in
order of opening (a nested table is its own sheet and its text is not part of the outer cell).
``colspan`` / ``rowspan`` become merged ranges; covered cells stay empty.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from typing import ClassVar, Final

from app.imports.readers._common import (
    E_FILE_ENCODING,
    check_text,
    limit_error,
    select_sheets,
    trim_row,
    unsupported,
)
from app.imports.readers.csv_reader import decode_text
from app.imports.types import (
    CellValue,
    FileOptions,
    FileType,
    ImportError_,
    Limits,
    Sheet,
    UnsupportedFile,
    Workbook,
)

_SKIP = frozenset({"script", "style", "noscript", "template"})
_CHUNK = 256 * 1024


def _span(value: str | None, ceiling: int, *, strict: bool) -> int:
    """Parse colspan/rowspan. Over the ceiling: a column span is an error, a row span is clamped
    (a row span past the last row just ends there)."""
    try:
        n = int((value or "1").strip())
    except ValueError:
        return 1
    if strict and n > ceiling:
        raise limit_error("columns")
    return min(max(n, 1), ceiling)


class _Table:
    def __init__(self) -> None:
        self.rows: list[list[CellValue]] = []
        self.merged: list[tuple[int, int, int, int]] = []
        self.row: list[CellValue] | None = None
        self.row_index = -1
        self.cell: list[str] | None = None
        self.cell_attrs: tuple[int, int] = (1, 1)
        self.col = 0
        self.busy: dict[int, int] = {}  # column -> first row index no longer covered by a rowspan


class _TableParser(HTMLParser):
    def __init__(self, limits: Limits) -> None:
        super().__init__(convert_charrefs=True)
        self.limits = limits
        self.tables: list[_Table] = []
        self.stack: list[_Table] = []
        self.skip = 0

    # -- table structure
    def _end_cell(self, table: _Table) -> None:
        if table.cell is None or table.row is None:
            return
        limits = self.limits
        text = check_text(" ".join("".join(table.cell).split()), limits)
        colspan, rowspan = table.cell_attrs
        while table.col in table.busy and table.busy[table.col] > table.row_index:
            table.col += 1
        if table.col + colspan > limits.max_columns:
            raise limit_error("columns")
        if len(table.row) < table.col + 1 and text:
            table.row.extend([None] * (table.col + 1 - len(table.row)))
        if text:
            table.row[table.col] = text
        if colspan > 1 or rowspan > 1:
            table.merged.append(
                (table.row_index, table.col, table.row_index + rowspan - 1, table.col + colspan - 1)
            )
        if rowspan > 1:
            for c in range(table.col, table.col + colspan):
                table.busy[c] = table.row_index + rowspan
        table.col += colspan
        table.cell = None

    def _end_row(self, table: _Table) -> None:
        self._end_cell(table)
        if table.row is not None:
            table.rows.append(table.row)
            table.row = None

    def _start_row(self, table: _Table) -> None:
        self._end_row(table)
        if len(table.rows) >= self.limits.max_rows:
            raise limit_error("rows")
        table.row = []
        table.row_index = len(table.rows)
        table.col = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.skip:
            if tag in _SKIP:
                self.skip += 1
            return
        if tag in _SKIP:
            self.skip = 1
            return
        if tag == "table":
            if len(self.tables) >= self.limits.max_sheets:
                raise limit_error("sheets")
            if len(self.stack) >= self.limits.max_xml_depth:
                raise limit_error("depth")
            table = _Table()
            self.tables.append(table)
            self.stack.append(table)
            return
        if not self.stack:
            return
        table = self.stack[-1]
        if tag == "tr":
            self._start_row(table)
        elif tag in ("td", "th"):
            if table.row is None:
                self._start_row(table)
            self._end_cell(table)
            d = dict(attrs)
            table.cell = []
            table.cell_attrs = (
                _span(d.get("colspan"), self.limits.max_columns, strict=True),
                _span(d.get("rowspan"), self.limits.max_rows, strict=False),
            )
        elif tag == "br" and table.cell is not None:
            table.cell.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if self.skip:
            if tag in _SKIP:
                self.skip -= 1
            return
        if not self.stack:
            return
        table = self.stack[-1]
        if tag in ("td", "th"):
            self._end_cell(table)
        elif tag == "tr":
            self._end_row(table)
        elif tag == "table":
            self._end_row(table)
            self.stack.pop()

    def handle_data(self, data: str) -> None:
        if self.skip or not self.stack:
            return
        table = self.stack[-1]
        if table.cell is not None:
            table.cell.append(data)

    def finish(self) -> list[Sheet]:
        while self.stack:
            self._end_row(self.stack.pop())
        sheets = []
        for i, table in enumerate(self.tables):
            height = len(table.rows)
            merged = tuple((r0, c0, min(r1, height - 1), c1) for r0, c0, r1, c1 in table.merged)
            sheets.append(Sheet(f"table_{i + 1}", tuple(trim_row(r) for r in table.rows), merged))
        return sheets


# Many banks save their ".xls" statements as a web page in ISO-8859-1 / Windows-1252 that
# declares it in a <meta>: the profile does not have to say it.
CHARSET_BYTES: Final = 4096
_CHARSET = re.compile(rb"charset\s{0,5}=\s{0,5}[\"']?([A-Za-z0-9_-]{1,20})", re.IGNORECASE)
_CHARSETS: Final = {
    "utf-8": "utf-8",
    "utf8": "utf-8",
    "windows-1252": "cp1252",
    "cp1252": "cp1252",
    "iso-8859-1": "cp1252",  # what browsers do (WHATWG): the C1 bytes are Windows-1252 letters
    "latin1": "cp1252",
    "latin-1": "cp1252",
    "iso-8859-15": "iso-8859-15",
    "latin-9": "iso-8859-15",
}
_UTF16_BOMS: Final = (b"\xff\xfe", b"\xfe\xff")


def _decode(data: bytes, name: str) -> str | None:
    try:
        return data.decode(name)
    except UnicodeError:
        return None


def decode_html(data: bytes, encoding: str | None) -> str:
    """The text of a page: the profile's encoding when it gives one; else a BOM, the charset
    declared in the first ``CHARSET_BYTES`` (when the page really decodes with it), UTF-8,
    Windows-1252 and finally ISO-8859-1, which never fails."""
    if encoding is not None:
        return decode_text(data, encoding)
    if data.startswith(_UTF16_BOMS):
        text = _decode(data, "utf-16")
        if text is None:
            raise UnsupportedFile(E_FILE_ENCODING)
        return text
    if data.startswith(b"\xef\xbb\xbf"):
        text = _decode(data, "utf-8-sig")
        if text is None:
            raise UnsupportedFile(E_FILE_ENCODING)
        return text
    found = _CHARSET.search(data[:CHARSET_BYTES])
    declared = None if found is None else _CHARSETS.get(found.group(1).decode("ascii").lower())
    for name in (declared, "utf-8", "cp1252"):
        if name is not None:  # a UTF-16 page always has a BOM (handled above)
            text = _decode(data, name)
            if text is not None:
                return text
    return data.decode("iso-8859-1")


class HtmlTableReader:
    file_type: ClassVar[FileType] = FileType.HTML_TABLE

    def read(self, data: bytes, options: FileOptions, limits: Limits) -> Workbook:
        text = decode_html(data, options.encoding)
        if "\x00" in text:  # binary content: like the CSV reader
            raise unsupported("nul")
        parser = _TableParser(limits)
        try:
            for start in range(0, len(text), _CHUNK):
                parser.feed(text[start : start + _CHUNK])
            parser.close()
            sheets = parser.finish()
        except ImportError_:
            raise
        except Exception:  # noqa: BLE001  (html.parser must never leak a raw exception)
            raise unsupported("html") from None
        chosen = select_sheets([s.name for s in sheets], options.sheets, limits)
        return Workbook(FileType.HTML_TABLE, tuple(sheets[i] for i in chosen))
