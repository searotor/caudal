""" "Prepare for the community": the folder built from a profile passes the catalog checks.

Every profile here is invented.
"""

from __future__ import annotations

import io
import zipfile
from datetime import date
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.imports.catalog_ci import check_folder
from app.imports.community import (
    CheckFailed,
    ManualSample,
    Prepared,
    Submission,
    build_binary,
    prepare,
)
from app.imports.profile import ImportProfile
from app.imports.types import ProfileError

TODAY = date(2026, 6, 1)
SUBMISSION = Submission("Invented Bank Z", "es", "Invented ledger download", "2026-05")


def _cash(file: dict[str, Any], **extra: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "schema": 1,
        "name": "Invented Bank Z - account",
        "kind": "cash",
        "match": {"headers": ["Zorbland ref", "Quuxmove date", "Blargo amount"]},
        "file": file,
        "table": {"header": {"row": 1}, "order": "ascending"},
        "columns": {
            "date": "Quuxmove date",
            "external_id": "Zorbland ref",
            "description": "Memo",
            "amount": "Blargo amount",
            "balance": "Running total",
            "currency": {"const": "EUR"},
        },
        "formats": {"date": ["%d/%m/%Y"], "decimal": ",", "thousands": "."},
        "cash": {"opening_balance": "from_first_row"},
    }
    data.update(extra)
    return data


def _trades(**extra: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "schema": 1,
        "name": "Invented Broker Z - operations",
        "kind": "transactions",
        "match": {"headers": ["Zorbland op", "Quuxmove date", "Blargo units"]},
        "file": {"type": "csv", "delimiter": ";"},
        "table": {"header": {"find": {"contains_all": ["Zorbland op"]}}, "order": "descending"},
        "columns": {
            "date": "Quuxmove date",
            "type": "Zorbland op",
            "isin": {"header": "Fund", "extract": "isin"},
            "name": "Fund",
            "units": "Blargo units",
            "price": "Price",
            "amount": "Net",
        },
        "formats": {"date": ["%d %b %Y"], "month_names": "es", "decimal": ","},
        "types": {
            "rules": [
                {"equals": "Purchase", "type": "buy"},
                {"starts_with": "Sale", "type": "sell"},
                {"contains": "payout", "type": "dividend"},
                {"equals": "Switch in", "type": "transfer_in"},
                {"equals": "Switch out", "type": "transfer_out"},
                {"contains": "custody", "type": "fee"},
                {"equals": "Opening note", "type": "ignore"},
            ]
        },
    }
    data.update(extra)
    return data


SHAPES: dict[str, dict[str, Any]] = {
    "csv": _cash({"type": "csv", "delimiter": ";", "encoding": "cp1252"}),
    "xlsx": _cash({"type": "xlsx"}, table={"header": {"row": 6}, "order": "descending"}),
    "xls": _cash({"type": "xls"}),
    "html": _cash({"type": "html_table", "sheets": {"index": 2}}),
    "trades": _trades(),
    "indicator": _cash(
        {"type": "csv"},
        amount={"mode": "indicator", "indicator": {"column": "D/C", "positive": ["H"],
                                                   "negative": ["D"]}},
    ),
    "debit_credit": _cash(
        {"type": "xlsx"},
        columns={"date": "Quuxmove date", "external_id": "Zorbland ref",
                 "description": "Memo", "debit": "Blargo amount", "credit": "Paid in"},
        amount={"mode": "debit_credit"},
        cash={},
    ),
    "by_type_index": _cash(
        {"type": "csv", "delimiter": "|"},
        match=None,
        columns={"date": {"index": 1}, "type": {"index": 2}, "amount": {"index": 4},
                 "description": {"header_starts_with": "Memo"}},
        amount={"mode": "by_type"},
        types={"rules": [{"contains": "interest", "type": "interest"},
                         {"contains": "charge", "type": "fee"}]},
        cash={},
    ),
    "positions": {
        "schema": 1,
        "name": "Invented Broker Z - holdings",
        "kind": "positions",
        "match": {"headers": ["Frobnic asset", "Wibble units", "Plugh valuation"]},
        "file": {"type": "xlsx"},
        "table": {"header": {"row": 1}},
        "columns": {"as_of": "Plugh date", "name": "Frobnic asset", "units": "Wibble units",
                    "value": "Plugh valuation", "currency": "Ccy"},
    },
    "prices": {
        "schema": 1,
        "name": "Invented Manager Z - prices",
        "kind": "prices",
        "match": {"headers": ["Frobnic day", "Wibble quote", "Plugh code"]},
        "file": {"type": "csv"},
        "table": {"header": {"row": 1}},
        "columns": {"date": "Frobnic day", "price": "Wibble quote", "isin": "Plugh code"},
    },
}  # fmt: skip
# columns located by number carry their match headers
SHAPES["by_type_index"]["match"] = {"headers": ["Zorbland ref", "Quuxmove kind", "Blargo sum"]}


def _profile(data: dict[str, Any]) -> ImportProfile:
    return ImportProfile.from_mapping({k: v for k, v in data.items() if v is not None})


