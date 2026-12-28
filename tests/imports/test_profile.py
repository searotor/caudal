"""Profile model: valid examples, one rejection test per validation rule (IMPORT_PROFILES 17)."""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from app.imports.profile import ImportProfile, migrate_profile
from app.imports.types import ProfileError
from tests.imports.profile_examples import EXAMPLES

DEMO_PROFILES = sorted((Path(__file__).parents[2] / "demo" / "profiles").glob("*.yaml"))

# --------------------------------------------------------------------------- base profiles

DEL = object()


def base(kind: str = "transactions") -> dict[str, Any]:
    common: dict[str, Any] = {
        "schema": 1,
        "name": "Test profile",
        "kind": kind,
        "file": {"type": "csv"},
        "table": {"header": {"row": 1}},
    }
    if kind == "transactions":
        return {
            **common,
            "columns": {
                "date": "Date",
                "type": "Op",
                "isin": "ISIN",
                "units": "Units",
                "amount": "Amount",
            },
            "types": {"rules": [{"equals": "B", "type": "buy"}]},
        }
    if kind == "cash":
        return {
            **common,
            "columns": {
                "date": "Date",
                "description": "Text",
                "amount": "Amount",
                "balance": "Bal",
            },
        }
    if kind == "positions":
        return {**common, "columns": {"isin": "ISIN", "units": "Units", "value": "Value"}}
    return {**common, "columns": {"date": "Date", "price": "Price", "isin": "ISIN"}}


def edit(data: dict[str, Any], **changes: Any) -> dict[str, Any]:
    """Return a deep copy with dotted-path changes (``DEL`` removes a key)."""
    out = copy.deepcopy(data)
    for dotted, value in changes.items():
        node: Any = out
        parts = dotted.split("__")
        for part in parts[:-1]:
            node = node[int(part)] if isinstance(node, list) else node.setdefault(part, {})
        last = parts[-1]
        if value is DEL:
            del node[last]
        elif isinstance(node, list):
            node[int(last)] = value
        else:
            node[last] = value
    return out


def rejects(data: dict[str, Any], code: str, path: str | None) -> None:
    with pytest.raises(ProfileError) as info:
        ImportProfile.from_mapping(data)
    assert (info.value.code, info.value.path) == (code, path)


INC = "E_PROFILE_INCONSISTENT"
VAL = "E_PROFILE_VALUE"
UNK = "E_PROFILE_UNKNOWN_KEY"

# --------------------------------------------------------------------------- valid profiles


@pytest.mark.parametrize("key", sorted(EXAMPLES))
def test_section_21_examples_validate(key: str) -> None:
    profile = ImportProfile.from_yaml(EXAMPLES[key])
    assert profile.name
    assert len(profile.sha256()) == 64


def test_example_kinds_cover_all_four() -> None:
    kinds = {ImportProfile.from_yaml(t).kind for t in EXAMPLES.values()}
    assert kinds == {"transactions", "positions", "cash", "prices"}


