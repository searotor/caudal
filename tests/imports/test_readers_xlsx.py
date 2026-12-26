"""XLSX reader: exact decimals, dates, formulas, hostile archives (SUB-D1, SUB-T1, SUB-T2)."""

from __future__ import annotations

import io
import zipfile
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

import pytest

from app.imports.readers import read_workbook
from app.imports.types import (
    FileLimitExceeded,
    FileOptions,
    FileType,
    ImportError_,
    Limits,
    SheetSelector,
    UnsupportedFile,
)
from tests.imports.builders import STYLES_DATE, c, inline, make_xlsx, row, sheet_xml

LIMITS = Limits()
OPTS = FileOptions()


def xlsx_read(data: bytes, opts: FileOptions = OPTS, limits: Limits = LIMITS):
    return read_workbook(data, FileType.XLSX, opts, limits)


def test_values_types_and_exact_decimals() -> None:
    body = row(
        1,
        c("A1", "0", t="s"),
        c("B1", "0.1"),
        c("C1", "1.10"),
        c("D1", "0.30000000000000004"),
        c("E1", "1"),
        c("F1", "1", t="b"),
        inline("G1", "inline"),
        c("H1", "text", t="str"),
        c("I1", "#N/A", t="e"),
    ) + row(
        3,
        c("B3", "-1.5E-3"),
        c("C3", "1E999999"),
        c("D3", "NaN"),
        c("E3", "1234.5600000000001"),
        c("F3", "-45.299999999999997"),
    )
    book = xlsx_read(make_xlsx({"Main": sheet_xml(body)}, shared=["shared"]))
    sheet = book.sheets[0]
    assert sheet.name == "Main"
    assert sheet.rows[0] == (
        "shared",
        Decimal("0.1"),
        Decimal("1.10"),
        Decimal("0.3"),  # an IEEE double: 15 significant digits, as in Excel and XLS
        Decimal(1),
        True,
        "inline",
        "text",
    )
    assert str(sheet.rows[0][1]) == "0.1"
    assert sheet.rows[1] == ()
    assert sheet.rows[2][1] == Decimal("-0.0015")
    assert sheet.rows[2][2] == "1E999999"  # absurd exponent stays text, never a Decimal
    assert sheet.rows[2][3] == "NaN"
    assert sheet.rows[2][4] == Decimal("1234.56")  # 17-digit serialization of a double
    assert sheet.rows[2][5] == Decimal("-45.3")
    assert book.warnings == ()


def test_dates_by_number_format() -> None:
    serial = (date(2024, 3, 15) - date(1899, 12, 30)).days
    body = row(
        1,
        c("A1", str(serial), s=1),
        c("B1", f"{serial}.5", s=2),
        c("C1", str(serial), s=0),
        c("D1", str(serial), s=3),
        c("E1", "0.5", s=1),
        c("F1", "59", s=1),
    )
    cells = xlsx_read(make_xlsx({"S": sheet_xml(body)}, styles=STYLES_DATE)).sheets[0].rows[0]
    assert cells[0] == date(2024, 3, 15)
    assert cells[1] == datetime(2024, 3, 15, 12, 0)
    assert cells[2] == Decimal(serial)
    assert cells[3] == Decimal(serial)
    assert cells[4] == Decimal("0.5")  # time-only stays a number
    assert cells[5] == date(1900, 2, 28)


def test_date1904_workbook() -> None:
    body = row(1, c("A1", "0", s=1), c("B1", "1", s=1))
    cells = (
        xlsx_read(make_xlsx({"S": sheet_xml(body)}, styles=STYLES_DATE, date1904=True))
        .sheets[0]
        .rows[0]
    )
    assert cells == (Decimal(0), date(1904, 1, 2))


def test_formulas_are_never_evaluated() -> None:
    body = row(
        1,
        c("A1", "2", f="1+1"),
        c("B1", None, f='HYPERLINK("http://x.invalid","x")'),
        c("C1", "=cmd|' /C calc'!A0", t="str"),
        inline("D1", "+SUM(A1)"),
    )
    book = xlsx_read(make_xlsx({"S": sheet_xml(body)}))
    assert book.sheets[0].rows[0] == (Decimal(2), None, "=cmd|' /C calc'!A0", "+SUM(A1)")
    assert book.warnings == ("W_FORMULA_NOT_EVALUATED",)


