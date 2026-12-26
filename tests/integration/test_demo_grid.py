"""Criterion 2 of row 8b: without edits, the grid of every demo file gives back the reader's
workbook and the same interpretation."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.imports.extract import file_options, select_profile_sheets
from app.imports.grid import decode_cells, encode_cells, trim
from app.imports.interpret import GridJob, interpret, interpret_job
from app.imports.profile import ImportProfile
from app.imports.readers import read_workbook
from app.imports.readers.sniff import sniff
from app.imports.types import Limits, Workbook
from tests.integration.demo_ledger import generate
from tests.integration.test_demo_imports import FILES, REPO

TODAY = date(2026, 12, 20)
AS_OF = date(2025, 12, 31)


@pytest.fixture(scope="module")
def demo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("demo-grid")
    generate(out, 42)
    return out


@pytest.mark.parametrize(("name", "profile_file"), [(f[0], f[1]) for f in FILES])
def test_grid_reproduces_the_demo_file(demo: Path, name: str, profile_file: str) -> None:
    text = (REPO / "demo" / "profiles" / profile_file).read_text("utf-8")
    profile = ImportProfile.from_yaml(text)
    data = next(demo.rglob(name)).read_bytes()
    file_type = sniff(data[:4096])
    book: Workbook = select_profile_sheets(
        read_workbook(data, file_type, file_options(profile), Limits()), profile
    )
    stored = [[encode_cells(row) for row in sheet.rows] for sheet in book.sheets]
    for sheet, rows in zip(book.sheets, stored, strict=True):
        for row, text_row in zip(sheet.rows, rows, strict=True):
            back, want = decode_cells(text_row), trim(row)
            assert [type(v) for v in back] == [type(v) for v in want]
            assert back == want
            assert [v.as_tuple() for v in back if isinstance(v, Decimal)] == [
                v.as_tuple() for v in want if isinstance(v, Decimal)
            ]
    job = GridJob(
        profile_yaml=profile.to_yaml(),
        kind=profile.kind,
        file_type=file_type.value,
        sheets=tuple(
            (sheet.name, tuple((i, i * 1024, row) for i, row in enumerate(rows, start=1)))
            for sheet, rows in zip(book.sheets, stored, strict=True)
        ),
        today=TODAY.isoformat(),
        as_of=AS_OF.isoformat(),
    )
    first, _records = interpret(book, profile, today=TODAY, as_of=AS_OF)
    again = interpret_job(job)
    assert again.batch_errors == []
    assert [r.model_dump(exclude={"position"}) for r in again.rows] == [
        r.model_dump(exclude={"position"}) for r in first.rows
    ]
    assert again.warnings == first.warnings
    assert again.balances == first.balances
    assert again.type_mapping == first.type_mapping
    assert (again.ignored, again.skipped) == (first.ignored, first.skipped)
