"""Hand-written binary and OOXML writers for invented files (standard library only).

``biff8_sheet`` writes one worksheet as a BIFF8 workbook (the binary ``.xls`` format of Excel 97
to 2003) and ``ole2_container`` wraps the workbook stream in an OLE2 compound file. ``xlsx_package``
writes a minimal OOXML workbook with one or more sheets. Everything is written byte by byte: ZIP
entries are stored (not deflated) with fixed timestamps, so the output does not depend on zlib or
on the platform. BIFF8 stores numbers as IEEE doubles by definition of the format; the callers pass
``Decimal`` values with two or four decimals, which round-trip exactly through ``repr``.

Cell values: ``None`` (empty), ``str`` (text), ``Decimal`` or ``int`` (number) and ``date``
(date, written with a date style).

Used by the demo generator, by the CI of the community catalog and by «Prepare for the
community», which all build workbooks in memory from invented text. Nothing here reads a file.
"""

from __future__ import annotations

import io
import struct
import zipfile
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from html import escape as _html_escape

Cell = str | Decimal | int | date | None
Row = Sequence[Cell]

FIXED_ZIP_TIME = (2021, 1, 1, 0, 0, 0)
_BIFF_EPOCH = date(1899, 12, 30)
_END = 0xFFFFFFFE
_FREE = 0xFFFFFFFF
_SECTOR = 512
_MIN_STREAM = 4096  # below this size OLE2 would keep the stream in the mini stream
_CODEPAGE = 1252


def xml_escape(text: str) -> str:
    """Text or attribute value for XML: ``&``, ``<``, ``>`` and both quotes escaped."""
    return _html_escape(text, quote=True)


# ---------------------------------------------------------------------------
# BIFF8 worksheet (record stream).
# ---------------------------------------------------------------------------


def _rec(record_id: int, data: bytes = b"") -> bytes:
    if len(data) > 8224:  # pragma: no cover - the writer never builds such records
        raise ValueError("BIFF record too long")
    return struct.pack("<HH", record_id, len(data)) + data


def _bof(kind: int) -> bytes:
    # version BIFF8 (0x0600), substream type, build 3515, build year 1996, file history, lowest ver
    return _rec(0x0809, struct.pack("<HHHHII", 0x0600, kind, 0x0DBB, 0x07CC, 0, 6))


def _xf(font: int, fmt: int, style: bool) -> bytes:
    return _rec(
        0x00E0,
        struct.pack(
            "<HHHBBBBIIH",
            font,
            fmt,
            0xFFF5 if style else 0x0001,
            0,
            0,
            0,
            0xFC if style else 0,
            0,
            0,
            0,
        ),
    )


def _text(value: str) -> bytes:
    raw = value.encode("cp1252", errors="strict")
    if len(raw) > 32000:
        raise ValueError("cell text too long for one record")
    return raw


def _date_serial(value: date) -> Decimal:
    return Decimal((value - _BIFF_EPOCH).days)


def biff8_sheet(rows: Sequence[Row], *, sheet_name: str) -> bytes:
    """Return the BIFF8 workbook stream (globals + one worksheet) for ``rows``.

    Row and column indexes start at 0 in the file. A ``date`` cell uses the date style (XF 2).
    """
    font = _rec(
        0x0031,
        struct.pack("<HHHHHBBBB", 200, 0, 0x7FFF, 400, 0, 0, 0, 0, 0) + bytes([5, 0]) + b"Arial",
    )
    globals_pre = (
        _bof(0x0005)
        + _rec(0x0042, struct.pack("<H", _CODEPAGE))
        + _rec(0x0022, struct.pack("<H", 0))  # 1900 date system
        + font
        + _xf(0, 0, True)
        + _xf(0, 0, False)
        + _xf(0, 14, False)
    )
    name = _text(sheet_name)
    if len(name) > 31:
        raise ValueError("sheet name longer than 31 characters")
    boundsheet_len = 4 + 8 + len(name)
    globals_len = len(globals_pre) + boundsheet_len + 4  # the 4 bytes are the EOF record
    boundsheet = _rec(0x0085, struct.pack("<IBBBB", globals_len, 0, 0, len(name), 0) + name)
    book = globals_pre + boundsheet + _rec(0x000A)
    if len(book) != globals_len:  # pragma: no cover - the lengths above are fixed
        raise ValueError("BIFF globals length")

    ncols = max((len(r) for r in rows), default=0)
    sheet = _bof(0x0010) + _rec(0x0200, struct.pack("<IIHHH", 0, len(rows), 0, ncols, 0))
    for r, values in enumerate(rows):
        for col, value in enumerate(values):
            if value is None or value == "":
                continue
            if isinstance(value, date):
                sheet += _rec(0x0203, struct.pack("<HHHd", r, col, 2, float(_date_serial(value))))
            elif isinstance(value, (Decimal, int)) and not isinstance(value, bool):
                number = float(value)
                sheet += _rec(0x0203, struct.pack("<HHHd", r, col, 1, number))
            else:
                raw = _text(str(value))
                sheet += _rec(0x0204, struct.pack("<HHHHB", r, col, 1, len(raw), 0) + raw)
    sheet += _rec(0x000A)
    return book + sheet


