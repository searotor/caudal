"""Table extractor: every capability of IMPORT_PROFILES 5 to 8 and 13 with invented workbooks."""

from __future__ import annotations

import pytest

from app.imports.extract import (
    AMOUNT_INDICATOR,
    CASH_ROW,
    ExtractStats,
    TableExtractor,
    file_options,
    select_profile_sheets,
)
from app.imports.types import FileType, ImportError_, SheetSelector, Workbook
from tests.imports.pipeline import book, csv_book, prof, records, sheet
from tests.imports.profile_examples import EXAMPLES

D = "Decimal"


def base(table: str, columns: str, extra: str = "", kind: str = "positions") -> str:
    return f"""\
schema: 1
name: Invented
kind: {kind}
file: {{type: xlsx}}
table:
{table}
columns:
{columns}
{extra}"""


POS_COLS = '  name: "Name"\n  units: "Units"\n'


def rows_of(recs: list, field: str) -> list:
    return [r.fields[field] for r in recs]


# --------------------------------------------------------------------------- options


def test_file_options_converts_the_sheet_index_to_base_zero() -> None:
    p = prof(EXAMPLES["21.4"])
    assert file_options(p).sheets == SheetSelector(index=1)
    assert file_options(p).encoding == "cp1252"
    assert file_options(prof(EXAMPLES["21.3"])).sheets == SheetSelector(all=True)
    one = prof(EXAMPLES["21.2"])
    assert file_options(one).sheets == SheetSelector(index=0)
    csv = file_options(prof(EXAMPLES["21.5"]))
    assert (csv.delimiter, csv.quote, csv.encoding) == ("|", "none", "iso-8859-15")
    by_name = prof(
        base("  header: {row: 1}", POS_COLS).replace(
            "file: {type: xlsx}", 'file: {type: xlsx, sheets: {name_starts_with: "Cart"}}'
        )
    )
    assert file_options(by_name).sheets == SheetSelector(name_starts_with="Cart")


def test_select_profile_sheets_applies_the_selector_to_a_full_workbook() -> None:
    wb = Workbook(FileType.XLSX, (sheet([[1]], "A"), sheet([[2]], "Second"), sheet([[3]], "Third")))
    p = prof(
        base("  header: {row: 1}", POS_COLS).replace(
            "file: {type: xlsx}", "file: {type: xlsx, sheets: {index: 2}}"
        )
    )
    assert [s.name for s in select_profile_sheets(wb, p).sheets] == ["Second"]
    one = Workbook(FileType.XLSX, (sheet([[1]], "Only"),))
    assert select_profile_sheets(one, p) is one  # a single sheet is already selected
    by_name = prof(
        base("  header: {row: 1}", POS_COLS).replace(
            "file: {type: xlsx}", 'file: {type: xlsx, sheets: {name: "THIRD"}}'
        )
    )
    assert [s.name for s in select_profile_sheets(wb, by_name).sheets] == ["Third"]
    with pytest.raises(ImportError_) as exc:
        select_profile_sheets(
            wb,
            prof(
                base("  header: {row: 1}", POS_COLS).replace(
                    "file: {type: xlsx}", 'file: {type: xlsx, sheets: {name: "none"}}'
                )
            ),
        )
    assert exc.value.code == "E_SHEET_NOT_FOUND"


# --------------------------------------------------------------------------- header


def test_fixed_header_row_data_offset_and_physical_row_numbers() -> None:
    p = prof(base("  header: {row: 2}\n  data_offset: 1", POS_COLS))
    wb = book([["title"], ["Name", "Units"], ["(units)", None], ["A", "1"], ["B", "2"]])
    recs, stats = records(wb, p)
    assert rows_of(recs, "name") == ["A", "B"]
    assert [(r.ref.sheet, r.ref.row) for r in recs] == [(1, 4), (1, 5)]
    assert stats.records == 2


def test_header_names_are_normalised_and_find_locates_the_header() -> None:
    p = prof(base('  header: {find: {contains_all: ["Name", "Units"]}}', POS_COLS))
    wb = book([["x"], ["a", "b"], [" NAME ", "units\u00a0"], ["A", "1"]])
    recs, _ = records(wb, p)
    assert [r.ref.row for r in recs] == [4]


def test_find_header_outside_the_window_is_an_error() -> None:
    p = prof(base('  header: {find: {contains_all: ["Name"], within_rows: 2}}', POS_COLS))
    wb = book([["x"], ["y"], ["Name", "Units"], ["sentinel-cell", "1"]])
    with pytest.raises(ImportError_) as exc:
        records(wb, p)
    assert exc.value.code == "E_HEADER_NOT_FOUND"
    assert "sentinel" not in str(exc.value)  # no cell content in the message