def _prepare(data: dict[str, Any], tmp_path: Path) -> Prepared:
    return prepare(_profile(data), SUBMISSION, today=TODAY, workdir=tmp_path / "work")


@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_generated_folder_passes_the_catalog_checks(shape: str, tmp_path: Path) -> None:
    prepared = _prepare(SHAPES[shape], tmp_path)
    archive = zipfile.ZipFile(io.BytesIO(prepared.zip_bytes()))
    names = archive.namelist()
    sample = next(n for n in names if n.startswith("sample."))
    assert sorted(names) == sorted(["profile.yaml", "meta.yaml", "expected.json", sample])
    folder = tmp_path / "catalog"
    folder.mkdir()
    archive.extractall(folder)
    result = check_folder(folder, prepared.ref, build_binary)
    assert result.findings == []
    assert result.summary is not None
    assert 5 <= result.summary.counts["rows"] + result.summary.counts["ignored_by_type"] <= 10
    assert yaml.safe_load((folder / "meta.yaml").read_text())["contributed"] == "2026-06-01"
    assert not list((tmp_path / "work").iterdir())  # nothing is left behind


@pytest.mark.parametrize(
    "extra",
    [
        {"ignore_rows": [{"field": "description", "equals": "Total"}]},
        {"table": {"header": {"row": 1, "rows": 2}, "order": "ascending"}},
        {"table": {"header": {"row": 1}, "end": {"skip_footer_rows": 1}, "order": "ascending"}},
        {"file": {"type": "xlsx", "sheets": {"all": True}}},
        {"metadata": {"account_ref": {"cell": {"row": 1, "column": 1}}}},
        {"sections": {"column": 1, "field": "account_ref"}},
    ],
)
def test_a_structure_that_needs_a_person_is_refused(extra: dict[str, Any], tmp_path: Path) -> None:
    with pytest.raises(ManualSample):
        _prepare({**SHAPES["csv"], **extra}, tmp_path)


def test_personal_data_in_the_profile_gives_no_folder(tmp_path: Path) -> None:
    with pytest.raises(CheckFailed) as info:
        _prepare({**SHAPES["csv"], "description": "ask someone@example.com"}, tmp_path)
    assert info.value.problems[0][0] == "E_COM_PERSONAL_DATA"
    assert "example.com" not in str(info.value.problems)  # the value is never repeated


def test_a_holder_name_in_the_profile_gives_no_folder(tmp_path: Path) -> None:
    with pytest.raises(CheckFailed):
        prepare(
            _profile({**SHAPES["csv"], "name": "Zyxa account"}),
            SUBMISSION,
            today=TODAY,
            workdir=tmp_path,
            holder_names=["Zyxa"],
        )


_TEXT = st.text(
    st.characters(codec="utf-8", exclude_categories=["Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"]),
    min_size=1,
    max_size=12,
)
_LOCATOR = st.one_of(
    _TEXT,
    st.builds(lambda n: {"index": n}, st.integers(1, 60)),
    st.builds(lambda t: {"header_starts_with": t}, _TEXT),
    st.builds(lambda t, n: {"header": t, "occurrence": n}, _TEXT, st.integers(1, 3)),
)


_COLUMNS = {  # kind: (always mapped, maybe mapped)
    "cash": (("date", "amount"), ("description", "type", "balance", "currency", "external_id")),
    "transactions": (
        ("date", "amount", "type"),
        ("description", "isin", "name", "ticker", "units", "price", "currency"),
    ),
    "positions": (("as_of", "name", "units", "value"), ("isin", "price", "cost", "currency")),
    "prices": (("date", "price", "isin"), ("price_currency",)),
}


