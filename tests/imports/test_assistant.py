"""Mapping assistant (criterion 2): end-to-end scripts that rebuild the canonical examples."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.imports.assistant import AssistantOrderError, ProfileAssistant
from app.imports.batch import ParsedBatch, parse_records
from app.imports.extract import ExtractStats, TableExtractor, file_options
from app.imports.profile import ImportProfile
from app.imports.readers import read_workbook
from app.imports.types import FileType, ImportError_, Limits, ProfileError, Sheet, Workbook
from tests.imports.catalog_fixtures import make_isin
from tests.imports.profile_examples import EXAMPLES

TODAY = date(2026, 12, 20)
ISIN_A = "QZ0000000017"
ISIN_B = make_isin("QZ", "0000000B2")

FUND_FILE = (
    "Trade date;Settlement date;Reference;Operation;ISIN;Fund;Units;NAV;Net amount;Currency\n"
    f"03/03/2025;05/03/2025;R-0001;SUBSCRIPTION;{ISIN_A};Alpha Index Fund;100,000000;16,00;1.600,00;EUR\n"
    f"10/03/2025;12/03/2025;R-0002;REDEMPTION;{ISIN_A};Alpha Index Fund;10,000000;16,50;165,00;EUR\n"
    f"11/03/2025;13/03/2025;R-0003;SWITCH OUT;{ISIN_A};Alpha Index Fund;90,000000;16,00;1.440,00;EUR\n"
    f"11/03/2025;13/03/2025;R-0004;SWITCH IN;{ISIN_B};Beta Index Fund;48,000000;30,00;1.440,00;EUR\n"
    "31/03/2025;31/03/2025;R-0005;CUSTODY FEE Q1;;;;;2,50;EUR\n"
    "01/01/2025;01/01/2025;R-0000;OPENING BALANCE;;;;;0,00;EUR\n"
)

FIXED_FILE = (
    f"20250103|BUY|{ISIN_A}|10.5|D|105.25|Invented purchase\n"
    f"20250110|DIV|{ISIN_A}||C|3.20|Invented dividend\n"
    "20250115|COM|||D|1.00|Invented fee\n"
    "TOTAL|3\n"
).encode("iso-8859-15")


def workbook(profile_text: str, data: bytes) -> Workbook:
    profile = ImportProfile.from_yaml(profile_text)
    return read_workbook(data, FileType.CSV, file_options(profile), Limits())


def run(profile: ImportProfile, wb: Workbook) -> tuple[ParsedBatch, ExtractStats]:
    stats = ExtractStats()
    items = list(TableExtractor().extract(wb, profile, stats))
    return parse_records(items, profile, today=TODAY), stats


def assert_same_import(built: ImportProfile, example: ImportProfile, wb: Workbook) -> None:
    got, got_stats = run(built, wb)
    want, want_stats = run(example, wb)
    assert got.errors == [] and want.errors == []
    assert got.rows and got.rows == want.rows
    assert got.ignored == want.ignored
    assert got.transfers == want.transfers
    assert got_stats == want_stats


# --------------------------------------------------------------------------- 21.1


def script_21_1(a: ProfileAssistant) -> None:
    a.set_kind("transactions")
    a.set_name("Example Fund Manager - operations")
    a.set_file(encoding="utf-8", delimiter=";")
    a.set_table(header_row=1, order="ascending")
    a.map_column("date", header="Trade date")
    a.map_column("value_date", header="Settlement date")
    a.map_column("external_id", header="Reference")
    a.map_column("type", header="Operation")
    a.map_column("isin", header="ISIN")
    a.map_column("name", header="Fund")
    a.map_column("units", header="Units")
    a.map_column("price", header="NAV")
    a.map_column("amount", header="Net amount")
    a.map_column("currency", header="Currency")
    a.set_formats(date=["%d/%m/%Y"], decimal=",", thousands=".")
    a.set_amount("by_type")
    a.set_units("by_type")
    for how, text, kind in (
        ("equals", "SUBSCRIPTION", "buy"),
        ("equals", "REDEMPTION", "sell"),
        ("equals", "SWITCH IN", "transfer_in"),
        ("equals", "SWITCH OUT", "transfer_out"),
        ("starts_with", "CUSTODY FEE", "fee"),
    ):
        a.add_type_rule(how, text, kind)  # type: ignore[arg-type]
    a.add_ignore_row(field="type", equals="OPENING BALANCE")
    a.set_transfers(pair_by="amount", max_days=5)
    a.set_match(headers=["Trade date", "ISIN", "Units", "Net amount"])


def test_end_to_end_21_1_gives_the_canonical_yaml_and_the_same_import() -> None:
    example = ImportProfile.from_yaml(EXAMPLES["21.1"])
    wb = workbook(EXAMPLES["21.1"], FUND_FILE.encode())
    assistant = ProfileAssistant(wb, today=TODAY)
    script_21_1(assistant)
    built = assistant.build()
    assert built.yaml == example.to_yaml()
    assert built.sha256 == example.sha256()
    assert ImportProfile.from_yaml(built.yaml) == built.profile
    assert_same_import(built.profile, example, wb)
    batch, stats = run(built.profile, wb)
    assert len(batch.rows) == 5 and stats.ignored == 1
    assert len(batch.transfers.pairs) == 1


def test_proposal_for_the_fund_file() -> None:
    wb = workbook(EXAMPLES["21.1"], FUND_FILE.encode())
    proposal = ProfileAssistant(wb, today=TODAY).propose()
    assert proposal.header_row == 1
    assert proposal.date_formats == ("%d/%m/%Y",)
    assert (proposal.decimal, proposal.thousands) == (",", ".")
    by_header = {c.header: c for c in proposal.columns}
    assert by_header["Trade date"].data_type == "date"
    assert by_header["Trade date"].suggested_fields[0] == "date"
    assert by_header["Settlement date"].suggested_fields[0] == "value_date"
    assert (
        by_header["Units"].data_type == "number"
        and by_header["Units"].suggested_fields[0] == "units"
    )
    assert by_header["Net amount"].suggested_fields[0] == "amount"
    assert by_header["ISIN"].suggested_fields[0] == "isin"
    assert by_header["Operation"].data_type == "text"
    assert proposal.delimiter_hint is None


# --------------------------------------------------------------------------- 21.5


def script_21_5(a: ProfileAssistant) -> None:
    a.set_kind("transactions")
    a.set_name("Example Savings Bank - fixed layout export")
    a.set_file(encoding="iso-8859-15", delimiter="|", quote="none")
    a.set_table(no_header=True, skip_footer_rows=1)
    a.map_column("date", index=1)
    a.map_column("type", index=2)
    a.map_column("isin", index=3)
    a.map_column("units", index=4)
    a.map_column("amount", index=6)
    a.map_column("currency", const="EUR")
    a.map_column("description", index=7)
    a.set_formats(date=["%Y%m%d"], decimal=".")
    a.set_amount("indicator", indicator_column={"index": 5}, positive=["C"], negative=["D"])
    a.set_units("by_type")
    for text, kind in (("BUY", "buy"), ("SEL", "sell"), ("DIV", "dividend"), ("COM", "fee")):
        a.add_type_rule("equals", text, kind)


def test_end_to_end_21_5_without_header_gives_the_canonical_yaml() -> None:
    example = ImportProfile.from_yaml(EXAMPLES["21.5"])
    wb = workbook(EXAMPLES["21.5"], FIXED_FILE)
    assistant = ProfileAssistant(wb, today=TODAY)
    script_21_5(assistant)
    built = assistant.build()
    assert built.yaml == example.to_yaml()
    assert built.sha256 == example.sha256()
    assert_same_import(built.profile, example, wb)
    assert len(run(built.profile, wb)[0].rows) == 3


def test_proposal_without_header_row() -> None:
    wb = workbook(EXAMPLES["21.5"], FIXED_FILE)
    proposal = ProfileAssistant(wb, today=TODAY).propose()
    assert proposal.header_row is None
    assert proposal.date_formats == ("%Y%m%d",)
    assert [c.data_type for c in proposal.columns][:1] == ["date"]


# --------------------------------------------------------------------------- proposals


def csv_book(rows: list[list[str | None]]) -> Workbook:
    return Workbook(FileType.CSV, (Sheet("csv", tuple(tuple(r) for r in rows)),))


def test_header_is_found_below_a_metadata_block() -> None:
    wb = csv_book(
        [
            ["Statement", "Invented"],
            [None, None],
            ["Day", "Memo", "Money"],
            ["2025-03-03", "Invented", "10.50"],
            ["2025-03-04", "Invented", "(2.25)"],
        ]
    )
    proposal = ProfileAssistant(wb, today=TODAY).propose()
    assert proposal.header_row == 3
    assert proposal.date_formats == ("%Y-%m-%d",)
    assert proposal.decimal == "." and proposal.negative == ("leading_minus", "parentheses")


def test_spanish_month_names_are_proposed() -> None:
    wb = csv_book([["Fecha", "Importe"], ["03 mar 2025", "1,50"], ["04 abr 2025", "2,75"]])
    proposal = ProfileAssistant(wb, today=TODAY).propose()
    assert proposal.date_formats == ("%d %b %Y",) and proposal.month_names == "es"
    assert proposal.decimal == ","


def test_delimiter_hint_for_a_csv_read_with_the_wrong_delimiter() -> None:
    wb = csv_book([["a;b;c"], ["1;2;3"], ["4;5;6"]])
    assert ProfileAssistant(wb, today=TODAY).propose().delimiter_hint == ";"


def test_distinct_values_and_match_suggestion() -> None:
    wb = workbook(EXAMPLES["21.1"], FUND_FILE.encode())
    a = ProfileAssistant(wb, today=TODAY)
    a.set_kind("transactions")
    with pytest.raises(AssistantOrderError):
        a.distinct_values(4)
    a.set_table(header_row=1)
    assert "SWITCH IN" in a.distinct_values(4)
    assert a.suggest_match_headers() == ["fund", "nav"]
    assert all(h not in ("date", "amount") for h in a.suggest_match_headers())


# --------------------------------------------------------------------------- validation per step


def assistant_21_1() -> ProfileAssistant:
    wb = workbook(EXAMPLES["21.1"], FUND_FILE.encode())
    a = ProfileAssistant(wb, today=TODAY)
    a.set_kind("transactions")
    a.set_table(header_row=1)
    return a


def test_steps_need_their_predecessors() -> None:
    wb = workbook(EXAMPLES["21.1"], FUND_FILE.encode())
    a = ProfileAssistant(wb)
    with pytest.raises(AssistantOrderError):
        a.map_column("date", header="Trade date")
    with pytest.raises(AssistantOrderError):
        a.set_amount("signed")
    a.set_kind("transactions")
    with pytest.raises(AssistantOrderError):
        a.map_column("date", header="Trade date")
    with pytest.raises(ProfileError):
        a.build()  # the name is missing


def test_unknown_or_ambiguous_columns_are_rejected_with_the_path() -> None:
    a = assistant_21_1()
    with pytest.raises(ProfileError) as info:
        a.map_column("date", header="Nope")
    assert (info.value.code, info.value.path) == ("E_COLUMN_NOT_FOUND", "columns.date")
    assert "Nope" not in str(info.value)
    with pytest.raises(ProfileError) as info:
        a.map_column("date", index=99)
    assert info.value.code == "E_COLUMN_NOT_FOUND"
    with pytest.raises(ProfileError) as info:
        a.map_column("date", header_starts_with="N")  # "NAV" and "Net amount"
    assert info.value.code == "E_COLUMN_AMBIGUOUS"
    a.map_column("date", header_starts_with="Trade")


def test_ambiguous_header_needs_occurrence() -> None:
    wb = csv_book([["Day", "Amount", "Amount"], ["2025-03-03", "1", "2"]])
    a = ProfileAssistant(wb, today=TODAY)
    a.set_kind("cash")
    a.set_table(header_row=1)
    with pytest.raises(ProfileError) as info:
        a.map_column("amount", header="Amount")
    assert info.value.code == "E_COLUMN_AMBIGUOUS"
    a.map_column("amount", header="Amount", occurrence=2)
    with pytest.raises(ProfileError) as info:
        a.map_column("balance", header="Amount", occurrence=3)
    assert info.value.code == "E_COLUMN_NOT_FOUND"


def test_invalid_answers_name_the_key() -> None:
    a = assistant_21_1()
    cases = [
        (lambda: a.set_formats(date=["%Q"]), "formats"),
        (lambda: a.set_formats(decimal=",", thousands=","), "formats.thousands"),
        (lambda: a.add_type_rule("equals", "X", "nonsense"), "types.rules[0]"),
        (lambda: a.map_column("balance", header="Units"), "columns.balance"),
        (lambda: a.map_column("date", const="x", header="Trade date"), "columns.date"),
        (lambda: a.set_amount("indicator"), "amount"),
        (
            lambda: a.set_amount(
                "by_type", indicator_column={"index": 2}, positive=["a"], negative=["a"]
            ),
            "amount",
        ),
        (lambda: a.set_transfers(max_days=99), "transfers"),
        (lambda: a.set_match(headers=["Not in file"]), "match.headers[0]"),
        (lambda: a.set_match(), "match"),
        (lambda: a.set_dedupe([]), "dedupe"),
        (lambda: a.set_name("x" * 81), "name"),
        (lambda: a.set_kind("nope"), "kind"),  # type: ignore[arg-type]
    ]
    for number, (call, path) in enumerate(cases):
        with pytest.raises(ProfileError) as info:
            call()
        assert (info.value.path or "").startswith(path), (number, path, info.value.path)


def test_fields_of_other_kinds_are_rejected() -> None:
    a = assistant_21_1()
    with pytest.raises(ProfileError):
        a.map_column("as_of", header="Trade date")  # positions only
    a.set_kind("positions")
    with pytest.raises(ProfileError):
        a.set_amount("signed")


def test_build_reports_what_is_missing() -> None:
    a = assistant_21_1()
    with pytest.raises(ProfileError) as info:
        a.build()
    assert info.value.path == "name"
    a.set_name("Invented")
    a.map_column("date", header="Trade date")
    with pytest.raises(ProfileError):  # types are required in transactions
        a.build()


def test_numbers_in_a_valid_profile_survive_the_round_trip() -> None:
    a = assistant_21_1()
    a.set_name("Invented")
    a.map_column("date", header="Trade date")
    a.map_column("type", header="Operation")
    a.map_column("isin", header="ISIN")
    a.map_column("units", header="Units")
    a.map_column("amount", header="Net amount")
    a.set_formats(date=["%d/%m/%Y"], decimal=",", thousands=".")
    a.add_type_rule("equals", "SUBSCRIPTION", "buy")
    a.set_transfers(amount_tolerance_pct=Decimal("1.5"))
    built = a.build()
    assert ImportProfile.from_yaml(built.yaml).sha256() == built.sha256
    assert "amount_tolerance_pct: 1.5" in built.yaml


def test_workbooks_that_cannot_be_mapped_are_refused() -> None:
    with pytest.raises(ImportError_):
        ProfileAssistant(Workbook(FileType.PP_XML, ()))
    with pytest.raises(ImportError_):
        ProfileAssistant(csv_book([["a"]]), sheet=2)