def test_merged_cells_and_sparse_rows() -> None:
    body = row(2, c("B2", "x", t="str")) + row(5, c("A5", "1"))
    sheet = xlsx_read(make_xlsx({"S": sheet_xml(body, merges=["B2:C3", "A5"])})).sheets[0]
    assert sheet.rows == ((), (None, "x"), (), (), (Decimal(1),))
    assert sheet.merged == ((1, 1, 2, 2), (4, 0, 4, 0))


def test_sheet_selection() -> None:
    book = make_xlsx(
        [
            ("Cartera 1", sheet_xml(row(1, c("A1", "1")))),
            ("cartera 2", sheet_xml(row(1, c("A1", "2")))),
            ("Other", sheet_xml("")),
        ]
    )
    assert xlsx_read(book).sheets[0].name == "Cartera 1"
    by_name = xlsx_read(book, FileOptions(sheets=SheetSelector(name="OTHER")))
    assert [s.name for s in by_name.sheets] == ["Other"]
    prefix = xlsx_read(book, FileOptions(sheets=SheetSelector(name_starts_with="CARTERA")))
    assert [s.rows[0][0] for s in prefix.sheets] == [Decimal(1), Decimal(2)]
    assert len(xlsx_read(book, FileOptions(sheets=SheetSelector(all=True))).sheets) == 3
    for bad in (SheetSelector(index=3), SheetSelector(name="nope")):
        with pytest.raises(ImportError_) as exc:
            xlsx_read(book, FileOptions(sheets=bad))
        assert exc.value.code == "E_SHEET_NOT_FOUND"


# --------------------------------------------------------------------------- limits


def test_row_column_sheet_and_cell_limits() -> None:
    wide = make_xlsx({"S": sheet_xml(row(1, *[c(f"{chr(65 + i)}1", "1") for i in range(6)]))})
    with pytest.raises(FileLimitExceeded):
        xlsx_read(wide, limits=replace(LIMITS, max_columns=5))
    tall = make_xlsx({"S": sheet_xml("".join(row(i, c(f"A{i}", "1")) for i in range(1, 8)))})
    with pytest.raises(FileLimitExceeded):
        xlsx_read(tall, limits=replace(LIMITS, max_rows=5))
    far = make_xlsx({"S": sheet_xml(row(1048576, c("A1048576", "1")))})
    with pytest.raises(FileLimitExceeded):
        xlsx_read(far)
    many = make_xlsx({f"S{i}": sheet_xml("") for i in range(4)})
    with pytest.raises(FileLimitExceeded):
        xlsx_read(many, limits=replace(LIMITS, max_sheets=3))
    long_cell = make_xlsx({"S": sheet_xml(inline("A1", "x" * 4097))})
    with pytest.raises(FileLimitExceeded):
        xlsx_read(long_cell)
    long_shared = make_xlsx({"S": sheet_xml(c("A1", "0", t="s"))}, shared=["x" * 4097])
    with pytest.raises(FileLimitExceeded):
        xlsx_read(long_shared)


# --------------------------------------------------------------------------- hostile archives


def test_zip_bomb_ratio_and_total_size() -> None:
    bomb = make_xlsx({"S": sheet_xml("")}, extra={"xl/junk.bin": b"\x00" * 3_000_000})
    with pytest.raises(FileLimitExceeded):
        xlsx_read(bomb)
    honest = make_xlsx(
        {"S": sheet_xml("")},
        extra={"xl/a.bin": bytes(range(256)) * 40},
        compression=zipfile.ZIP_STORED,
    )
    with pytest.raises(FileLimitExceeded):
        xlsx_read(honest, limits=replace(LIMITS, max_uncompressed_bytes=5000))