@pytest.mark.parametrize("path", DEMO_PROFILES, ids=lambda p: p.name)
def test_demo_profiles_validate(path: Path) -> None:
    ImportProfile.from_yaml(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("kind", ["transactions", "cash", "positions", "prices"])
def test_minimal_profile_of_each_kind(kind: str) -> None:
    ImportProfile.from_mapping(base(kind))


def test_defaults_and_effective_values() -> None:
    tx = ImportProfile.from_mapping(base("transactions"))
    assert tx.amount_mode == "by_type"
    assert tx.units_mode == "by_type"
    assert tx.formats.date == ("%Y-%m-%d",)
    assert tx.formats.decimal == "." and tx.formats.thousands == "none"
    assert tx.file.sheets.index == 1
    assert tx.table.order == "unknown" and tx.table.end.at == "last_row"
    cash = ImportProfile.from_mapping(base("cash"))
    assert cash.amount_mode == "signed"
    assert cash.balance_check is True  # balance is mapped
    assert (
        ImportProfile.from_mapping(edit(base("cash"), columns__balance=DEL)).balance_check is False
    )
    assert ImportProfile.from_mapping(base("positions")).amount_mode is None


def test_column_forms_and_defaults() -> None:
    data = edit(
        base("transactions"),
        columns__description={"join": ["Concept", {"index": 4}, {"header_starts_with": "Det"}]},
        columns__name={"header": "Fund", "occurrence": 2, "strip_prefix": "X", "strip_suffix": "Y"},
        columns__currency={"const": "EUR"},
    )
    profile = ImportProfile.from_mapping(data)
    cols = profile.columns
    assert cols.date is not None and cols.date.header == "Date"  # string shorthand
    assert cols.description is not None and cols.description.separator == " "
    assert cols.name is not None and cols.name.occurrence == 2
    assert cols.currency is not None and cols.currency.const == "EUR"


def test_metadata_label_defaults() -> None:
    profile = ImportProfile.from_mapping(
        edit(base("cash"), metadata={"account_ref": {"label": {"equals": "Account"}}})
    )
    assert profile.metadata is not None and profile.metadata.account_ref is not None
    ref = profile.metadata.account_ref
    assert (ref.take, ref.distance, ref.within_rows) == ("right", 1, 50)


def test_text_is_nfc_normalised() -> None:
    decomposed = "Fecha\u0301"
    profile = ImportProfile.from_mapping(edit(base("transactions"), columns__date=decomposed))
    assert profile.columns.date is not None
    assert profile.columns.date.header == "Fecha\u0301".replace("a\u0301", "\u00e1")


def test_types_rules_limit_is_500() -> None:
    rules = [{"equals": f"T{i}", "type": "buy"} for i in range(500)]
    ImportProfile.from_mapping(edit(base("transactions"), types__rules=rules))
    rejects(
        edit(base("transactions"), types__rules=[*rules, {"equals": "x", "type": "buy"}]),
        VAL,
        "types.rules",
    )


def test_migrate_is_pure_and_current_version_is_identity() -> None:
    data = base("cash")
    before = copy.deepcopy(data)
    out = migrate_profile(data)
    assert out == before and out is not data
    assert data == before


# --------------------------------------------------------------------------- schema and shape

CASES: list[tuple[str, dict[str, Any], str, str | None]] = []


def case(name: str, data: dict[str, Any], code: str, path: str | None) -> None:
    CASES.append((name, data, code, path))


TX, CASH, POS, PRC = (base(k) for k in ("transactions", "cash", "positions", "prices"))

# top level and generic limits
case("unknown_top_key", edit(TX, foo=1), UNK, "foo")
case("unknown_nested_key", edit(TX, columns__foo="x"), UNK, "columns.foo")
case("missing_schema", edit(TX, schema=DEL), VAL, "schema")
case("schema_future", edit(TX, schema=2), "E_SCHEMA_FUTURE", "schema")
case("schema_string", edit(TX, schema="1"), "E_SCHEMA_FUTURE", "schema")
case("schema_bool", edit(TX, schema=True), "E_SCHEMA_FUTURE", "schema")
case("schema_zero", edit(TX, schema=0), "E_SCHEMA_MIGRATION", "schema")
case("name_missing", edit(TX, name=DEL), VAL, "name")
case("name_too_long", edit(TX, name="x" * 81), VAL, "name")
case("name_control_char", edit(TX, name="a\x07b"), VAL, "name")
case("name_bidi_char", edit(TX, name="a\u202eb"), VAL, "name")
case("name_newline", edit(TX, name="a\nb"), VAL, "name")
case("kind_invalid", edit(TX, kind="loans"), VAL, "kind")
case("strict_int_from_string", edit(TX, table__data_offset="1"), VAL, "table.data_offset")
case("strict_bool_as_int", edit(TX, table__data_offset=True), VAL, "table.data_offset")
case("null_value", edit(TX, description=None), VAL, "description")
case("description_too_long", edit(TX, description="x" * 501), VAL, "description")
case("text_over_256", edit(TX, columns__date="x" * 257), VAL, "columns.date.header")
case(
    "rule_text_over_100", edit(TX, types__rules__0__equals="x" * 101), VAL, "types.rules[0].equals"
)
case("file_requires_type", edit(TX, file={}), VAL, "file.type")
case("file_type_pdf", edit(TX, file__type="pdf"), VAL, "file.type")
case(
    "ignore_rows_over_50",
    edit(TX, ignore_rows=[{"field": "type", "equals": "x"}] * 51),
    VAL,
    "ignore_rows",
)
case("skip_if_empty_over_200", edit(TX, skip_if_empty=["units"] * 201), VAL, "skip_if_empty")

# kind-specific keys (3, 9, 16, 15b)
for _key, _val in (("amount", {"mode": "signed"}), ("units", {"mode": "by_type"})):
    case(f"prices_forbids_{_key}", edit(PRC, **{_key: _val}), INC, _key)
case("prices_forbids_types", edit(PRC, types={"rules": []}), INC, "types")
case("prices_forbids_dedupe", edit(PRC, dedupe=["date"]), INC, "dedupe")
case("prices_forbids_transfers", edit(PRC, transfers={}), INC, "transfers")
for _remote in ("provider", "host", "url", "remote_id", "api_key", "symbol_map", "source"):
    case(f"prices_top_key_{_remote}", edit(PRC, **{_remote: "x"}), UNK, _remote)
    case(f"prices_option_key_{_remote}", edit(PRC, prices={_remote: "x"}), UNK, f"prices.{_remote}")
case("prices_url_column_key", edit(PRC, columns__url="URL"), UNK, "columns.url")
case("positions_forbids_amount", edit(POS, amount={"mode": "signed"}), INC, "amount")
case("positions_forbids_types", edit(POS, types={"rules": []}), INC, "types")
case("positions_forbids_dedupe", edit(POS, dedupe=["isin"]), INC, "dedupe")
case("positions_forbids_transfers", edit(POS, transfers={}), INC, "transfers")
case("cash_forbids_units", edit(CASH, units={"mode": "by_type"}), INC, "units")
case("cash_forbids_transfers", edit(CASH, transfers={}), INC, "transfers")
case("transactions_requires_types", edit(TX, types=DEL), INC, "types")
case("positions_block_in_transactions", edit(TX, positions={}), INC, "positions")
case("cash_block_in_transactions", edit(TX, cash={}), INC, "cash")
case("prices_block_in_cash", edit(CASH, prices={}), INC, "prices")
case("price_option_invalid", edit(PRC, prices={"on_conflict": "merge"}), VAL, "prices.on_conflict")

# columns: kind fields, required fields, locator forms
case("tx_forbids_balance", edit(TX, columns__balance="Bal"), INC, "columns.balance")
case("positions_forbids_date", edit(POS, columns__date="Date"), INC, "columns.date")
case("cash_forbids_isin", edit(CASH, columns__isin="ISIN"), INC, "columns.isin")
case("prices_forbids_units_column", edit(PRC, columns__units="U"), INC, "columns.units")
case("tx_requires_date", edit(TX, columns__date=DEL), INC, "columns.date")
case("cash_requires_date", edit(CASH, columns__date=DEL), INC, "columns.date")
case("prices_requires_date", edit(PRC, columns__date=DEL), INC, "columns.date")
case("prices_requires_price", edit(PRC, columns__price=DEL), INC, "columns.price")
case("positions_requires_instrument", edit(POS, columns__isin=DEL), INC, "columns")
case(
    "positions_requires_units_or_value",
    edit(POS, columns__units=DEL, columns__value=DEL),
    INC,
    "columns.units",
)
case("column_two_forms", edit(TX, columns__date={"header": "a", "index": 1}), INC, "columns.date")
case("column_no_form", edit(TX, columns__date={"strip_prefix": "a"}), INC, "columns.date")
case(
    "occurrence_with_index",
    edit(TX, columns__date={"index": 1, "occurrence": 2}),
    INC,
    "columns.date.occurrence",
)
case(
    "occurrence_over_10",
    edit(TX, columns__date={"header": "a", "occurrence": 11}),
    VAL,
    "columns.date.occurrence",
)
case(
    "separator_without_join",
    edit(TX, columns__date={"header": "a", "separator": "-"}),
    INC,
    "columns.date.separator",
)
case(
    "separator_over_3",
    edit(TX, columns__description={"join": ["a", "b"], "separator": "abcd"}),
    VAL,
    "columns.description.separator",
)
case("join_single", edit(TX, columns__description={"join": ["a"]}), VAL, "columns.description.join")
case(
    "join_over_5",
    edit(TX, columns__description={"join": list("abcdef")}),
    VAL,
    "columns.description.join",
)
case(
    "join_nested_const",
    edit(TX, columns__description={"join": ["a", {"const": "x"}]}),
    INC,
    "columns.description.join[1]",
)
case(
    "join_nested_join",
    edit(TX, columns__description={"join": ["a", {"join": ["b", "c"]}]}),
    INC,
    "columns.description.join[1]",
)
case("const_in_date", edit(TX, columns__date={"const": "2025-01-01"}), INC, "columns.date.const")
case("join_in_isin", edit(TX, columns__isin={"join": ["a", "b"]}), INC, "columns.isin.join")
case(
    "extract_on_name",
    edit(TX, columns__name={"header": "N", "extract": "isin"}),
    INC,
    "columns.name.extract",
)
case(
    "extract_other_value",
    edit(TX, columns__isin={"header": "N", "extract": "regex"}),
    VAL,
    "columns.isin.extract",
)
case(
    "currency_const_invalid",
    edit(TX, columns__currency={"const": "euro"}),
    INC,
    "columns.currency.const",
)
case(
    "currency_const_lowercase",
    edit(TX, columns__currency={"const": "eur"}),
    INC,
    "columns.currency.const",
)
case("column_index_zero", edit(TX, columns__date={"index": 0}), VAL, "columns.date.index")
case("column_index_over_200", edit(TX, columns__date={"index": 201}), VAL, "columns.date.index")
case(
    "column_unknown_key",
    edit(TX, columns__date={"header": "a", "path": "/etc"}),
    UNK,
    "columns.date.path",
)
case("header_none_named_column", edit(TX, table__header="none"), INC, "columns.date")
case(
    "header_none_with_match_headers",
    edit(
        TX,
        table__header="none",
        match={"headers": ["a"]},
        columns={
            "date": {"index": 1},
            "type": {"index": 2},
            "isin": {"index": 3},
            "units": {"index": 4},
            "amount": {"index": 5},
        },
    ),
    INC,
    "match.headers",
)

# match
case("match_empty", edit(TX, match={}), INC, "match")
case(
    "match_cells_over_5",
    edit(TX, match={"cells": [{"row": 1, "column": 1, "equals": "a"}] * 6}),
    VAL,
    "match.cells",
)
case("match_headers_over_30", edit(TX, match={"headers": ["a"] * 31}), VAL, "match.headers")
case("match_header_over_200", edit(TX, match={"headers": ["a" * 201]}), VAL, "match.headers[0]")
case(
    "match_cell_two_conditions",
    edit(TX, match={"cells": [{"row": 1, "column": 1, "equals": "a", "starts_with": "b"}]}),
    INC,
    "match.cells[0]",
)
case(
    "match_cell_contains_not_allowed",
    edit(TX, match={"cells": [{"row": 1, "column": 1, "contains": "a"}]}),
    UNK,
    "match.cells[0].contains",
)
case(
    "match_cell_row_over_200",
    edit(TX, match={"cells": [{"row": 201, "column": 1, "equals": "a"}]}),
    VAL,
    "match.cells[0].row",
)

# file
case("csv_delimiter_invalid", edit(TX, file__delimiter="x"), VAL, "file.delimiter")
case(
    "xlsx_with_delimiter", edit(TX, file={"type": "xlsx", "delimiter": ";"}), INC, "file.delimiter"
)
case("xlsx_with_quote", edit(TX, file={"type": "xlsx", "quote": "none"}), INC, "file.quote")
case(
    "xlsx_with_encoding", edit(TX, file={"type": "xlsx", "encoding": "utf-8"}), INC, "file.encoding"
)
case("xls_with_encoding", edit(TX, file={"type": "xls", "encoding": "utf-8"}), INC, "file.encoding")
case("encoding_invalid", edit(TX, file__encoding="koi8-r"), VAL, "file.encoding")
case(
    "html_with_delimiter",
    edit(TX, file={"type": "html_table", "delimiter": ","}),
    INC,
    "file.delimiter",
)
case("sheet_name_in_csv", edit(TX, file__sheets={"name": "x"}), INC, "file.sheets")
case(
    "sheet_name_in_html",
    edit(TX, file={"type": "html_table", "sheets": {"name_starts_with": "x"}}),
    INC,
    "file.sheets",
)
case("sheets_two_keys", edit(TX, file__sheets={"index": 1, "all": True}), INC, "file.sheets")
case("sheets_empty", edit(TX, file__sheets={}), INC, "file.sheets")
case("sheets_all_false", edit(TX, file__sheets={"all": False}), VAL, "file.sheets.all")
case("sheets_index_zero", edit(TX, file__sheets={"index": 0}), VAL, "file.sheets.index")
case("csv_sheet_index_two", edit(TX, file__sheets={"index": 2}), INC, "file.sheets.index")

# table
case("header_neither_row_nor_find", edit(TX, table__header={"rows": 1}), INC, "table.header")
case(
    "header_row_and_find",
    edit(TX, table__header={"row": 1, "find": {"contains_all": ["a"]}}),
    INC,
    "table.header.find",
)
case("header_row_zero", edit(TX, table__header={"row": 0}), VAL, "table.header.row")
case("header_row_over_200", edit(TX, table__header={"row": 201}), VAL, "table.header.row")
case("header_rows_over_4", edit(TX, table__header={"row": 1, "rows": 5}), VAL, "table.header.rows")
case(
    "header_fill_invalid",
    edit(TX, table__header={"row": 1, "fill": "left"}),
    VAL,
    "table.header.fill",
)
case(
    "header_find_empty",
    edit(TX, table__header={"find": {"contains_all": []}}),
    VAL,
    "table.header.find.contains_all",
)
case(
    "header_find_over_10",
    edit(TX, table__header={"find": {"contains_all": list("abcdefghijk")}}),
    VAL,
    "table.header.find.contains_all",
)
case(
    "header_find_rows_over_200",
    edit(TX, table__header={"find": {"contains_all": ["a"], "within_rows": 201}}),
    VAL,
    "table.header.find.within_rows",
)
case("header_text_other", edit(TX, table__header="first"), VAL, "table.header")
case("data_offset_over_20", edit(TX, table__data_offset=21), VAL, "table.data_offset")
case("order_invalid", edit(TX, table__order="random"), VAL, "table.order")
case(
    "end_before_two_conditions",
    edit(TX, table__end={"before": {"column": 1, "equals": "a", "contains": "b"}}),
    INC,
    "table.end.before",
)
case(
    "end_before_no_condition",
    edit(TX, table__end={"before": {"column": 1}}),
    INC,
    "table.end.before",
)
case(
    "end_before_column_zero",
    edit(TX, table__end={"before": {"column": 0, "equals": "a"}}),
    VAL,
    "table.end.before.column",
)
case(
    "end_before_column_word",
    edit(TX, table__end={"before": {"column": "all", "equals": "a"}}),
    VAL,
    "table.end.before.column",
)
case("end_at_invalid", edit(TX, table__end={"at": "never"}), VAL, "table.end.at")
case(
    "skip_footer_over_50",
    edit(TX, table__end={"skip_footer_rows": 51}),
    VAL,
    "table.end.skip_footer_rows",
)
case(
    "blocks_with_header_row",
    edit(TX, table__blocks={"start": {"column": 1, "starts_with": "C"}, "header_offset": 1}),
    INC,
    "table.header",
)
case(
    "blocks_with_header_none",
    edit(
        TX,
        table={
            "header": "none",
            "blocks": {"start": {"column": 1, "starts_with": "C"}, "header_offset": 1},
        },
        columns={
            "date": {"index": 1},
            "type": {"index": 2},
            "isin": {"index": 3},
            "units": {"index": 4},
            "amount": {"index": 5},
        },
    ),
    INC,
    "table.blocks",
)
_BLOCKS = {"start": {"column": 1, "starts_with": "C"}, "header_offset": 1}
case(
    "blocks_missing_offset",
    edit(TX, table={"header": {"rows": 1}, "blocks": {"start": {"column": 1, "starts_with": "C"}}}),
    VAL,
    "table.blocks.header_offset",
)
case(
    "blocks_offset_over_10",
    edit(TX, table={"header": {"rows": 1}, "blocks": {**_BLOCKS, "header_offset": 11}}),
    VAL,
    "table.blocks.header_offset",
)
case(
    "blocks_capture_unknown_field",
    edit(
        TX,
        table={"header": {"rows": 1}, "blocks": {**_BLOCKS, "capture": {"units": {"column": 1}}}},
    ),
    UNK,
    "table.blocks.capture.units",
)
case(
    "blocks_capture_field_not_in_kind",
    edit(
        CASH,
        table={"header": {"rows": 1}, "blocks": {**_BLOCKS, "capture": {"isin": {"column": 1}}}},
    ),
    INC,
    "table.blocks.capture.isin",
)

# metadata
case(
    "metadata_sheet_name_in_csv",
    edit(CASH, metadata={"account_ref": {"sheet_name": True}}),
    INC,
    "metadata.account_ref.sheet_name",
)
case(
    "metadata_two_forms",
    edit(CASH, metadata={"account_ref": {"const": "a", "cell": {"row": 1, "column": 1}}}),
    INC,
    "metadata.account_ref",
)
case(
    "metadata_take_without_label",
    edit(CASH, metadata={"account_ref": {"const": "a", "take": "right"}}),
    INC,
    "metadata.account_ref.take",
)
case(
    "metadata_same_needs_starts_with",
    edit(CASH, metadata={"account_ref": {"label": {"equals": "a"}, "take": "same"}}),
    INC,
    "metadata.account_ref.take",
)
case(
    "metadata_same_with_distance",
    edit(
        CASH,
        metadata={"account_ref": {"label": {"starts_with": "a"}, "take": "same", "distance": 2}},
    ),
    INC,
    "metadata.account_ref.distance",
)
case(
    "metadata_distance_over_10",
    edit(CASH, metadata={"account_ref": {"label": {"equals": "a"}, "distance": 11}}),
    VAL,
    "metadata.account_ref.distance",
)
case(
    "metadata_label_two_conditions",
    edit(CASH, metadata={"account_ref": {"label": {"equals": "a", "starts_with": "b"}}}),
    INC,
    "metadata.account_ref.label",
)
case(
    "metadata_as_of_not_in_cash",
    edit(CASH, metadata={"as_of": {"const": "x"}}),
    INC,
    "metadata.as_of",
)
case(
    "metadata_isin_not_in_cash", edit(CASH, metadata={"isin": {"const": "x"}}), INC, "metadata.isin"
)
case(
    "metadata_extract_on_currency",
    edit(CASH, metadata={"currency": {"const": "EUR", "extract": "isin"}}),
    INC,
    "metadata.currency.extract",
)
case(
    "metadata_currency_const_invalid",
    edit(CASH, metadata={"currency": {"const": "euros"}}),
    INC,
    "metadata.currency.const",
)
case(
    "metadata_unknown_field",
    edit(CASH, metadata={"amount": {"const": "1"}}),
    UNK,
    "metadata.amount",
)
case(
    "metadata_cell_row_zero",
    edit(CASH, metadata={"account_ref": {"cell": {"row": 0, "column": 1}}}),
    VAL,
    "metadata.account_ref.cell.row",
)

# formats
case("date_directive_j", edit(TX, formats__date=["%j"]), VAL, "formats.date[0]")
case("date_literal_x", edit(TX, formats__date=["%Y-%m-%dx"]), VAL, "formats.date[0]")
case("date_no_day", edit(TX, formats__date=["%Y-%m"]), VAL, "formats.date[0]")
case("date_two_years", edit(TX, formats__date=["%Y %y %m %d"]), VAL, "formats.date[0]")
case("date_repeated_directive", edit(TX, formats__date=["%d %d %m %Y"]), VAL, "formats.date[0]")
case("date_trailing_percent", edit(TX, formats__date=["%d/%m/%Y%"]), VAL, "formats.date[0]")
case("date_python_template", edit(TX, formats__date=["{0:%Y}"]), VAL, "formats.date[0]")
case(
    "date_five_formats",
    edit(TX, formats__date=["%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y-%m-%d", "%Y/%m/%d"]),
    VAL,
    "formats.date",
)
case("date_empty_list", edit(TX, formats__date=[]), VAL, "formats.date")
case(
    "date_duplicate_formats", edit(TX, formats__date=["%d/%m/%Y", "%d/%m/%Y"]), INC, "formats.date"
)
case(
    "decimal_equals_thousands",
    edit(TX, formats={"decimal": ",", "thousands": ","}),
    INC,
    "formats.thousands",
)
case("decimal_invalid", edit(TX, formats__decimal=";"), VAL, "formats.decimal")
case("thousands_invalid", edit(TX, formats__thousands="x"), VAL, "formats.thousands")
case("negative_invalid", edit(TX, formats__negative=["brackets"]), VAL, "formats.negative[0]")
case("negative_empty", edit(TX, formats__negative=[]), VAL, "formats.negative")
case("strip_over_5_items", edit(TX, formats__strip=list("abcdef")), VAL, "formats.strip")
case("strip_item_over_5_chars", edit(TX, formats__strip=["abcdef"]), VAL, "formats.strip[0]")
case(
    "empty_values_item_over_10",
    edit(TX, formats__empty_values=["x" * 11]),
    VAL,
    "formats.empty_values[0]",
)
case("month_names_invalid", edit(TX, formats__month_names="fr"), VAL, "formats.month_names")
case(
    "excel_serial_not_bool",
    edit(TX, formats__excel_serial_dates="yes"),
    VAL,
    "formats.excel_serial_dates",
)

# amount and units
_DC = {"debit": "D", "credit": "C"}
case("debit_credit_without_columns", edit(TX, amount={"mode": "debit_credit"}), INC, "amount.mode")
case(
    "debit_credit_with_amount",
    edit(TX, amount={"mode": "debit_credit"}, columns__debit="D", columns__credit="C"),
    INC,
    "amount.mode",
)
case(
    "debit_without_mode",
    edit(TX, columns__amount=DEL, columns__debit="D", columns__credit="C"),
    INC,
    "amount.mode",
)
case(
    "debit_only",
    edit(TX, columns__amount=DEL, columns__debit="D", amount={"mode": "debit_credit"}),
    INC,
    "amount.mode",
)
case(
    "invert_with_by_type",
    edit(TX, amount={"mode": "by_type", "invert": True}),
    INC,
    "amount.invert",
)
case(
    "indicator_without_mode",
    edit(TX, amount={"indicator": {"column": "I", "positive": ["C"], "negative": ["D"]}}),
    INC,
    "amount.indicator",
)
case(
    "mode_indicator_without_block", edit(TX, amount={"mode": "indicator"}), INC, "amount.indicator"
)
case(
    "indicator_const_column",
    edit(
        TX,
        amount={
            "mode": "indicator",
            "indicator": {"column": {"const": "x"}, "positive": ["C"], "negative": ["D"]},
        },
    ),
    INC,
    "amount.indicator.column",
)
case(
    "indicator_overlap",
    edit(
        TX,
        amount={
            "mode": "indicator",
            "indicator": {"column": "I", "positive": ["C", "d"], "negative": ["D"]},
        },
    ),
    INC,
    "amount.indicator.negative",
)
case(
    "indicator_empty_positive",
    edit(
        TX,
        amount={
            "mode": "indicator",
            "indicator": {"column": "I", "positive": [], "negative": ["D"]},
        },
    ),
    VAL,
    "amount.indicator.positive",
)
case("amount_mode_invalid", edit(TX, amount={"mode": "magic"}), VAL, "amount.mode")
case("cash_amount_missing", edit(CASH, columns__amount=DEL), INC, "columns.amount")
case("tx_amount_missing_without_units_price", edit(TX, columns__amount=DEL), INC, "columns.amount")
case("cash_by_type_without_types", edit(CASH, amount={"mode": "by_type"}), INC, "types")
case("units_without_column", edit(TX, columns__units=DEL, units={"mode": "by_type"}), INC, "units")
case("units_indicator_mismatch", edit(TX, units={"mode": "indicator"}), INC, "units.indicator")
case(
    "units_invert_with_by_type",
    edit(TX, units={"mode": "by_type", "invert": True}),
    INC,
    "units.invert",
)

# types
case(
    "rule_type_buy_in_cash",
    edit(CASH, types={"rules": [{"equals": "x", "type": "buy"}]}),
    INC,
    "types.rules[0].type",
)
case(
    "rule_type_dividend_in_cash",
    edit(CASH, types={"rules": [{"equals": "x", "type": "dividend"}]}),
    INC,
    "types.rules[0].type",
)
case("rule_type_unknown", edit(TX, types__rules__0__type="split"), VAL, "types.rules[0].type")
case(
    "rule_source_unmapped",
    edit(TX, types__rules__0__source="description"),
    INC,
    "types.rules[0].source",
)
case("rule_default_source_unmapped", edit(TX, columns__type=DEL), INC, "types.rules[0].source")
case("rule_two_matchers", edit(TX, types__rules__0__contains="x"), INC, "types.rules[0]")
case("rule_no_matcher", edit(TX, types__rules=[{"type": "buy"}]), INC, "types.rules[0]")
case(
    "rule_regex_key",
    edit(TX, types__rules=[{"regex": "^a.*", "type": "buy"}]),
    UNK,
    "types.rules[0].regex",
)
case(
    "rule_wildcard_key",
    edit(TX, types__rules=[{"matches": "a*", "type": "buy"}]),
    UNK,
    "types.rules[0].matches",
)
case("types_source_invalid", edit(TX, types__source="column"), VAL, "types.source")
case(
    "otherwise_by_sign_in_transactions",
    edit(TX, types__otherwise="by_sign"),
    INC,
    "types.otherwise",
)
case(
    "otherwise_by_sign_with_by_type",
    edit(CASH, types={"otherwise": "by_sign"}, amount={"mode": "by_type"}),
    INC,
    "types.otherwise",
)
case("otherwise_buy_in_cash", edit(CASH, types={"otherwise": "buy"}), INC, "types.otherwise")
case("otherwise_invalid", edit(TX, types__otherwise="skip"), VAL, "types.otherwise")

# special rows, sections, dedupe
case(
    "ignore_field_unmapped",
    edit(TX, ignore_rows=[{"field": "balance", "equals": "x"}]),
    INC,
    "ignore_rows[0].field",
)
case(
    "ignore_field_and_column",
    edit(TX, ignore_rows=[{"field": "type", "column": "T", "equals": "x"}]),
    INC,
    "ignore_rows[0]",
)
case("ignore_no_field_or_column", edit(TX, ignore_rows=[{"equals": "x"}]), INC, "ignore_rows[0]")
case("ignore_no_matcher", edit(TX, ignore_rows=[{"field": "type"}]), INC, "ignore_rows[0]")
case(
    "ignore_two_matchers",
    edit(TX, ignore_rows=[{"field": "type", "equals": "x", "contains": "y"}]),
    INC,
    "ignore_rows[0]",
)
case(
    "ignore_empty_false",
    edit(TX, ignore_rows=[{"field": "type", "empty": False}]),
    VAL,
    "ignore_rows[0].empty",
)
case(
    "ignore_unknown_field_name",
    edit(TX, ignore_rows=[{"field": "color", "equals": "x"}]),
    VAL,
    "ignore_rows[0].field",
)
case(
    "ignore_named_column_without_header",
    edit(
        TX,
        table__header="none",
        columns={
            "date": {"index": 1},
            "type": {"index": 2},
            "isin": {"index": 3},
            "units": {"index": 4},
            "amount": {"index": 5},
        },
        ignore_rows=[{"column": "Name", "equals": "x"}],
    ),
    INC,
    "ignore_rows[0].column",
)
case("skip_if_empty_unmapped", edit(TX, skip_if_empty=["balance"]), INC, "skip_if_empty[0]")
case("skip_if_empty_duplicates", edit(TX, skip_if_empty=["units", "units"]), INC, "skip_if_empty")
case("fill_down_numeric", edit(TX, fill_down=["units"]), INC, "fill_down[0]")
case("fill_down_unmapped", edit(TX, fill_down=["name"]), INC, "fill_down[0]")
case(
    "sections_field_not_in_kind",
    edit(CASH, sections={"column": 1, "field": "isin"}),
    INC,
    "sections.field",
)
case(
    "sections_field_also_mapped",
    edit(TX, sections={"column": 1, "field": "isin"}),
    INC,
    "sections.field",
)
case(
    "sections_prices_account",
    edit(PRC, sections={"column": 1, "field": "account_ref"}),
    INC,
    "sections.field",
)
case(
    "sections_field_invalid",
    edit(TX, sections={"column": 1, "field": "units"}),
    VAL,
    "sections.field",
)
case(
    "sections_column_zero",
    edit(TX, sections={"column": 0, "field": "name"}),
    VAL,
    "sections.column",
)
case("dedupe_unmapped", edit(TX, dedupe=["external_id"]), INC, "dedupe[0]")
case("dedupe_empty", edit(TX, dedupe=[]), VAL, "dedupe")
case("dedupe_duplicates", edit(TX, dedupe=["date", "date"]), INC, "dedupe")
case("dedupe_unknown_field", edit(TX, dedupe=["color"]), VAL, "dedupe[0]")

# transfers and per-kind options
case(
    "transfers_ref_unmapped",
    edit(TX, transfers={"pair_by": "transfer_ref"}),
    INC,
    "transfers.pair_by",
)
case("transfers_max_days_over_31", edit(TX, transfers={"max_days": 32}), VAL, "transfers.max_days")
case(
    "transfers_tolerance_over_5",
    edit(TX, transfers={"amount_tolerance_pct": 6}),
    VAL,
    "transfers.amount_tolerance_pct",
)
case(
    "transfers_tolerance_negative",
    edit(TX, transfers={"amount_tolerance_pct": -0.1}),
    VAL,
    "transfers.amount_tolerance_pct",
)
case(
    "transfers_tolerance_string",
    edit(TX, transfers={"amount_tolerance_pct": "0.5"}),
    VAL,
    "transfers.amount_tolerance_pct",
)
case(
    "opening_balance_needs_order",
    edit(CASH, cash={"opening_balance": "from_first_row"}),
    INC,
    "cash.opening_balance",
)
case(
    "opening_balance_needs_balance",
    edit(
        CASH,
        columns__balance=DEL,
        table__order="ascending",
        cash={"opening_balance": "from_first_row"},
    ),
    INC,
    "cash.opening_balance",
)
case(
    "balance_check_needs_balance",
    edit(CASH, columns__balance=DEL, cash={"balance_check": True}),
    INC,
    "cash.balance_check",
)
case(
    "positions_cash_rows_unmapped",
    edit(POS, positions={"cash_rows": {"field": "name", "starts_with": "Cash"}}),
    INC,
    "positions.cash_rows.field",
)
case("positions_prices_invalid", edit(POS, positions={"prices": "maybe"}), VAL, "positions.prices")


@pytest.mark.parametrize(("name", "data", "code", "path"), CASES, ids=[c[0] for c in CASES])
def test_invalid_profile_is_rejected(
    name: str, data: dict[str, Any], code: str, path: str | None
) -> None:
    rejects(data, code, path)


def test_rejection_cases_are_unique_and_numerous() -> None:
    names = [c[0] for c in CASES]
    assert len(names) == len(set(names))
    assert len(names) > 150


def test_error_messages_never_contain_the_value() -> None:
    secret = "SECRETVALUE-0123"
    for bad in (
        edit(TX, name=secret * 10),
        edit(TX, columns__date={"header": secret, "index": 1}),
        edit(TX, **{"formats__date": [secret]}),
        edit(TX, **{"foo": secret}),
        edit(TX, schema=secret),
    ):
        with pytest.raises(ProfileError) as info:
            ImportProfile.from_mapping(bad)
        assert secret not in str(info.value)
        assert secret not in repr(info.value)
        assert info.value.__cause__ is None
        assert info.value.__context__ is None or info.value.__suppress_context__


def test_profile_models_are_frozen() -> None:
    profile = ImportProfile.from_mapping(base("cash"))
    with pytest.raises(Exception, match="frozen"):
        profile.name = "other"  # type: ignore[misc]


def test_yaml_text_of_examples_has_no_python_tags() -> None:
    for text in EXAMPLES.values():
        assert not re.search(r"!!|&\w|\*\w", text)
        assert isinstance(yaml.safe_load(text), dict)


def test_a_prices_profile_may_not_name_the_instrument() -> None:
    """Then it is only used from the screen of an instrument (SPEC 16.4.9)."""
    assert ImportProfile.from_mapping(PRC).names_instrument
    assert not ImportProfile.from_mapping(edit(PRC, columns__isin=DEL)).names_instrument