@st.composite
def _profiles(draw: st.DrawFn) -> dict[str, Any]:
    ftype = draw(st.sampled_from(["csv", "xlsx", "xls", "html_table"]))
    file: dict[str, Any] = {"type": ftype}
    if ftype == "csv":
        file["delimiter"] = draw(st.sampled_from([",", ";", "\t", "|"]))
        file["quote"] = draw(st.sampled_from(['"', "'", "none"]))
        file["encoding"] = draw(st.sampled_from(["utf-8", "cp1252"]))
    elif ftype in ("xls", "xlsx") and draw(st.booleans()):
        file["sheets"] = {"name": draw(_TEXT)}
    kind = draw(st.sampled_from(sorted(_COLUMNS)))
    always, maybe = _COLUMNS[kind]
    fields = [*always, *draw(st.sets(st.sampled_from(maybe)))]
    columns = {f: draw(_LOCATOR) for f in fields}
    rules = draw(
        st.lists(
            st.builds(
                lambda op, text, kind: {op: text, "type": kind},
                st.sampled_from(["equals", "starts_with", "contains"]),
                _TEXT,
                st.sampled_from(
                    ["fee", "interest", "contribution", "adjustment", "ignore"]
                    if kind == "cash"
                    else ["buy", "sell", "dividend", "transfer_in", "fee", "ignore"]
                ),
            ),
            max_size=4,
        )
    )
    mode = draw(st.sampled_from(["signed", "by_type", "debit_credit", "indicator"]))
    amount: dict[str, Any] = {"mode": mode}
    if "amount" not in columns:
        mode, amount = "signed", {"mode": "signed"}
    if mode == "indicator":
        marks = {"positive": ["H"], "negative": [draw(_TEXT)]}
        amount["indicator"] = {"column": draw(_TEXT), **marks}
    if mode == "debit_credit":
        del columns["amount"]
        columns["debit"], columns["credit"] = draw(_LOCATOR), draw(_LOCATOR)
    header: Any = draw(
        st.one_of(
            st.builds(lambda r: {"row": r}, st.integers(1, 40)),
            st.builds(lambda t: {"find": {"contains_all": [t]}}, _TEXT),
            st.just("none"),
        )
    )
    data = {
        "schema": 1,
        "name": "Invented profile",
        "kind": kind,
        # two names suffice with one non generic, four at a fixed header row
        "match": {"headers": draw(st.lists(_TEXT, min_size=2, max_size=5, unique=True))},
        "file": file,
        "table": {
            "header": header,
            "data_offset": draw(st.integers(0, 3)),
            "order": draw(st.sampled_from(["ascending", "descending", "unknown"])),
        },
        "columns": columns,
        "formats": {
            "date": [draw(st.sampled_from(["%Y-%m-%d", "%d.%m.%y", "%d %B %Y %H:%M"]))],
            "decimal": draw(st.sampled_from([".", ","])),
            "negative": [draw(st.sampled_from(["leading_minus", "parentheses"]))],
        },
    }
    if kind in ("cash", "transactions"):
        data["amount"] = amount
        data["types"] = {
            "source": "type" if "type" in columns else "description",
            "rules": rules,
            "otherwise": draw(st.sampled_from(["error", "ignore", "fee"])),
        }
    return data


@given(data=_profiles())
@settings(max_examples=200, deadline=None, suppress_health_check=[HealthCheck.filter_too_much])
def test_any_supported_profile_gives_a_checked_folder_or_a_refusal(
    data: dict[str, Any], tmp_path_factory: pytest.TempPathFactory
) -> None:
    try:
        profile = ImportProfile.from_mapping(data)
    except ProfileError:
        return
    try:
        prepared = prepare(profile, SUBMISSION, today=TODAY, workdir=tmp_path_factory.mktemp("h"))
    except (ManualSample, CheckFailed):
        return
    archive = zipfile.ZipFile(io.BytesIO(prepared.zip_bytes()))
    assert archive.testzip() is None
    names = sorted(archive.namelist())
    assert names[:3] == ["expected.json", "meta.yaml", "profile.yaml"] and len(names) == 4
    assert names[3] in ("sample.csv", "sample.html", "sample.txt")


@pytest.mark.parametrize("shape", ["csv", "xlsx", "html"])
@pytest.mark.parametrize("text", ['=HYPERLINK("https://x.example","y")', "@SUM(1+1)", "-2+3"])
def test_a_formula_in_the_profile_gives_no_sample(shape: str, text: str, tmp_path: Path) -> None:
    data = SHAPES[shape]
    hostile = {
        "match": {"headers": [*data["match"]["headers"], text]},
        "columns": {**data["columns"], "description": text},
        "types": {"source": "description", "rules": [{"starts_with": text, "type": "fee"}]},
    }
    for key, value in hostile.items():
        with pytest.raises(ManualSample) as info:
            _prepare({**data, key: value}, tmp_path)
        assert info.value.reasons == ("formula",), key


@pytest.mark.parametrize("quote", ["'", "none", '"'])
@pytest.mark.parametrize("delimiter", [";", ",", "\t", "|"])
def test_a_formula_inside_double_quotes_gives_no_sample(
    quote: str, delimiter: str, tmp_path: Path
) -> None:
    # With another quote (or none) the double quotes reach the file, and a spreadsheet drops them.
    data = SHAPES["csv"]
    file = {"type": "csv", "delimiter": delimiter, "quote": quote}
    match = {"headers": [*data["match"]["headers"], '"=1+1"']}
    with pytest.raises(ManualSample) as info:
        _prepare({**data, "file": file, "match": match}, tmp_path)
    assert info.value.reasons == ("formula",)


@pytest.mark.parametrize("quote", ["'", "none"])
@pytest.mark.parametrize("cells", [('"-1', '2*A1"'), ('x";"-1', '2*A1";"x')])
def test_a_formula_split_over_two_cells_gives_no_sample(
    quote: str, cells: tuple[str, str], tmp_path: Path
) -> None:
    data = SHAPES["csv"]
    file = {"type": "csv", "delimiter": ",", "quote": quote}
    match = {"headers": [*data["match"]["headers"], *cells]}
    with pytest.raises(ManualSample) as info:
        _prepare({**data, "file": file, "match": match}, tmp_path)
    assert info.value.reasons == ("formula",)


def test_a_formula_as_sheet_name_gives_no_sample(tmp_path: Path) -> None:
    with pytest.raises(ManualSample) as info:
        _prepare({**SHAPES["xlsx"], "file": {"type": "xlsx", "sheets": {"name": "=1+1"}}}, tmp_path)
    assert info.value.reasons == ("formula",)
