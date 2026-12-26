"""A profile made from one file type adapted to another of the same statement (invented data)."""

from __future__ import annotations

from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import select

from app.db import models as m
from app.imports.adapt import adapt_profile, can_adapt
from app.imports.profile import ImportProfile
from app.imports.readers import read_workbook
from app.imports.types import (
    FileOptions,
    FileType,
    ImportError_,
    ImportTarget,
    Limits,
    Sheet,
    SheetSelector,
    Workbook,
)
from tests.imports.service_support import ADMIN, Env, add_profile, seed
from tests.imports.test_service import OPS_PROFILE

XLSX_PROFILE = OPS_PROFILE.replace(
    'file: {type: csv, encoding: utf-8, delimiter: ";"}', "file: {type: xlsx}"
).replace('formats: {date: ["%Y-%m-%d"]}', "formats: {excel_serial_dates: true}")

ROWS = [
    ("10/01/2024", "BUY", "QZ0000000009", "Qz Alpha Fund", "10", "5,00", "1.050,00"),
    ("20/01/2024", "BUY", "QZ0000000009", "Qz Alpha Fund", "10", "5,00", "50,00"),
    ("01/02/2024", "OUT", "QZ0000000009", "Qz Alpha Fund", "10", "6,00", "60,00"),
    ("02/02/2024", "IN", "QZ0000000017", "Qz Beta Fund", "10", "6,00", "60,00"),
    ("01/03/2024", "SELL", "QZ0000000009", "Qz Alpha Fund", "5", "7,00", "35,00"),
]
HEAD = ("Trade date", "Operation", "ISIN", "Fund", "Units", "NAV", "Net amount")


def page(head: tuple[str, ...] = HEAD) -> bytes:
    def tr(cells: tuple[str, ...], tag: str = "td") -> str:
        return "<tr>" + "".join(f"<{tag}>{c}</{tag}>" for c in cells) + "</tr>"

    body = (
        '<html><head><meta http-equiv="Content-Type" content="text/html; charset=iso-8859-1">'
        "</head><body><table><tr><td>Invented statement - account Q</td></tr></table>"
        "<table>" + tr(head, "th") + "".join(tr(r) for r in ROWS) + "</table></body></html>"
    )
    return body.encode("cp1252")


def book(data: bytes):  # type: ignore[no-untyped-def]
    return read_workbook(
        data, FileType.HTML_TABLE, FileOptions(sheets=SheetSelector(all=True)), Limits()
    )


def test_a_workbook_profile_becomes_one_for_the_web_page() -> None:
    profile = ImportProfile.from_yaml(XLSX_PROFILE)
    adapted = adapt_profile(profile, book(page()))
    assert adapted.file.type == "html_table" and adapted.file.sheets.index == 2
    assert adapted.formats.date[0] == "%d/%m/%Y"
    assert (adapted.formats.decimal, adapted.formats.thousands) == (",", ".")
    assert not adapted.formats.excel_serial_dates
    assert adapted.name == "Invented fund operations (web)"
    # what it reads does not change: columns, rules, types
    assert adapted.columns == profile.columns and adapted.types == profile.types
    assert adapted.match == profile.match


def test_without_the_headers_of_the_profile_it_is_not_adapted() -> None:
    profile = ImportProfile.from_yaml(XLSX_PROFILE)
    with pytest.raises(ImportError_) as exc:
        adapt_profile(profile, book(page(("Date", *HEAD[1:]))))
    assert exc.value.code == "E_PROFILE_ADAPT"
    assert not can_adapt(ImportProfile.from_yaml(XLSX_PROFILE), FileType.XLSX)
    assert not can_adapt(profile, FileType.PP_XML)


def test_the_upload_proposes_to_adapt_and_the_copy_needs_a_trial(env: Env) -> None:
    ids = seed(env)
    pid = add_profile(env, XLSX_PROFILE)
    proposals = env.importer.propose_profiles(page(), ADMIN)
    assert [(p.profile_id, p.adapt) for p in proposals] == [(pid, True)]
    with pytest.raises(ImportError_) as exc:  # the original profile does not read the page
        env.importer.preview(page(), pid, ImportTarget(account_id=ids["funds"]), ADMIN)
    assert exc.value.code == "E_FILE_PROFILE_TYPE"

    new_id = env.importer.adapt_profile(page(), pid, ADMIN)
    with env.factory() as s:
        row = s.get(m.ImportProfile, new_id)
        assert row is not None and row.status is m.ProfileStatus.UNVERIFIED
        assert row.origin is m.ProfileOrigin.USER
        original = s.get(m.ImportProfile, pid)
        assert (
            original is not None
            and original.yaml == ImportProfile.from_yaml(XLSX_PROFILE).to_yaml()
        )
    target = ImportTarget(account_id=ids["funds"])
    with pytest.raises(ImportError_) as exc:  # unverified: only the trial preview reads it
        env.importer.preview(page(), new_id, target, ADMIN)
    assert exc.value.code == "E_PROFILE_UNVERIFIED"
    pv = env.importer.preview(page(), new_id, target, ADMIN, trial=True)
    assert pv.counts["ok"] == 5 and pv.counts["error"] == 0
    amounts = [abs(v) for k, v in pv.totals.items() if k.startswith("amount:")]
    assert Decimal("1100.00") in amounts  # two buys: 1.050,00 + 50,00 read with the new formats
    with env.factory() as s:
        assert len(list(s.scalars(select(m.Movement)))) == 0  # nothing was imported


def test_a_profile_that_does_not_fit_is_not_proposed(env: Env) -> None:
    seed(env)
    add_profile(env, XLSX_PROFILE)
    assert env.importer.propose_profiles(page(("Date", *HEAD[1:])), ADMIN) == []


@settings(max_examples=60, deadline=None)
@given(
    st.lists(
        st.lists(st.lists(st.text(max_size=12), min_size=1, max_size=8), max_size=12),
        min_size=1,
        max_size=4,
    )
)
def test_any_workbook_gives_a_valid_copy_or_the_adapt_error(sheets: list[list[list[str]]]) -> None:
    profile = ImportProfile.from_yaml(XLSX_PROFILE)
    wb = Workbook(
        FileType.HTML_TABLE,
        tuple(
            Sheet(f"table_{i + 1}", tuple(tuple(r) for r in rows), ())
            for i, rows in enumerate(sheets)
        ),
        (),
    )
    outcome: object
    try:
        outcome = adapt_profile(profile, wb)
    except ImportError_ as exc:
        outcome = exc.code
    if isinstance(outcome, ImportProfile):
        assert ImportProfile.from_yaml(outcome.to_yaml()) == outcome
    else:
        assert outcome == "E_PROFILE_ADAPT"
