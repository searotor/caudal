"""Fuzzing of every reader with hypothesis: only the importer's own errors may escape.

The quick variants run by default; the 10 000-example variants are marked ``slow``.
"""

from __future__ import annotations

import zipfile
from collections.abc import Callable

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.imports.readers import read_workbook, sniff
from app.imports.types import FileOptions, FileType, ImportError_, Limits, SheetSelector
from tests.imports.builders import STYLES_DATE, c, inline, make_xls, make_xlsx, row, sheet_xml

LIMITS = Limits(
    max_rows=50, max_columns=20, max_sheets=5, max_cell_chars=64, max_uncompressed_bytes=2**20
)
ALL = FileOptions(sheets=SheetSelector(all=True))
NO_DEADLINE = {"deadline": None, "suppress_health_check": list(HealthCheck)}

XLSX_SEED = make_xlsx(
    {
        "S": sheet_xml(
            row(
                1,
                c("A1", "0.1", s=1),
                inline("B1", "t"),
                c("C1", "1", f="1+1"),
                c("D1", "0", t="s"),
            ),
            ["A1:B2"],
        )
    },
    shared=["x"],
    styles=STYLES_DATE,
)
XLS_SEED = make_xls([["a", 0.1, True], [45000.5, None, "z"]], dates=[(1, 0)], merged=[(0, 0, 0, 1)])
HTML_SEED = (
    b"<table><tr><td colspan=2>a</td><td>&amp;b</td></tr><tr><td rowspan=2>c</td></tr></table>"
)
CSV_SEED = b'a;"b;c"\n1;2\n'


def check(file_type: FileType, data: bytes, options: FileOptions = ALL) -> None:
    try:
        book = read_workbook(data, file_type, options, LIMITS)
    except ImportError_:
        return
    assert len(book.sheets) <= LIMITS.max_sheets
    for sheet in book.sheets:
        assert len(sheet.rows) <= LIMITS.max_rows
        assert all(len(r) <= LIMITS.max_columns for r in sheet.rows)


def mutate(seed: bytes) -> st.SearchStrategy[bytes]:
    flips = st.lists(st.tuples(st.integers(0, len(seed) - 1), st.integers(0, 255)), max_size=12)

    @st.composite
    def build(draw: st.DrawFn) -> bytes:
        data = bytearray(seed)
        for pos, value in draw(flips):
            data[pos] = value
        cut = draw(st.integers(0, len(data)))
        extra = draw(st.binary(max_size=16))
        return bytes(data[:cut] + extra) if draw(st.booleans()) else bytes(data)

    return build()


def reader_strategy(file_type: FileType) -> st.SearchStrategy[bytes]:
    seed = {
        FileType.XLSX: XLSX_SEED,
        FileType.XLS: XLS_SEED,
        FileType.HTML_TABLE: HTML_SEED,
        FileType.CSV: CSV_SEED,
    }[file_type]
    return st.one_of(st.binary(max_size=2048), mutate(seed), st.text(max_size=300).map(str.encode))


def make_tests(file_type: FileType) -> tuple[Callable[[bytes], None], Callable[[bytes], None]]:
    @settings(max_examples=150, **NO_DEADLINE)
    @given(reader_strategy(file_type))
    def quick(data: bytes) -> None:
        check(file_type, data)

    @pytest.mark.slow
    @settings(max_examples=10_000, **NO_DEADLINE)
    @given(reader_strategy(file_type))
    def slow(data: bytes) -> None:
        check(file_type, data)

    return quick, slow


test_fuzz_csv, test_fuzz_csv_slow = make_tests(FileType.CSV)
test_fuzz_xlsx, test_fuzz_xlsx_slow = make_tests(FileType.XLSX)
test_fuzz_xls, test_fuzz_xls_slow = make_tests(FileType.XLS)
test_fuzz_html, test_fuzz_html_slow = make_tests(FileType.HTML_TABLE)


@settings(max_examples=300, **NO_DEADLINE)
@given(st.binary(max_size=4096))
def test_fuzz_sniff(head: bytes) -> None:
    try:
        assert sniff(head) in set(FileType)
    except ImportError_:
        pass


@settings(max_examples=100, **NO_DEADLINE)
@given(
    st.lists(
        st.tuples(st.text("abc./\\:", min_size=1, max_size=12), st.binary(max_size=64)), max_size=8
    ),
    st.sampled_from([zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED]),
)
def test_fuzz_zip_entries(entries: list[tuple[str, bytes]], method: int) -> None:
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        data = make_xlsx({"S": sheet_xml("")}, extra=dict(entries), compression=method)
    check(FileType.XLSX, data, FileOptions())


@settings(max_examples=100, **NO_DEADLINE)
@given(st.text(max_size=200))
def test_fuzz_xlsx_cell_text(text: str) -> None:
    body = row(1, inline("A1", text), c("B1", text, t="str"), c("C1", text, s=1))
    check(FileType.XLSX, make_xlsx({"S": sheet_xml(body)}, styles=STYLES_DATE), FileOptions())
