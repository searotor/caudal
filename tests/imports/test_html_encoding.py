"""Bank statements saved as a web page with an ".xls" name: invented content only."""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.imports.readers import read_workbook, sniff
from app.imports.readers.html_table import CHARSET_BYTES, decode_html
from app.imports.types import FileOptions, FileType, Limits, UnsupportedFile

ROWS = "<table><tr><th>Fecha</th><th>Descripción</th></tr><tr><td>02/01/2026</td><td>Café € ñ</td></tr></table>"
WANT = (("Fecha", "Descripción"), ("02/01/2026", "Café € ñ"))


def read(data: bytes, encoding: str | None = None) -> tuple[tuple[object, ...], ...]:
    kind = sniff(data[:8192], data[-65_536:])
    assert kind is FileType.HTML_TABLE
    return read_workbook(data, kind, FileOptions(encoding=encoding), Limits()).sheets[0].rows


@pytest.mark.parametrize(
    ("page", "codec"),
    [
        ('<html><head><meta http-equiv="Content-Type" content="text/html; charset=iso-8859-1">'
         "</head><body>" + ROWS, "cp1252"),
        ("<html><head><meta charset='windows-1252'></head>" + ROWS, "cp1252"),
        ("<html>" + ROWS, "cp1252"),  # nothing declared: UTF-8 fails, Windows-1252 reads it
        ("<html>" + ROWS, "utf-8"),
        ("<html><meta charset=utf-8>" + ROWS, "cp1252"),  # declared wrong: the bytes win
        ("<html>" + ROWS, "utf-16"),  # BOM written by the codec
        ("<html>" + ROWS, "utf-8-sig"),
    ],
)  # fmt: skip
def test_a_page_is_read_in_its_own_encoding_without_one_in_the_profile(
    page: str, codec: str
) -> None:
    assert read(page.encode(codec)) == WANT


def test_a_long_head_does_not_hide_the_table() -> None:
    page = "<html><head><style>" + "td{color:red}" * 1500 + "</style></head><body>" + ROWS
    assert len(page) > 8192
    assert read(page.encode("cp1252")) == WANT


def test_a_utf16_text_file_is_still_csv() -> None:
    assert sniff("fecha\timporte\n".encode("utf-16")) is FileType.CSV


def test_the_encoding_of_the_profile_is_still_strict() -> None:
    with pytest.raises(UnsupportedFile) as exc:
        read(("<html>" + ROWS).encode("cp1252"), encoding="utf-8")
    assert exc.value.code == "E_FILE_ENCODING"


def test_a_charset_far_down_is_not_looked_for() -> None:
    page = "<html>" + " " * CHARSET_BYTES + "<meta charset=iso-8859-15>" + ROWS
    assert decode_html(page.encode("utf-8"), None) == page


@settings(max_examples=300, deadline=None)
@given(st.binary(max_size=4096))
def test_decoding_any_bytes_gives_text_or_an_encoding_error(data: bytes) -> None:
    assert isinstance(decode_html(b"<html><table>" + data, None), str)
    if data.startswith((b"\xff\xfe", b"\xfe\xff", b"\xef\xbb\xbf")):
        return  # a BOM then invalid bytes is an encoding error, tested above with the profile's
    assert isinstance(decode_html(data, None), str)
