"""Fuzzing of the parsers added with the catalog and the assistant (hypothesis)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.imports.assistant import ProfileAssistant
from app.imports.catalog import CatalogNotFound, ProfileCatalog, parse_meta
from app.imports.catalog_ci import ImportSummary, check_folder, compare_expected, has_yaml_comment
from app.imports.sample_spec import SampleSpecError, parse_sample_spec
from app.imports.types import CellValue, FileType, ImportError_, ProfileError, Sheet, Workbook
from scripts.check_community_profiles import build_binary
from tests.imports import catalog_fixtures as fx

NO_DEADLINE = {"deadline": None, "suppress_health_check": list(HealthCheck)}
TEXT = st.text(alphabet=st.characters(blacklist_categories=("Cs",)), max_size=200)
EMPTY_SUMMARY = ImportSummary(
    {
        "rows": 0, "ignored": 0, "skipped": 0, "ignored_by_type": 0,
        "duplicates": 0, "warnings": 0, "opening": 0,
    },
    {},
)  # fmt: skip


@settings(max_examples=300, **NO_DEADLINE)
@given(TEXT)
def test_has_yaml_comment_never_raises(text: str) -> None:
    assert isinstance(has_yaml_comment(text), bool)


@settings(max_examples=300, **NO_DEADLINE)
@given(TEXT)
def test_sample_spec_only_raises_its_own_error(text: str) -> None:
    try:
        parse_sample_spec(text)
    except SampleSpecError:
        pass


SPEC_LINES = st.lists(
    st.one_of(
        st.sampled_from(
            ["@sheet A", "@sheet B", "@merge A1:C2", "@empty", "x | y", "n:1.5|d:2025-01-02", "|"]
        ),
        TEXT,
    ),
    max_size=12,
)


@settings(max_examples=300, **NO_DEADLINE)
@given(SPEC_LINES)
def test_structured_sample_spec_only_raises_its_own_error(lines: list[str]) -> None:
    text = "@caudal-sample 1\n@type xlsx\n" + "\n".join(lines) + "\n"
    try:
        spec = parse_sample_spec(text)
    except SampleSpecError:
        return
    assert spec.row_count >= 0


@settings(max_examples=200, **NO_DEADLINE)
@given(TEXT)
def test_meta_and_expected_parsers_only_raise_controlled_errors(text: str) -> None:
    try:
        parse_meta(text)
    except ProfileError:
        pass
    assert isinstance(compare_expected(text.encode("utf-8"), EMPTY_SUMMARY), list)


@pytest.fixture(scope="module")
def catalog(tmp_path_factory: pytest.TempPathFactory) -> ProfileCatalog:
    root = tmp_path_factory.mktemp("catalog")
    fx.write_a(root)
    return ProfileCatalog(root)


@settings(max_examples=400, **NO_DEADLINE)
@given(st.one_of(TEXT, st.from_regex(r"[a-z.%/_-]{0,50}", fullmatch=True)))
def test_get_only_raises_not_found(catalog: ProfileCatalog, ref: str) -> None:
    try:
        catalog.get(ref)
    except CatalogNotFound:
        pass


@pytest.fixture(scope="module")
def folder(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return fx.write_a(tmp_path_factory.mktemp("fuzzfolder"))


@settings(max_examples=150, **NO_DEADLINE)
@given(st.binary(max_size=300))
def test_hostile_sample_bytes_never_crash_the_ci(folder: Path, data: bytes) -> None:
    (folder / "sample.csv").write_bytes(data)
    result = check_folder(folder, "es/bank-a/ledger", build_binary)
    assert isinstance(result.findings, list)


CELL = st.one_of(
    st.none(),
    st.text(max_size=12),
    st.decimals(allow_nan=False, allow_infinity=False, places=2),
    st.dates(min_value=date(1900, 1, 1), max_value=date(2100, 1, 1)),
)


@settings(max_examples=200, **NO_DEADLINE)
@given(st.lists(st.lists(CELL, max_size=8), max_size=30))
def test_assistant_proposal_never_crashes(rows: list[list[CellValue]]) -> None:
    wb = Workbook(FileType.CSV, (Sheet("s", tuple(tuple(r) for r in rows)),))
    try:
        assistant = ProfileAssistant(wb)
    except ImportError_:
        return
    proposal = assistant.propose()
    assert len(proposal.columns) == max((len(r) for r in rows), default=0)
