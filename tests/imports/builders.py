"""Invented file builders for the reader tests (no real data; nothing read from disk).

``make_xlsx`` writes raw OOXML parts so tests control formulas, styles and hostile parts;
``make_xls`` assembles a minimal BIFF8 workbook inside an OLE2 container by hand (no writer
library is available).
"""

from __future__ import annotations

import io
import struct
import zipfile
from collections.abc import Mapping, Sequence
from xml.sax.saxutils import escape

# --------------------------------------------------------------------------- XLSX

CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="xml" ContentType="application/xml"/></Types>'
)
NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
RNS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

STYLES_DATE = (
    f'<styleSheet xmlns="{NS}">'
    '<numFmts count="1"><numFmt numFmtId="164" formatCode="dd/mm/yyyy hh:mm"/></numFmts>'
    '<cellXfs count="4"><xf numFmtId="0"/><xf numFmtId="14"/><xf numFmtId="164"/>'
    '<xf numFmtId="4"/></cellXfs></styleSheet>'
)


def sheet_xml(body: str, merges: Sequence[str] = ()) -> str:
    merge = ""
    if merges:
        merge = (
            f'<mergeCells count="{len(merges)}">'
            + "".join(f'<mergeCell ref="{m}"/>' for m in merges)
            + "</mergeCells>"
        )
    return f'<?xml version="1.0"?><worksheet xmlns="{NS}"><sheetData>{body}</sheetData>{merge}</worksheet>'


def c(
    ref: str,
    v: str | None = None,
    *,
    t: str | None = None,
    s: int | None = None,
    f: str | None = None,
) -> str:
    attrs = f' r="{ref}"' + (f' t="{t}"' if t else "") + (f' s="{s}"' if s is not None else "")
    inner = (f"<f>{escape(f)}</f>" if f is not None else "") + (
        f"<v>{escape(v)}</v>" if v is not None else ""
    )
    return f"<c{attrs}>{inner}</c>"


def inline(ref: str, text: str) -> str:
    return f'<c r="{ref}" t="inlineStr"><is><t>{escape(text)}</t></is></c>'


def row(n: int, *cells: str) -> str:
    return f'<row r="{n}">{"".join(cells)}</row>'


def make_xlsx(
    sheets: Mapping[str, str] | Sequence[tuple[str, str]],
    *,
    shared: Sequence[str] = (),
    styles: str | None = None,
    date1904: bool = False,
    extra: Mapping[str, bytes] | None = None,
    compression: int = zipfile.ZIP_DEFLATED,
) -> bytes:
    items = list(sheets.items()) if isinstance(sheets, Mapping) else list(sheets)
    wb_sheets = "".join(
        f'<sheet name="{escape(n)}" sheetId="{i + 1}" r:id="rId{i + 1}"/>'
        for i, (n, _) in enumerate(items)
    )
    pr = '<workbookPr date1904="1"/>' if date1904 else ""
    workbook = f'<workbook xmlns="{NS}" xmlns:r="{RNS}">{pr}<sheets>{wb_sheets}</sheets></workbook>'
    rels = "".join(
        f'<Relationship Id="rId{i + 1}" Type="x" Target="worksheets/sheet{i + 1}.xml"/>'
        for i in range(len(items))
    )
    rels_xml = f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{rels}</Relationships>'
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression) as zf:
        zf.writestr("[Content_Types].xml", CONTENT_TYPES)
        zf.writestr("xl/workbook.xml", workbook)
        zf.writestr("xl/_rels/workbook.xml.rels", rels_xml)
        for i, (_, body) in enumerate(items):
            zf.writestr(f"xl/worksheets/sheet{i + 1}.xml", body)
        if shared:
            sis = "".join(f"<si><t>{escape(s)}</t></si>" for s in shared)
            zf.writestr("xl/sharedStrings.xml", f'<sst xmlns="{NS}">{sis}</sst>')
        if styles:
            zf.writestr("xl/styles.xml", styles)
        for name, data in (extra or {}).items():
            zf.writestr(name, data)
    return out.getvalue()


# --------------------------------------------------------------------------- XLS (BIFF8 in OLE2)

END = 0xFFFFFFFE
FREE = 0xFFFFFFFF
XlsCell = str | float | bool | None


def _rec(rid: int, data: bytes = b"") -> bytes:
    return struct.pack("<HH", rid, len(data)) + data