def test_example_21_2_two_row_header_found_by_content_with_end_before() -> None:
    p = prof(EXAMPLES["21.2"])
    wb = book(
        [
            ["Account", "ACC-1"],
            [],
            [None, None, None, None, None, "Movement", None, "Balance"],
            ["Date", "Value date", "Concept", "Detail", "Payee", "Charge", "Payment", None],
            ["02/03/2025", "02/03/2025", "Shop", "card", "ACME", "10,00", None, "90,00"],
            ["01/03/2025", "01/03/2025", "Pay", None, "ACME", None, "100,00", "100,00"],
            ["Total", None, None, None, None, "10,00"],
            ["after total"],
        ]
    )
    recs, _ = records(wb, p)
    assert len(recs) == 2
    first = recs[0]
    assert first.fields["description"] == "Shop - card"
    assert first.fields["debit"] == "10,00" and first.fields["credit"] is None
    assert first.fields["balance"] == "90,00" and first.fields["counterparty"] == "ACME"
    assert first.metadata == {"account_ref": "ACC-1", "currency": "EUR"}
    assert recs[1].fields["description"] == "Pay" and recs[1].fields["credit"] == "100,00"
    assert recs[0].ref.row == 5


def test_two_row_header_names() -> None:
    p = prof(
        base(
            "  header: {row: 1, rows: 2}",
            '  name: "Name"\n  units: "Movement / Charge"\n  value: "Movement / Payment"\n'
            '  isin: "Balance"\n',
        )
    )
    wb = book(
        [
            [None, "Movement", None, "Balance"],
            ["Name", "Charge", "Payment", None],
            ["A", "1", "2", "QZ0000000017"],
        ]
    )
    recs, _ = records(wb, p)
    assert recs[0].fields == {"name": "A", "units": "1", "value": "2", "isin": "QZ0000000017"}


def test_header_fill_none_does_not_inherit() -> None:
    wb = book([[None, "Movement", None], ["Name", "Charge", "Payment"], ["A", "1", "2"]])
    cols = '  name: "Name"\n  units: "Movement / Charge"\n  value: "Payment"\n'
    p = prof(base("  header: {row: 1, rows: 2, fill: none}", cols))
    recs, _ = records(wb, p)
    assert recs[0].fields == {"name": "A", "units": "1", "value": "2"}
    filled = prof(
        base("  header: {row: 1, rows: 2}", cols.replace('"Payment"', '"Movement / Payment"'))
    )
    assert records(wb, filled)[0][0].fields["value"] == "2"
    with pytest.raises(ImportError_) as exc:
        records(wb, prof(base("  header: {row: 1, rows: 2}", cols)))
    assert exc.value.code == "E_COLUMN_NOT_FOUND"


def test_header_none_with_index_columns_and_const() -> None:
    p = prof(EXAMPLES["21.5"])
    wb = csv_book(
        [
            ["20250103", "BUY", "QZ0000000017", "10", "D", "150.00", "x"],
            ["20250104", "DIV", None, None, "C", "5.00", "y"],
            ["footer"],
        ]
    )
    recs, _ = records(wb, p)
    assert len(recs) == 2  # skip_footer_rows: 1
    first = recs[0]
    assert first.fields["date"] == "20250103"
    assert first.fields["currency"] == "EUR"
    assert first.fields[AMOUNT_INDICATOR] == "D"
    assert first.fields["description"] == "x"
    assert recs[1].fields["units"] is None


def test_occurrence_header_starts_with_and_ambiguity() -> None:
    cols = (
        '  name: "Name"\n  units: {header: "Amount", occurrence: 2}\n'
        '  value: {header_starts_with: "Value at"}\n'
    )
    p = prof(base("  header: {row: 1}", cols))
    wb = book([["Name", "Amount", "Amount", "Value at 2025-03-14"], ["A", "1", "2", "3"]])
    recs, _ = records(wb, p)
    assert recs[0].fields["units"] == "2" and recs[0].fields["value"] == "3"
    dup = book(
        [["Name", "Amount", "Amount", "Value at x", "Value at y"], ["A", "1", "2", "3", "4"]]
    )
    with pytest.raises(ImportError_) as exc:
        records(dup, p)
    assert exc.value.code == "E_COLUMN_AMBIGUOUS"
    plain = prof(base("  header: {row: 1}", '  name: "Name"\n  units: "Amount"\n'))
    with pytest.raises(ImportError_) as exc2:
        records(wb, plain)
    assert exc2.value.code == "E_COLUMN_AMBIGUOUS"
    few = book([["Name", "Amount", "Value at x"], ["A", "1", "2"]])
    with pytest.raises(ImportError_) as exc3:
        records(few, p)
    assert exc3.value.code == "E_COLUMN_NOT_FOUND"


