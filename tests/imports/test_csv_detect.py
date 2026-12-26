"""Delimiter and encoding detection of the profile wizard (invented data) and its fuzzing."""

from __future__ import annotations

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.imports.readers import read_workbook
from app.imports.readers.csv_detect import detect_csv, detect_delimiter, detect_encoding
from app.imports.types import FileOptions, FileType, ImportError_, Limits

SPANISH = (
    "Date;Concept;Amount;Balance\n"
    "01/03/2024;Coffee;-5,00;1.000,00\n"
    "02/03/2024;Salary invented;300,00;1.300,00\n"
    "05/03/2024;Transfer to savings;-200,00;1.100,00\n"
)


def test_semicolon_with_decimal_commas() -> None:
    assert detect_csv(SPANISH.encode()) == (";", "utf-8")


def test_comma_with_decimal_points() -> None:
    text = "Date,Concept,Amount\n2024-03-01,Coffee,-5.00\n2024-03-02,Salary,300.00\n"
    assert detect_csv(text.encode()) == (",", "utf-8")


def test_preamble_lines_with_fewer_fields_do_not_decide() -> None:
    text = "Invented statement\nAccount: 123\n\n" + SPANISH
    assert detect_delimiter(text) == ";"


def test_tab_and_pipe() -> None:
    assert detect_delimiter(SPANISH.replace(";", "\t")) == "\t"
    assert detect_delimiter(SPANISH.replace(";", "|")) == "|"


def test_quoted_fields_containing_the_delimiter() -> None:
    text = 'Date;Concept;Amount\n01/03/2024;"Shop; main street";-5,00\n02/03/2024;"A; B";1,00\n'
    assert detect_delimiter(text) == ";"
    comma = 'Date,Concept,Amount\n2024-03-01,"Shop, main street",-5.00\n2024-03-02,"A, B",1.00\n'
    assert detect_delimiter(comma) == ","


def test_a_single_column_defaults_to_comma() -> None:
    assert detect_delimiter("a\nb\nc\n") == ","
    assert detect_delimiter("") == ","


def test_cp1252_with_accents_and_bom_utf8() -> None:
    text = SPANISH.replace("Coffee", "Café añejo")
    assert detect_csv(text.encode("cp1252")) == (";", "cp1252")
    assert detect_csv(b"\xef\xbb\xbf" + text.encode()) == (";", "utf-8")
    assert detect_encoding(b"abc\x81\x8d") == "iso-8859-1"  # undefined in cp1252
    assert detect_csv(text.encode("utf-16")) == (";", "utf-16")


def test_the_given_encoding_is_kept_and_unknown_ones_are_closed_errors() -> None:
    assert detect_csv(SPANISH.encode(), encoding="iso-8859-1")[1] == "iso-8859-1"
    with pytest.raises(ImportError_) as exc:
        detect_csv(SPANISH.encode(), encoding="nope")
    assert exc.value.code == "E_FILE_ENCODING"


def test_detected_values_read_the_file_in_columns() -> None:
    data = SPANISH.replace("Coffee", "Café").encode("cp1252")
    delimiter, encoding = detect_csv(data)
    book = read_workbook(
        data, FileType.CSV, FileOptions(encoding=encoding, delimiter=delimiter), Limits()
    )
    assert len(book.sheets[0].rows[0]) == 4 and book.sheets[0].rows[1][1] == "Café"


@settings(max_examples=300, deadline=None, suppress_health_check=list(HealthCheck))
@given(st.binary(max_size=2000))
def test_detection_only_raises_closed_codes(data: bytes) -> None:
    try:
        delimiter, encoding = detect_csv(data)
    except ImportError_ as exc:
        closed = exc.code.startswith("E_")
        assert closed
        return
    assert delimiter in {",", ";", "\t", "|"} and encoding


@settings(max_examples=200, deadline=None, suppress_health_check=list(HealthCheck))
@given(st.text(max_size=1500), st.sampled_from([None, '"', "'", "none"]))
def test_delimiter_detection_on_arbitrary_text(text: str, quote: str | None) -> None:
    assert detect_delimiter(text, quote) in {",", ";", "\t", "|"}
