"""CSV, HTML and type-detection tests with invented content."""

from __future__ import annotations

import io
import zipfile
from dataclasses import replace

import pytest

from app.imports.readers import read_workbook, sniff
from app.imports.types import (
    FileLimitExceeded,
    FileOptions,
    FileType,
    ImportError_,
    Limits,
    SheetSelector,
    UnsupportedFile,
)
from tests.imports.builders import make_xls, make_xlsx, sheet_xml

LIMITS = Limits()
OPTS = FileOptions()


def csv_read(text: str | bytes, opts: FileOptions = OPTS, limits: Limits = LIMITS):
    data = text.encode() if isinstance(text, str) else text
    return read_workbook(data, FileType.CSV, opts, limits)


# --------------------------------------------------------------------------- sniff


def test_sniff_by_content_ignores_names() -> None:
    assert sniff(make_xlsx({"S": sheet_xml("")})[:4096]) is FileType.XLSX
    assert sniff(make_xls([["a"]])[:4096]) is FileType.XLS
    assert sniff(b"\xef\xbb\xbf  \n<html><TABLE><tr>") is FileType.HTML_TABLE
    assert sniff(b'<?xml version="1.0"?>\n<!-- c -->\n<client version="68">') is FileType.PP_XML
    assert sniff(b"date;amount\n2024-01-01;1,5\n") is FileType.CSV
    assert sniff("fecha;importe\ncafé;1\n".encode("cp1252")) is FileType.CSV
    assert sniff(b"\xff\xfed\x00a\x00") is FileType.CSV


@pytest.mark.parametrize(
    "head",
    [
        b"",
        b"PK\x03\x04 but no content types",
        b"<html><body>no table here</body></html>",
        b"<foo><client></client></foo>",
        b"\x00\x01\x02\x03binary",
        b"a,b\x00,c",
    ],
)
def test_sniff_rejects(head: bytes) -> None:
    with pytest.raises(UnsupportedFile):
        sniff(head)


def test_fake_extension_is_irrelevant_and_wrong_reader_fails_cleanly() -> None:
    csv_bytes = b"a,b\n1,2\n"  # imagine it uploaded as report.xlsx
    assert sniff(csv_bytes) is FileType.CSV
    for kind in (FileType.XLSX, FileType.XLS):
        with pytest.raises(UnsupportedFile):
            read_workbook(csv_bytes, kind, OPTS, LIMITS)
    with pytest.raises(UnsupportedFile):
        read_workbook(make_xlsx({"S": sheet_xml("")}), FileType.XLS, OPTS, LIMITS)
    with pytest.raises(UnsupportedFile):
        read_workbook(b"x", FileType.PP_XML, OPTS, LIMITS)


# --------------------------------------------------------------------------- CSV


def test_csv_basic_quotes_newlines_and_empty_cells() -> None:
    book = csv_read('a,b,c\n1,"x, ""y""\nz",\n,,\n')
    assert book.sheets[0].rows == (("a", "b", "c"), ("1", 'x, "y"\nz', None), (None, None, None))


def test_csv_delimiter_encoding_bom() -> None:
    opts = FileOptions(delimiter=";", encoding="cp1252")
    book = csv_read("é;1,5\n".encode("cp1252"), opts)
    assert book.sheets[0].rows == (("é", "1,5"),)
    assert csv_read(b"\xef\xbb\xbfa,b\n").sheets[0].rows == (("a", "b"),)
    assert csv_read("a\tb\n", FileOptions(delimiter="\t")).sheets[0].rows == (("a", "b"),)
    assert csv_read('"a"|b\n', FileOptions(delimiter="|", quote="none")).sheets[0].rows == (
        ('"a"', "b"),
    )


def test_csv_bad_encoding_and_options() -> None:
    with pytest.raises(UnsupportedFile) as exc:
        csv_read(b"\xff\xfe\xfa\n", FileOptions(encoding="utf-8"))
    assert exc.value.code == "E_FILE_ENCODING"
    with pytest.raises(UnsupportedFile):
        csv_read("a", FileOptions(encoding="latin-9"))
    with pytest.raises(ImportError_):
        csv_read("a", FileOptions(delimiter="x"))
    with pytest.raises(UnsupportedFile):
        csv_read(b"a\x00b")


def test_csv_text_stays_text_even_when_formula_like() -> None:
    cell = csv_read("=1+1,+2,-3,@x\n").sheets[0].rows[0]
    assert cell == ("=1+1", "+2", "-3", "@x")


def test_csv_limits() -> None:
    with pytest.raises(FileLimitExceeded):
        csv_read("a\n" * 6, limits=replace(LIMITS, max_rows=5))
    with pytest.raises(FileLimitExceeded):
        csv_read(",".join("x" * 6), limits=replace(LIMITS, max_columns=5))
    with pytest.raises(FileLimitExceeded):
        csv_read("x" * 4097)
    assert csv_read("x" * 4096).sheets[0].rows[0][0] == "x" * 4096
    with pytest.raises(FileLimitExceeded):
        csv_read("x" * 40_000)  # beyond csv.field_size_limit(32768)
    with pytest.raises(FileLimitExceeded):
        read_workbook(b"a" * 11, FileType.CSV, OPTS, replace(LIMITS, max_bytes=10))


# --------------------------------------------------------------------------- HTML


def html_read(text: str, opts: FileOptions = OPTS, limits: Limits = LIMITS):
    return read_workbook(text.encode(), FileType.HTML_TABLE, opts, limits)