def test_missing_column_error_names_sheet_and_key_not_content() -> None:
    p = prof(base("  header: {row: 1}", POS_COLS))
    with pytest.raises(ImportError_) as exc:
        records(book([["Name", "Other"], ["secret-value", "1"]]), p)
    assert exc.value.code == "E_COLUMN_NOT_FOUND"
    assert "columns.units" in str(exc.value) and "secret" not in str(exc.value)


# --------------------------------------------------------------------------- end of table


def test_end_before_first_empty_row_and_footer_rows() -> None:
    data = [["Name", "Units"], ["A", "1"], ["B", "2"], [None, None], ["C", "3"], ["Total", "6"]]
    wb = book(data)
    p_before = prof(
        base('  header: {row: 1}\n  end: {before: {column: 1, starts_with: "total"}}', POS_COLS)
    )
    assert rows_of(records(wb, p_before)[0], "name") == ["A", "B", "C"]
    p_empty = prof(base("  header: {row: 1}\n  end: {at: first_empty_row}", POS_COLS))
    assert rows_of(records(wb, p_empty)[0], "name") == ["A", "B"]
    p_footer = prof(base("  header: {row: 1}\n  end: {skip_footer_rows: 2}", POS_COLS))
    assert rows_of(records(wb, p_footer)[0], "name") == ["A", "B"]  # the blank row is skipped too
    p_any = prof(base('  header: {row: 1}\n  end: {before: {column: any, equals: "c"}}', POS_COLS))
    assert rows_of(records(wb, p_any)[0], "name") == ["A", "B"]


def test_trailing_empty_rows_do_not_count_as_footer() -> None:
    p = prof(base("  header: {row: 1}\n  end: {skip_footer_rows: 1}", POS_COLS))
    wb = book([["Name", "Units"], ["A", "1"], ["total", "1"], [None], [" "]])
    assert rows_of(records(wb, p)[0], "name") == ["A"]


# --------------------------------------------------------------------------- metadata


def test_metadata_cell_label_right_below_same_sheet_name_and_const() -> None:
    meta = """\
metadata:
  as_of: {cell: {row: 1, column: 2}}
  account_ref: {label: {equals: "Account"}, take: right}
  isin: {label: {equals: "Code"}, take: below}
  name: {label: {starts_with: "Fund:"}, take: same}
  ticker: {sheet_name: true}
  currency: {const: "EUR"}
"""
    p = prof(
        base(
            '  header: {find: {contains_all: ["Units"]}}',
            '  units: "Units"\n',
            meta,
        )
    )
    ok = book(
        [
            ["Valuation", "2025-03-14"],
            ["account", "ACC-9"],
            ["Code", "x"],
            ["Fund: Alpha Fund", "QZ0000000017"],
            ["Units"],
            ["5"],
        ],
    )
    recs, _ = records(ok, p)
    assert recs[0].metadata == {
        "as_of": "2025-03-14",
        "account_ref": "ACC-9",
        "isin": "Fund: Alpha Fund",
        "name": "Alpha Fund",
        "ticker": "S1",
        "currency": "EUR",
    }


def test_metadata_distance_strip_and_extract_isin() -> None:
    meta = """\
metadata:
  isin: {label: {starts_with: "ISIN"}, take: right, distance: 2, extract: isin}
  account_ref: {cell: {row: 1, column: 1}, strip_prefix: "Contract:"}
"""
    p = prof(base("  header: {row: 3}", '  units: "Units"\n', meta))
    wb = book(
        [
            ["Contract: 77-A"],
            ["ISIN", None, "Fund Alpha (qz0000000017) EUR"],
            ["Units"],
            ["5"],
        ]
    )
    recs, _ = records(wb, p)
    assert recs[0].metadata == {"isin": "QZ0000000017", "account_ref": "77-A"}


def test_metadata_by_label_outside_the_window_is_not_found() -> None:
    meta = 'metadata:\n  account_ref: {label: {equals: "Account"}, take: right, within_rows: 1}\n'
    p = prof(base("  header: {row: 3}", POS_COLS, meta))
    wb = book([["x"], ["Account", "A"], ["Name", "Units"], ["A", "1"]])
    with pytest.raises(ImportError_) as exc:
        records(wb, p)
    assert exc.value.code == "E_METADATA_NOT_FOUND"


# --------------------------------------------------------------------------- sheets and blocks


