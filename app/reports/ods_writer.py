"""A minimal ODS writer (0.1.0.dev15): one sheet with text, numbers and dates, no dependency.

No formulas, scripts, macros or links. Text is escaped as XML and characters that XML 1.0
cannot carry are removed. The caller protects text against formula injection
(`app/reports/export.py`).
"""

from __future__ import annotations

import io
import zipfile
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from itertools import chain
from typing import Final

from app.reports.xlsx_writer import _ILLEGAL, _escape, write_entry

MIMETYPE: Final = "application/vnd.oasis.opendocument.spreadsheet"
_HEAD: Final = '<?xml version="1.0" encoding="UTF-8"?>'
_NS: Final = (
    'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
    'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
    'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
    'xmlns:number="urn:oasis:names:tc:opendocument:xmlns:datastyle:1.0" '
    'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
    'office:version="1.2"'
)
_MANIFEST: Final = (
    f"{_HEAD}"
    '<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" '
    'manifest:version="1.2">'
    f'<manifest:file-entry manifest:full-path="/" manifest:media-type="{MIMETYPE}"/>'
    '<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>'
    "</manifest:manifest>"
)
# A date style so the cells show as dates in the locale of the spreadsheet.
_STYLES: Final = (
    "<office:automatic-styles>"
    '<number:date-style style:name="N1" number:automatic-order="true">'
    '<number:year number:style="long"/><number:text>-</number:text>'
    '<number:month number:style="long"/><number:text>-</number:text>'
    '<number:day number:style="long"/></number:date-style>'
    '<style:style style:name="ce1" style:family="table-cell" style:data-style-name="N1"/>'
    "</office:automatic-styles>"
)


def _cell(value: str | Decimal | date) -> str:
    if isinstance(value, date):
        iso = value.isoformat()
        return (
            '<table:table-cell table:style-name="ce1" office:value-type="date" '
            f'office:date-value="{iso}"><text:p>{iso}</text:p></table:table-cell>'
        )
    if isinstance(value, Decimal):
        text = format(value, "f")
        return (
            f'<table:table-cell office:value-type="float" office:value="{text}">'
            f"<text:p>{text}</text:p></table:table-cell>"
        )
    if value == "":
        return "<table:table-cell/>"
    text = _escape(_ILLEGAL.sub("", value))
    return (
        f'<table:table-cell office:value-type="string"><text:p>{text}</text:p></table:table-cell>'
    )


def write_ods(header: Sequence[str], rows: Sequence[Sequence[str | Decimal | date]]) -> bytes:
    body = (
        "<table:table-row>" + "".join(_cell(v) for v in row) + "</table:table-row>"
        for row in chain([header], rows)
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        # The mimetype goes first and uncompressed (ODF 1.2, 3.3).
        archive.writestr(zipfile.ZipInfo("mimetype"), MIMETYPE, compress_type=zipfile.ZIP_STORED)
        archive.writestr("META-INF/manifest.xml", _MANIFEST)
        write_entry(
            archive,
            "content.xml",
            f"{_HEAD}<office:document-content {_NS}>{_STYLES}<office:body><office:spreadsheet>"
            '<table:table table:name="Caudal">',
            body,
            "</table:table></office:spreadsheet></office:body></office:document-content>",
        )
    return buffer.getvalue()