def ole2_container(stream: bytes) -> bytes:
    """Wrap a workbook stream in an OLE2 compound file (512-byte sectors, one directory)."""
    size = len(stream)
    padded = stream.ljust(max(_MIN_STREAM, -(-size // _SECTOR) * _SECTOR), b"\x00")
    n = len(padded) // _SECTOR
    nfat = 1
    while nfat * 128 < nfat + 1 + n:  # FAT entries cover the FAT, the directory and the stream
        nfat += 1
    if nfat > 109:  # pragma: no cover - the demo never writes files this large
        raise ValueError("stream too large for the header DIFAT")
    dir_sector = nfat
    first_stream = nfat + 1

    fat = [0xFFFFFFFD] * nfat + [_END]
    fat += [first_stream + i + 1 if i < n - 1 else _END for i in range(n)]
    fat += [_FREE] * (nfat * 128 - len(fat))

    header = bytearray(_SECTOR)
    header[0:8] = bytes.fromhex("D0CF11E0A1B11AE1")
    struct.pack_into("<HHHHH", header, 24, 0x3E, 3, 0xFFFE, 9, 6)
    struct.pack_into("<IIIII", header, 40, 0, nfat, dir_sector, 0, _MIN_STREAM)
    struct.pack_into("<IIII", header, 60, _END, 0, _END, 0)
    difat = list(range(nfat)) + [_FREE] * (109 - nfat)
    struct.pack_into("<109I", header, 76, *difat)

    def entry(name: str, kind: int, child: int, start: int, length: int) -> bytes:
        raw = name.encode("utf-16-le")
        name_field = raw + b"\x00\x00" if name else b""
        return (
            name_field.ljust(64, b"\x00")
            + struct.pack("<HBB", len(raw) + 2 if name else 0, kind, 1)
            + struct.pack("<III", _FREE, _FREE, child)
            + bytes(16 + 4 + 16)  # class id, state bits, created time
            + struct.pack("<IQ", start, length)
        )

    directory = (
        entry("Root Entry", 5, 1, _END, 0)
        + entry("Workbook", 2, _FREE, first_stream, size if size >= _MIN_STREAM else _MIN_STREAM)
        + entry("", 0, _FREE, 0, 0)
        + entry("", 0, _FREE, 0, 0)
    )
    fat_bytes = struct.pack(f"<{len(fat)}I", *fat)
    return bytes(header) + fat_bytes + directory + padded


def xls_bytes(rows: Sequence[Row], *, sheet_name: str) -> bytes:
    """A complete ``.xls`` (BIFF8 in OLE2) file with one worksheet."""
    return ole2_container(biff8_sheet(rows, sheet_name=sheet_name))


# ---------------------------------------------------------------------------
# XLSX (OOXML) with one or more sheets; merged cells; inline strings.
# ---------------------------------------------------------------------------


def _col_letter(index: int) -> str:
    """0-based column index to Excel letters (A, B, ..., Z, AA, ...)."""
    letters = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


def xlsx_sheet_xml(rows: Sequence[Row], merges: Sequence[str] = ()) -> str:
    """SpreadsheetML for one sheet. Dates are written as text (ISO) to keep the XML simple."""
    row_xml: list[str] = []
    for r, values in enumerate(rows, start=1):
        cells: list[str] = []
        for c, value in enumerate(values):
            if value is None or value == "":
                continue
            ref = f"{_col_letter(c)}{r}"
            if isinstance(value, Decimal):
                cells.append(f'<c r="{ref}"><v>{format(value, "f")}</v></c>')
            elif isinstance(value, int) and not isinstance(value, bool):
                cells.append(f'<c r="{ref}"><v>{value}</v></c>')
            else:
                text = value.isoformat() if isinstance(value, date) else str(value)
                cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{xml_escape(text)}</t></is></c>')
        row_xml.append(f'<row r="{r}">{"".join(cells)}</row>')
    merge_xml = ""
    if merges:
        merge_xml = (
            f'<mergeCells count="{len(merges)}">'
            + "".join(f'<mergeCell ref="{m}"/>' for m in merges)
            + "</mergeCells>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{''.join(row_xml)}</sheetData>{merge_xml}</worksheet>"
    )


def xlsx_package(sheets: Sequence[tuple[str, str]]) -> bytes:
    """Minimal OOXML package with the given ``(sheet name, sheet XML)`` pairs, stored ZIP."""
    overrides = "".join(
        f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/'
        'vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        for i in range(1, len(sheets) + 1)
    )
    wb_sheets = "".join(
        f'<sheet name="{xml_escape(name)}" sheetId="{i}" r:id="rId{i}"/>'
        for i, (name, _) in enumerate(sheets, start=1)
    )
    rels = "".join(
        f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/'
        f'2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>'
        for i in range(1, len(sheets) + 1)
    )
    style_rid = len(sheets) + 1
    parts = [
        (
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
            'relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.'
            'openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            f"{overrides}"
            '<Override PartName="/xl/styles.xml" ContentType="application/vnd.'
            'openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
            '<Override PartName="/docProps/core.xml" ContentType="application/vnd.'
            'openxmlformats-package.core-properties+xml"/>'
            "</Types>",
        ),
        (
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/'
            '2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/'
            'relationships/metadata/core-properties" Target="docProps/core.xml"/>'
            "</Relationships>",
        ),
        (
            "docProps/core.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/'
            'metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" '
            'xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            "<dc:creator>Caudal demo</dc:creator>"
            "<cp:lastModifiedBy>Caudal demo</cp:lastModifiedBy>"
            '<dcterms:created xsi:type="dcterms:W3CDTF">2021-01-01T00:00:00Z</dcterms:created>'
            '<dcterms:modified xsi:type="dcterms:W3CDTF">2025-12-31T00:00:00Z</dcterms:modified>'
            "</cp:coreProperties>",
        ),
        (
            "xl/workbook.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            f"<sheets>{wb_sheets}</sheets></workbook>",
        ),
        (
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f"{rels}"
            f'<Relationship Id="rId{style_rid}" Type="http://schemas.openxmlformats.org/'
            'officeDocument/2006/relationships/styles" Target="styles.xml"/>'
            "</Relationships>",
        ),
        (
            "xl/styles.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
            '<fills count="2"><fill><patternFill patternType="none"/></fill>'
            '<fill><patternFill patternType="gray125"/></fill></fills>'
            '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border>'
            "</borders>"
            '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/>'
            "</cellStyleXfs>"
            '<cellXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
            "</cellXfs>"
            '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
            "</styleSheet>",
        ),
    ]
    parts += [(f"xl/worksheets/sheet{i}.xml", xml) for i, (_, xml) in enumerate(sheets, start=1)]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as archive:
        for name, content in parts:
            info = zipfile.ZipInfo(name, date_time=FIXED_ZIP_TIME)
            info.compress_type = zipfile.ZIP_STORED
            info.create_system = 3
            info.external_attr = 0o644 << 16
            archive.writestr(info, content.encode("utf-8"))
    return buf.getvalue()