def test_sheet_xml_bigger_than_budget_stops_streaming() -> None:
    body = "".join(row(i, c(f"A{i}", "1")) for i in range(1, 400))
    data = make_xlsx({"S": sheet_xml(body)})
    with pytest.raises(FileLimitExceeded):
        xlsx_read(
            data, limits=replace(LIMITS, max_uncompressed_bytes=6000, max_compression_ratio=10_000)
        )


def test_too_many_entries() -> None:
    data = make_xlsx({"S": sheet_xml("")}, extra={f"xl/e{i}.txt": b"x" for i in range(10)})
    with pytest.raises(FileLimitExceeded):
        xlsx_read(data, limits=replace(LIMITS, max_zip_entries=9))


@pytest.mark.parametrize("name", ["../x", "xl/../../x", "/etc/x", "\\evil", "C:/x", "a/../b"])
def test_hostile_entry_names(name: str) -> None:
    data = make_xlsx({"S": sheet_xml("")}, extra={name: b"x"})
    with pytest.raises(UnsupportedFile):
        xlsx_read(data)


def test_encrypted_entry_rejected() -> None:
    data = bytearray(make_xlsx({"S": sheet_xml("")}))
    idx = data.index(b"PK\x01\x02")
    data[idx + 8] |= 0x01  # general purpose flag bit 0 = encrypted
    with pytest.raises(UnsupportedFile):
        xlsx_read(bytes(data))


@pytest.mark.filterwarnings("ignore:Duplicate name")
def test_duplicate_names_and_missing_parts() -> None:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("xl/workbook.xml", "<workbook/>")
        zf.writestr("xl/workbook.xml", "<workbook/>")
    with pytest.raises(UnsupportedFile):
        xlsx_read(out.getvalue())
    with pytest.raises(UnsupportedFile):
        xlsx_read(b"PK\x03\x04garbage")


def test_unsupported_compression_method() -> None:
    data = make_xlsx(
        {"S": sheet_xml("")}, extra={"xl/b.bin": b"x" * 50}, compression=zipfile.ZIP_STORED
    )
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w") as dst:
        for info in src.infolist():
            dst.writestr(
                info,
                src.read(info),
                compress_type=zipfile.ZIP_BZIP2
                if info.filename == "xl/b.bin"
                else info.compress_type,
            )
    with pytest.raises(UnsupportedFile):
        xlsx_read(out.getvalue())


@pytest.mark.parametrize(
    "prolog",
    [
        '<!DOCTYPE s [<!ENTITY a "boom">]>',
        '<!DOCTYPE s [<!ENTITY a SYSTEM "file:///etc/passwd">]>',
        '<!DOCTYPE s [<!ENTITY a "x"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;">]>',
    ],
)
def test_xml_entities_are_refused(prolog: str) -> None:
    body = sheet_xml(inline("A1", "&a;")).replace("<worksheet", prolog + "<worksheet", 1)
    body = body.replace('<?xml version="1.0"?>', '<?xml version="1.0"?>', 1)
    with pytest.raises(UnsupportedFile):
        xlsx_read(make_xlsx({"S": body}))


def test_entities_in_workbook_part_are_refused() -> None:
    data = make_xlsx({"S": sheet_xml("")})
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w") as dst:
        for info in src.infolist():
            raw = src.read(info)
            if info.filename == "xl/workbook.xml":
                raw = b'<!DOCTYPE w [<!ENTITY a "b">]>' + raw.replace(b'name="S"', b'name="&a;"')
            dst.writestr(info, raw)
    with pytest.raises(UnsupportedFile):
        xlsx_read(out.getvalue())


def test_external_target_and_missing_sheet_part() -> None:
    data = make_xlsx({"S": sheet_xml("")})
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w") as dst:
        for info in src.infolist():
            raw = src.read(info)
            if info.filename.endswith("workbook.xml.rels"):
                raw = raw.replace(b"worksheets/sheet1.xml", b"../../outside.xml")
            dst.writestr(info, raw)
    with pytest.raises(UnsupportedFile):
        xlsx_read(out.getvalue())