def test_all_sheets_share_table_and_evaluate_metadata_per_sheet() -> None:
    p = prof(EXAMPLES["21.3"])
    s1 = sheet(
        [
            ["Valuation as of 14 Mar 2025"],
            ["Product", "Units", "Price", "Price date", "Value (EUR)", "Ccy"],
            ["Alpha QZ0000000017", "5", "10", "14 Mar 2025", "50", "EUR"],
            ["Cash", None, None, None, "7", "EUR"],
            [],
            ["footer"],
        ],
        "Portfolio A",
    )
    s2 = sheet(
        [
            ["Valuation as of 01 Feb 2025"],
            ["Product", "Units", "Price", "Price date", "Value (EUR)", "Ccy"],
            ["Beta", "2", "3", None, "6", "EUR"],
        ],
        "Portfolio B",
    )
    recs, stats = records(book(s1, s2), p)
    assert stats.sheets == 2 and len(recs) == 3
    assert [r.metadata["account_ref"] for r in recs] == [
        "Portfolio A",
        "Portfolio A",
        "Portfolio B",
    ]
    assert [r.metadata["as_of"] for r in recs] == ["14 Mar 2025", "14 Mar 2025", "01 Feb 2025"]
    assert recs[0].fields["isin"] == "QZ0000000017"  # extract: isin on a name column
    assert recs[2].fields["isin"] is None
    assert recs[1].fields[CASH_ROW] is True and CASH_ROW not in recs[0].fields
    assert [r.ref.sheet for r in recs] == [1, 1, 2]
    assert recs[0].fields["value"] == "50"


def test_blocks_with_capture_and_end_before() -> None:
    p = prof(EXAMPLES["21.4"])
    s = sheet(
        [
            ["Report"],
            ["As of", "2025-03-14"],
            ["Contract: C-1"],
            ["Symbol", "Description", "Quantity", "Last price", "Market value", "Currency"],
            ["QZA", "Alpha", "10", "2", "20", "EUR"],
            ["QZB", "Beta", None, "2", "0", "EUR"],
            ["Contract: C-2"],
            ["Symbol", "Description", "Quantity", "Last price", "Market value", "Currency"],
            ["QZC", "Gamma", "1", "5", "5", "EUR"],
            ["Grand total", None, None, None, "25"],
            ["after", "x"],
        ],
        "t2",
    )
    recs, stats = records(Workbook(FileType.HTML_TABLE, (s,)), p)
    assert stats.blocks == 2
    assert [(r.metadata["account_ref"], r.fields["ticker"]) for r in recs] == [
        ("C-1", "QZA"),
        ("C-2", "QZC"),
    ]  # QZB skipped: units empty (skip_if_empty); rows after "Grand total" are not data
    assert stats.skipped == 1
    assert recs[0].metadata["as_of"] == "2025-03-14"
    assert recs[0].ref.row == 5


def test_blocks_without_a_start_row_fail() -> None:
    p = prof(EXAMPLES["21.4"])
    with pytest.raises(ImportError_) as exc:
        records(book([["nothing"], ["x", "2025-03-14"]], file_type=FileType.HTML_TABLE), p)
    assert exc.value.code == "E_HEADER_NOT_FOUND"


# --------------------------------------------------------------------------- special rows


def test_sections_fill_down_ignore_and_skip() -> None:
    extra = """\
sections: {column: 1, field: account_ref, strip_prefix: "Account"}
fill_down: [name]
ignore_rows:
  - {field: name, starts_with: "sub"}
  - {column: "Units", equals: "n/a"}
skip_if_empty: [units]
formats: {empty_values: ["-"]}
"""
    p = prof(base("  header: {row: 1}", POS_COLS, extra))
    wb = book(
        [
            ["Name", "Units"],
            ["Account: One"],
            ["Alpha", "1"],
            [None, "2"],
            ["Subtotal", "3"],
            ["Beta", "n/a"],
            ["Gamma", "-"],
            ["Account: Two"],
            [None, "4"],
        ]
    )
    recs, stats = records(wb, p)
    assert [(r.fields["name"], r.fields["units"], r.fields["account_ref"]) for r in recs] == [
        ("Alpha", "1", ": One"),
        ("Alpha", "2", ": One"),
        ("Gamma", "4", ": Two"),  # a row skipped later still feeds fill_down
    ]
    assert (stats.ignored, stats.skipped, stats.sections) == (2, 1, 2)