def test_html_text_only_and_scripts_ignored() -> None:
    page = (
        "<html><head><script>alert(1)</script><style>td{}</style>"
        '<meta http-equiv="refresh" content="0;url=http://x.invalid/"></head><body>'
        '<iframe src="http://x.invalid/"></iframe>'
        '<table><tr><th onclick="evil()">Name</th><th>Amt</th></tr>'
        "<tr><td>caf&eacute;<script>steal()</script> &amp; co</td><td>1,5<br>x</td></tr></table>"
        "</body></html>"
    )
    sheet = html_read(page).sheets[0]
    assert sheet.rows == (("Name", "Amt"), ("café & co", "1,5 x"))


def test_html_spans_become_merges_and_cover_cells() -> None:
    page = (
        "<table><tr><td colspan=2>H</td><td>x</td></tr>"
        "<tr><td rowspan=2>A</td><td>b</td><td>c</td></tr><tr><td>d</td><td>e</td></tr></table>"
    )
    sheet = html_read(page).sheets[0]
    assert sheet.rows == (("H", None, "x"), ("A", "b", "c"), (None, "d", "e"))
    assert set(sheet.merged) == {(0, 0, 0, 1), (1, 0, 2, 0)}


def test_html_tables_are_sheets_and_selection() -> None:
    page = "<table><tr><td>1</td></tr></table><p>x</p><table><tr><td>2</td></tr></table>"
    assert [
        s.rows for s in html_read(page, FileOptions(sheets=SheetSelector(all=True))).sheets
    ] == [
        (("1",),),
        (("2",),),
    ]
    assert html_read(page, FileOptions(sheets=SheetSelector(index=1))).sheets[0].rows == (("2",),)
    with pytest.raises(ImportError_) as exc:
        html_read(page, FileOptions(sheets=SheetSelector(index=2)))
    assert exc.value.code == "E_SHEET_NOT_FOUND"


def test_html_nested_table_is_own_sheet() -> None:
    page = "<table><tr><td>out<table><tr><td>in</td></tr></table>er</td></tr></table>"
    book = html_read(page, FileOptions(sheets=SheetSelector(all=True)))
    assert [s.rows for s in book.sheets] == [(("outer",),), (("in",),)]


def test_html_unclosed_and_garbage_do_not_raise() -> None:
    assert html_read("<table><tr><td>a<td>b<tr><td>c").sheets[0].rows == (("a", "b"), ("c",))
    html_read("<table><<<>>>&#xFFFFFFF;<!-- <td>")


def test_html_limits() -> None:
    cells = "<td>1</td>" * 6
    with pytest.raises(FileLimitExceeded):
        html_read(f"<table><tr>{cells}</tr></table>", limits=replace(LIMITS, max_columns=5))
    with pytest.raises(FileLimitExceeded):
        html_read(
            "<table>" + "<tr><td>1</td></tr>" * 6 + "</table>", limits=replace(LIMITS, max_rows=5)
        )
    with pytest.raises(FileLimitExceeded):
        html_read("<table></table>" * 4, limits=replace(LIMITS, max_sheets=3))
    with pytest.raises(FileLimitExceeded):
        html_read("<table><tr><td>" + "x" * 5000 + "</td></tr></table>")
    with pytest.raises(FileLimitExceeded):
        html_read("<table><tr><td colspan=999>x</td></tr></table>")
    deep = "<table><tr><td>" * 70
    with pytest.raises(FileLimitExceeded):
        html_read(deep, limits=replace(LIMITS, max_sheets=1000))


def test_sniff_finds_an_xlsx_whose_content_types_part_is_stored_last() -> None:
    # Some writers store [Content_Types].xml at the end: beyond the first 8 KiB it is only
    # found in the central directory, which sniff reads from the tail of the file.

    rows = "".join(
        f'<row r="{i}"><c r="A{i}" t="inlineStr"><is><t>x{i}</t></is></c></row>'
        for i in range(1, 600)
    )
    source = make_xlsx([("S", sheet_xml(rows))])
    with zipfile.ZipFile(io.BytesIO(source)) as zin:
        parts = [(i.filename, zin.read(i.filename)) for i in zin.infolist()]
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as zout:
        for name, body in sorted(parts, key=lambda p: p[0] == "[Content_Types].xml"):
            zout.writestr(name, body)
    data = out.getvalue()
    assert len(data) > 16_384 and b"[Content_Types].xml" not in data[:8192]
    with pytest.raises(UnsupportedFile):
        sniff(data[:8192])
    assert sniff(data[:8192], data[-65_536:]) is FileType.XLSX
    assert read_workbook(data, FileType.XLSX, OPTS, LIMITS).sheets[0].rows


def test_csv_field_limit_holds_in_a_fresh_reader_process() -> None:
    # The sandboxed reader imports only the reader module: the process-wide csv field limit
    # must still be the one of app.core.csvlimit, not Python's default (F11-B4).
    import subprocess
    import sys

    code = (
        "import csv, app.imports.readers.csv_reader as r; "
        "from app.core.csvlimit import FIELD_SIZE_LIMIT as L; "
        "assert csv.field_size_limit() == L, csv.field_size_limit()"
    )
    subprocess.run([sys.executable, "-c", code], check=True)  # noqa: S603


def test_a_huge_csv_field_is_a_limit_error() -> None:
    big = b"a;b\n" + b"x" * 40_000 + b";1\n"
    with pytest.raises(FileLimitExceeded):
        csv_read(big, replace(OPTS, delimiter=";"), replace(LIMITS, max_cell_chars=100_000))