def _bof(kind: int) -> bytes:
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


def make_xls(
    rows: Sequence[Sequence[XlsCell]],
    *,
    dates: Sequence[tuple[int, int]] = (),
    merged: Sequence[tuple[int, int, int, int]] = (),
    date1904: bool = False,
    sheet_name: str = "Sheet1",
) -> bytes:
    """Rows of str/float/bool/None. Cells listed in ``dates`` (row, col) get the date style.

    ``merged`` are inclusive (first_row, last_row, first_col, last_col) as BIFF stores them.
    """
    font = _rec(
        0x0031,
        struct.pack("<HHHHHBBBB", 200, 0, 0x7FFF, 400, 0, 0, 0, 0, 0) + bytes([5, 0]) + b"Arial",
    )
    globals_pre = (
        _bof(0x0005)
        + _rec(0x0042, struct.pack("<H", 1200))
        + _rec(0x0022, struct.pack("<H", 1 if date1904 else 0))
        + font
        + _xf(0, 0, True)
        + _xf(0, 0, False)
        + _xf(0, 14, False)
    )
    name = sheet_name.encode("latin-1")
    boundsheet_len = 4 + 8 + len(name)
    globals_len = len(globals_pre) + boundsheet_len + 4  # + EOF record
    boundsheet = _rec(0x0085, struct.pack("<IBBBB", globals_len, 0, 0, len(name), 0) + name)
    book = globals_pre + boundsheet + _rec(0x000A)
    assert len(book) == globals_len
    ncols = max((len(r) for r in rows), default=0)
    sheet = _bof(0x0010) + _rec(0x0200, struct.pack("<IIHHH", 0, len(rows), 0, ncols, 0))
    date_cells = set(dates)
    for r, values in enumerate(rows):
        for col, value in enumerate(values):
            if value is None:
                continue
            if isinstance(value, bool):
                sheet += _rec(0x0205, struct.pack("<HHHBB", r, col, 1, int(value), 0))
            elif isinstance(value, float):
                xf = 2 if (r, col) in date_cells else 1
                sheet += _rec(0x0203, struct.pack("<HHHd", r, col, xf, value))
            else:
                raw = value.encode("latin-1")
                sheet += _rec(0x0204, struct.pack("<HHHHB", r, col, 1, len(raw), 0) + raw)
    if merged:
        sheet += _rec(
            0x00E5,
            struct.pack("<H", len(merged)) + b"".join(struct.pack("<HHHH", *m) for m in merged),
        )
    sheet += _rec(0x000A)
    stream = book + sheet
    padded = stream.ljust(max(4096, -(-len(stream) // 512) * 512), b"\x00")
    return _ole2(padded, len(padded))


def _ole2(stream: bytes, size: int) -> bytes:
    n = len(stream) // 512
    assert n <= 126
    header = bytearray(512)
    header[0:8] = bytes.fromhex("D0CF11E0A1B11AE1")
    struct.pack_into("<HHHHH", header, 24, 0x3E, 3, 0xFFFE, 9, 6)
    struct.pack_into(
        "<IIIII", header, 40, 0, 1, 1, 0, 4096
    )  # dir sectors, FAT sectors, first dir, txn, cutoff
    struct.pack_into("<IIII", header, 60, END, 0, END, 0)  # miniFAT start/count, DIFAT start/count
    struct.pack_into("<109I", header, 76, 0, *([FREE] * 108))
    fat = [0xFFFFFFFD, END] + [i + 3 if i < n - 1 else END for i in range(n)]
    fat += [FREE] * (128 - len(fat))
    fat_sector = struct.pack("<128I", *fat)

    def entry(name: str, kind: int, child: int, start: int, length: int) -> bytes:
        raw = name.encode("utf-16-le")
        return (
            raw.ljust(64, b"\x00")
            + struct.pack("<HBB", len(raw) + 2 if name else 0, kind, 1)
            + struct.pack("<III", FREE, FREE, child)
            + bytes(16 + 4 + 16)
            + struct.pack("<IQ", start, length)
        )

    directory = entry("Root Entry", 5, 1, END, 0) + entry("Workbook", 2, FREE, 2, size)
    directory += entry("", 0, FREE, 0, 0).replace(b"\x01", b"\x00", 1) * 2
    directory = directory.ljust(512, b"\x00")
    return bytes(header) + fat_sector + directory + stream