def test_fill_down_does_not_cross_blocks_or_sheets() -> None:
    p = prof(
        base("  header: {row: 1}", POS_COLS, "fill_down: [name]\n").replace(
            "file: {type: xlsx}", "file: {type: xlsx, sheets: {all: true}}"
        )
    )
    s1 = sheet([["Name", "Units"], ["A", "1"], [None, "2"]], "a")
    s2 = sheet([["Name", "Units"], [None, "3"]], "b")
    recs, _ = records(book(s1, s2), p)
    assert rows_of(recs, "name") == ["A", "A", None]


def test_empty_values_become_none_and_blank_rows_are_not_data() -> None:
    p = prof(base("  header: {row: 1}", POS_COLS, 'formats: {empty_values: ["n/a"]}\n'))
    recs, stats = records(book([["Name", "Units"], ["A", "N/A"], ["  ", None], ["B", " 2 "]]), p)
    assert [r.fields["units"] for r in recs] == [None, " 2 "]
    assert stats.records == 2


# --------------------------------------------------------------------------- locators


def test_join_const_strip_and_isin_extraction() -> None:
    cols = """\
  name: {join: ["First", "Second"], separator: " - "}
  isin: {header: "Code", extract: isin}
  description: {index: 3, strip_prefix: "Ref ", strip_suffix: "!"}
  account_ref: {const: "ACC"}
  units: "Units"
"""
    p = prof(base("  header: {row: 1}", cols))
    wb = book(
        [
            ["First", "Second", "Description", "Code", "Units"],
            ["a", "b", "Ref hello!", "see qz0000000017 ok", "1"],
            ["a", None, "x", "QZ0000000018", "2"],  # bad check digit: no ISIN found
        ]
    )
    recs, _ = records(wb, p)
    assert recs[0].fields["name"] == "a - b"
    assert recs[0].fields["isin"] == "QZ0000000017"
    assert recs[0].fields["description"] == "hello"
    assert recs[0].fields["account_ref"] == "ACC"
    assert recs[1].fields["name"] == "a" and recs[1].fields["isin"] is None


def test_short_rows_and_non_text_cells_do_not_fail() -> None:
    from datetime import date
    from decimal import Decimal

    p = prof(
        base(
            "  header: {row: 1}",
            POS_COLS,
            'ignore_rows:\n  - {field: units, equals: "5"}\n',
        )
    )
    wb = book([["Name", "Units"], ["A"], ["B", Decimal("5")], [date(2025, 1, 2), Decimal("6")]])
    recs, stats = records(wb, p)
    assert rows_of(recs, "name") == ["A", date(2025, 1, 2)]
    assert stats.ignored == 1


def test_stats_are_optional_and_extract_is_lazy() -> None:
    p = prof(base("  header: {row: 5}", POS_COLS))
    it = TableExtractor().extract(book([["Name", "Units"]]), p)  # no error until consumed
    with pytest.raises(ImportError_):
        list(it)
    ok = prof(base("  header: {row: 1}", POS_COLS))
    assert len(list(TableExtractor().extract(book([["Name", "Units"], ["A", "1"]]), ok))) == 1
    assert ExtractStats().records == 0


def test_example_profiles_extract_their_invented_samples() -> None:
    p1 = prof(EXAMPLES["21.1"])
    rows = [
        [
            "Trade date",
            "Settlement date",
            "Reference",
            "Operation",
            "ISIN",
            "Fund",
            "Units",
            "NAV",
            "Net amount",
            "Currency",
        ],
        [
            "03/03/2025",
            "05/03/2025",
            "R-0001",
            "SWITCH OUT",
            "QZ0000000017",
            "Alpha Index Fund",
            "90,000000",
            "16,00",
            "1.440,00",
            "EUR",
        ],
        ["01/01/2025", None, "R-0", "OPENING BALANCE", None, None, None, None, "0,00", "EUR"],
    ]
    recs, stats = records(csv_book(rows), p1)
    assert len(recs) == 1 and stats.ignored == 1
    assert recs[0].fields["external_id"] == "R-0001"

    p6 = prof(EXAMPLES["21.6"])
    s = sheet(
        [
            ["NAV history"],
            ["ISIN: QZ0000000017"],
            ["Currency", "EUR"],
            [],
            ["Date", "NAV"],
            ["14/03/2025", "16,0450"],
            ["13/03/2025", "-"],
            ["12/03/2025", "15,9821"],
            [],
            ["trailing", "junk"],
        ],
        "Fund A",
    )
    recs6, stats6 = records(book(s), p6)
    assert [r.fields["date"] for r in recs6] == ["14/03/2025", "12/03/2025"]
    assert recs6[0].metadata == {"isin": "QZ0000000017", "currency": "EUR"}
    assert stats6.skipped == 1
