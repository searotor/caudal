"""A minimal XLSX writer (SPEC 5.11): one sheet, inline strings, numbers and dates (0.1.0.dev14:
a date is a serial number with the built-in date format, so spreadsheets sort and filter it).

No formulas, computed styles, macros or external relationships, and no dependency. Text is
escaped as XML; characters that XML 1.0 cannot carry are removed. The caller protects text
against formula injection (`app/reports/export.py`).
"""

from __future__ import annotations

import io
import re
import time
import zipfile
from collections.abc import Iterable, Sequence
from datetime import date
from decimal import Decimal
from itertools import chain, islice
from typing import Final

_ILLEGAL: Final = re.compile("[^\t\n\r -\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")
_HEAD: Final = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
_MAIN: Final = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL: Final = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PACKAGE: Final = "http://schemas.openxmlformats.org/package/2006"
_DOC: Final = "application/vnd.openxmlformats-officedocument.spreadsheetml"

_CONTENT_TYPES: Final = (
    f'{_HEAD}<Types xmlns="{_PACKAGE}/content-types">'
    '<Default Extension="rels" '
    'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    f'<Override PartName="/xl/workbook.xml" ContentType="{_DOC}.sheet.main+xml"/>'
    f'<Override PartName="/xl/worksheets/sheet1.xml" ContentType="{_DOC}.worksheet+xml"/>'
    f'<Override PartName="/xl/styles.xml" ContentType="{_DOC}.styles+xml"/>'
    "</Types>"
)
_ROOT_RELS: Final = (
    f'{_HEAD}<Relationships xmlns="{_PACKAGE}/relationships">'
    f'<Relationship Id="rId1" Type="{_REL}/officeDocument" Target="xl/workbook.xml"/>'
    "</Relationships>"
)
_WORKBOOK: Final = (
    f'{_HEAD}<workbook xmlns="{_MAIN}" xmlns:r="{_REL}"><sheets>'
    '<sheet name="Caudal" sheetId="1" r:id="rId1"/></sheets></workbook>'
)
_WORKBOOK_RELS: Final = (
    f'{_HEAD}<Relationships xmlns="{_PACKAGE}/relationships">'
    f'<Relationship Id="rId1" Type="{_REL}/worksheet" Target="worksheets/sheet1.xml"/>'
    f'<Relationship Id="rId2" Type="{_REL}/styles" Target="styles.xml"/>'
    "</Relationships>"
)
# Style 1 = the built-in date format 14 (shown in the locale of the spreadsheet).
_STYLES: Final = (
    f'{_HEAD}<styleSheet xmlns="{_MAIN}">'
    '<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
    '<fills count="2"><fill><patternFill patternType="none"/></fill>'
    '<fill><patternFill patternType="gray125"/></fill></fills>'
    '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
    '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
    '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
    '<xf numFmtId="14" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
    "</cellXfs></styleSheet>"
)
_EPOCH: Final = date(1899, 12, 30)
_SPECIAL: Final = re.compile('[&<>"\r]')


def _escape(text: str) -> str:
    """XML text: the markup characters and the carriage return (a parser would turn it into a
    line feed)."""
    if not _SPECIAL.search(text):
        return text
    for char, entity in (
        ("&", "&amp;"),
        ("<", "&lt;"),
        (">", "&gt;"),
        ('"', "&quot;"),
        ("\r", "&#13;"),
    ):
        text = text.replace(char, entity)
    return text


def _column(index: int) -> str:
    letters = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


def _cell(ref: str, value: str | Decimal | date) -> str:
    if isinstance(value, date):
        return f'<c r="{ref}" s="1"><v>{(value - _EPOCH).days}</v></c>'
    if isinstance(value, Decimal):
        return f'<c r="{ref}"><v>{format(value, "f")}</v></c>'
    text = _escape(_ILLEGAL.sub("", value)) if value else ""
    return f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>'


CHUNK_ROWS: Final = 1000


def write_entry(
    archive: zipfile.ZipFile, name: str, head: str, rows: Iterable[str], tail: str
) -> None:
    """One compressed entry written in blocks of rows, so that memory follows the size of a block
    and not the number of rows (audit H-3)."""
    info = zipfile.ZipInfo(name, date_time=time.localtime()[:6])
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o600 << 16
    with archive.open(info, "w") as entry:
        entry.write(head.encode())
        remaining = iter(rows)
        while block := "".join(islice(remaining, CHUNK_ROWS)):
            entry.write(block.encode())
        entry.write(tail.encode())


def write_xlsx(header: Sequence[str], rows: Sequence[Sequence[str | Decimal | date]]) -> bytes:
    width = max(len(header), max((len(row) for row in rows), default=0))
    columns = [_column(c) for c in range(width)]  # computed once, not once per cell
    lines = (
        f'<row r="{r}">'
        + "".join(_cell(f"{columns[c]}{r}", v) for c, v in enumerate(row))
        + "</row>"
        for r, row in enumerate(chain([header], rows), start=1)
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", _CONTENT_TYPES)
        archive.writestr("_rels/.rels", _ROOT_RELS)
        archive.writestr("xl/workbook.xml", _WORKBOOK)
        archive.writestr("xl/_rels/workbook.xml.rels", _WORKBOOK_RELS)
        write_entry(
            archive,
            "xl/worksheets/sheet1.xml",
            f'{_HEAD}<worksheet xmlns="{_MAIN}"><sheetData>',
            lines,
            "</sheetData></worksheet>",
        )
        archive.writestr("xl/styles.xml", _STYLES)
    return buffer.getvalue()
