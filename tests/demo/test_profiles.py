"""Demo profiles (SPEC 13, phase 3, criteria 1 and 13).

Every profile of demo/profiles/ validates with the v1 model (ImportProfile.from_yaml), and every
capability of criterion 1 is used by at least one profile. The capability table of demo/README.md
(es and en share it) is checked against the keys of the YAML: each row names a profile that really
uses the capability, and every capability of the list has a row.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

from app.imports.profile import ImportProfile

REPO = Path(__file__).resolve().parents[2]
PROFILES = REPO / "demo" / "profiles"
README = REPO / "demo" / "README.md"

Profile = dict[str, Any]


def _load(path: Path) -> Profile:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _locators(p: Profile) -> Iterator[Any]:
    """Every column, metadata and block-capture locator of a profile."""
    yield from (p.get("columns") or {}).values()
    yield from (p.get("metadata") or {}).values()
    blocks = (p.get("table") or {}).get("blocks") or {}
    yield from ((blocks.get("capture") or {}).values())


def _any_locator(p: Profile, test: Callable[[dict[str, Any]], bool]) -> bool:
    return any(isinstance(loc, dict) and test(loc) for loc in _locators(p))


def _header(p: Profile) -> Any:
    return (p.get("table") or {}).get("header")


def _rules(p: Profile) -> list[dict[str, Any]]:
    return list(((p.get("types") or {}).get("rules")) or [])


def _amount_mode(p: Profile) -> str | None:
    amount = p.get("amount") or {}
    if "mode" in amount:
        return str(amount["mode"])
    return "by_type" if p.get("kind") == "transactions" else None


def _date_formats(p: Profile) -> list[str]:
    return list((p.get("formats") or {}).get("date") or [])


# Each capability of criterion 1 maps to a predicate over a profile's YAML keys.
CAPABILITIES: dict[str, Callable[[Profile], bool]] = {
    "kind:transactions": lambda p: p.get("kind") == "transactions",
    "kind:positions": lambda p: p.get("kind") == "positions",
    "kind:cash": lambda p: p.get("kind") == "cash",
    "kind:prices": lambda p: p.get("kind") == "prices",
    "counterparty": lambda p: "counterparty" in (p.get("columns") or {}),
    "file:csv": lambda p: (p.get("file") or {}).get("type") == "csv",
    "file:xls": lambda p: (p.get("file") or {}).get("type") == "xls",
    "file:xlsx": lambda p: (p.get("file") or {}).get("type") == "xlsx",
    "file:html_table": lambda p: (p.get("file") or {}).get("type") == "html_table",
    "header:two_rows_merged": lambda p: (
        isinstance(_header(p), dict)
        and _header(p).get("rows") == 2
        and _header(p).get("fill", "right") == "right"
    ),
    "header:find": lambda p: isinstance(_header(p), dict) and "find" in _header(p),
    "header:none_index": lambda p: (
        _header(p) == "none"
        and all(
            isinstance(v, dict) and ("index" in v or "const" in v)
            for v in (p.get("columns") or {}).values()
        )
    ),
    "column:occurrence": lambda p: _any_locator(p, lambda loc: "occurrence" in loc),
    "column:header_starts_with": lambda p: _any_locator(p, lambda loc: "header_starts_with" in loc),
    "column:const": lambda p: _any_locator(p, lambda loc: "const" in loc),
    "column:join": lambda p: _any_locator(p, lambda loc: "join" in loc),
    "column:extract_isin": lambda p: _any_locator(p, lambda loc: loc.get("extract") == "isin"),
    "metadata:cell": lambda p: any(
        isinstance(v, dict) and "cell" in v for v in (p.get("metadata") or {}).values()
    ),
    "metadata:label_right": lambda p: any(
        isinstance(v, dict) and "label" in v and v.get("take", "right") == "right"
        for v in (p.get("metadata") or {}).values()
    ),
    "metadata:label_same": lambda p: any(
        isinstance(v, dict) and "label" in v and v.get("take") == "same"
        for v in (p.get("metadata") or {}).values()
    ),
    "metadata:sheet_name": lambda p: any(
        isinstance(v, dict) and v.get("sheet_name") is True
        for v in (p.get("metadata") or {}).values()
    ),
    "sheets:all": lambda p: ((p.get("file") or {}).get("sheets") or {}).get("all") is True,
    "blocks:capture": lambda p: bool(((p.get("table") or {}).get("blocks") or {}).get("capture")),
    "sections": lambda p: "sections" in p,
    "fill_down": lambda p: "fill_down" in p,
    "end:before": lambda p: "before" in ((p.get("table") or {}).get("end") or {}),
    "end:skip_footer_rows": lambda p: (
        ((p.get("table") or {}).get("end") or {}).get("skip_footer_rows", 0) > 0
    ),
    "ignore_rows": lambda p: "ignore_rows" in p,
    "skip_if_empty": lambda p: "skip_if_empty" in p,
    "amount:signed": lambda p: _amount_mode(p) == "signed",
    "amount:signed_invert": lambda p: (
        _amount_mode(p) == "signed" and bool((p.get("amount") or {}).get("invert"))
    ),
    "amount:debit_credit": lambda p: _amount_mode(p) == "debit_credit",
    "amount:indicator": lambda p: _amount_mode(p) == "indicator",
    "amount:by_type": lambda p: _amount_mode(p) == "by_type",
    "types:equals": lambda p: any("equals" in r for r in _rules(p)),
    "types:starts_with": lambda p: any("starts_with" in r for r in _rules(p)),
    "types:contains": lambda p: any("contains" in r for r in _rules(p)),
    "types:otherwise_by_sign": lambda p: ((p.get("types") or {}).get("otherwise")) == "by_sign",
    "types:fee_refund": lambda p: any(r.get("type") == "fee_refund" for r in _rules(p)),
    "format:decimal_comma_thousands_dot": lambda p: (
        (p.get("formats") or {}).get("decimal") == ","
        and (p.get("formats") or {}).get("thousands") == "."
    ),
    "format:negative_parentheses": lambda p: (
        "parentheses" in ((p.get("formats") or {}).get("negative") or [])
    ),
    "format:strip": lambda p: bool((p.get("formats") or {}).get("strip")),
    "format:month_names_es": lambda p: (
        (p.get("formats") or {}).get("month_names") == "es"
        and any("%b" in f for f in _date_formats(p))
    ),
    "table:order_descending_balance_check": lambda p: (
        (p.get("table") or {}).get("order") == "descending"
        and "balance" in (p.get("columns") or {})
    ),
    "cash:opening_balance": lambda p: (
        ((p.get("cash") or {}).get("opening_balance")) == "from_first_row"
    ),
    "transfers:pair_by_amount": lambda p: ((p.get("transfers") or {}).get("pair_by")) == "amount",
    # Checked against the generated expected import (test_expected_imports) as well.
    "transfers:cash_paired": lambda p: (
        p.get("kind") == "cash" and any(r.get("type") == "transfer_out" for r in _rules(p))
    ),
    # Phase 4 additions (SPEC 13, phase 4 criteria 1 and 5): cash statements and opening positions.
    "cash:balance_check": lambda p: (
        p.get("kind") == "cash" and bool((p.get("cash") or {}).get("balance_check"))
    ),
    "cash:ignored_rows": lambda p: (
        p.get("kind") == "cash" and any(r.get("type") == "ignore" for r in _rules(p))
    ),
    "file:csv_comma": lambda p: (
        (p.get("file") or {}).get("type") == "csv" and (p.get("file") or {}).get("delimiter") == ","
    ),
    "positions:cost_column": lambda p: (
        p.get("kind") == "positions" and "cost" in (p.get("columns") or {})
    ),
    # Phase 4b (SPEC 5.10, decision 28): the card's settlement is an incoming transfer in a cash
    # statement of a credit card, paired with the transfer out of the current account.
    "cash:transfer_in": lambda p: (
        p.get("kind") == "cash" and any(r.get("type") == "transfer_in" for r in _rules(p))
    ),
}

# Capability -> (profile, importable file) rows of demo/README.md.
README_ROW = "| `"


COVERAGE_HEADING = "## Cobertura de capacidades"


def _readme_rows() -> dict[str, tuple[str, str]]:
    """Rows of the coverage section only (the files table has rows of its own shape)."""
    rows: dict[str, tuple[str, str]] = {}
    inside = False
    for line in README.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            inside = line.startswith(COVERAGE_HEADING)
            continue
        if not inside or not line.startswith(README_ROW):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        capability = cells[0].strip("`")
        profile, file_name = (c.strip("`") for c in cells[2:4])
        rows[capability] = (profile, file_name)
    return rows


PROFILE_FILES = sorted(PROFILES.glob("*.yaml"))


@pytest.mark.parametrize("path", PROFILE_FILES, ids=lambda p: p.name)
def test_every_demo_profile_validates(path: Path) -> None:
    ImportProfile.from_yaml(path.read_text(encoding="utf-8"))


def test_every_capability_of_criterion_1_has_a_profile() -> None:
    profiles = [_load(p) for p in PROFILE_FILES]
    missing = [cap for cap, test in CAPABILITIES.items() if not any(test(p) for p in profiles)]
    assert missing == []


def test_readme_table_lists_every_capability_once() -> None:
    rows = _readme_rows()
    assert set(rows) == set(CAPABILITIES)


@pytest.mark.parametrize("capability", sorted(CAPABILITIES))
def test_readme_row_names_a_profile_that_uses_the_capability(capability: str) -> None:
    profile_name, file_name = _readme_rows()[capability]
    path = PROFILES / profile_name
    assert path.is_file(), profile_name
    assert CAPABILITIES[capability](_load(path)), (capability, profile_name)
    assert file_name.endswith((".csv", ".xls", ".xlsx")), file_name


def test_every_profile_is_listed_in_the_readme() -> None:
    listed = {profile for profile, _ in _readme_rows().values()}
    assert listed == {p.name for p in PROFILE_FILES}


def test_profiles_carry_no_code_or_external_references() -> None:
    """Declarative data only (IMPORT_PROFILES 0 and 17): no URL, template or pattern keys."""
    forbidden = ("http://", "https://", "{{", "${", "regex", "pattern")
    for path in PROFILE_FILES:
        text = path.read_text(encoding="utf-8").lower()
        for token in forbidden:
            assert token not in text, (path.name, token)
