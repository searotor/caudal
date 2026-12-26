"""Reader sandbox: real child processes (SUB-D3, SUP-2, D-12)."""

from __future__ import annotations

import sys
import threading
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.imports.sandbox import ReaderSandbox, decode_workbook, encode_workbook, is_sensitive_env
from app.imports.tmpfiles import TmpFiles
from app.imports.types import (
    FileLimitExceeded,
    FileOptions,
    FileType,
    ImportError_,
    Limits,
    ReaderKilled,
    Sheet,
    SheetSelector,
    TmpFile,
    UnsupportedFile,
    Workbook,
)
from tests.imports import sandbox_hooks
from tests.imports.builders import STYLES_DATE, c, make_xls, make_xlsx, row, sheet_xml

FAST = Limits(wall_clock_seconds=20)


@pytest.fixture
def store(tmp_path: Path) -> TmpFiles:
    return TmpFiles.for_data_root(tmp_path / "data")


def put(store: TmpFiles, data: bytes = b"a,b\n1,2\n") -> TmpFile:
    return store.write(iter([data]), 1 << 20)


def sandbox(store: TmpFiles, hook: str | None = None, **kw: float) -> ReaderSandbox:
    return ReaderSandbox(
        store.tmp_dir, reader_factory=getattr(sandbox_hooks, hook) if hook else None, **kw
    )


def test_real_readers_through_the_sandbox(store: TmpFiles) -> None:
    csv = sandbox(store).run(put(store), FileType.CSV, FileOptions(), FAST)
    assert csv.sheets[0].rows == (("a", "b"), ("1", "2"))

    serial = (date(2024, 3, 15) - date(1899, 12, 30)).days
    xlsx = make_xlsx(
        {"S": sheet_xml(row(1, c("A1", "0.1"), c("B1", str(serial), s=1), c("C1", "1", f="1")))},
        styles=STYLES_DATE,
    )
    book = sandbox(store).run(put(store, xlsx), FileType.XLSX, FileOptions(), FAST)
    assert book.sheets[0].rows[0] == (Decimal("0.1"), date(2024, 3, 15), Decimal(1))
    assert book.warnings == ("W_FORMULA_NOT_EVALUATED",)

    xls = sandbox(store).run(put(store, make_xls([[0.1, "t"]])), FileType.XLS, FileOptions(), FAST)
    assert xls.sheets[0].rows == ((Decimal("0.1"), "t"),)

    sel = FileOptions(sheets=SheetSelector(all=True))
    html = b"<table><tr><td colspan=2>x</td></tr></table>"
    book = sandbox(store).run(put(store, html), FileType.HTML_TABLE, sel, FAST)
    assert book.sheets[0].merged == ((0, 0, 0, 1),)


def test_errors_cross_the_boundary_as_their_own_types(store: TmpFiles) -> None:
    box = sandbox(store)
    with pytest.raises(FileLimitExceeded) as limit:
        box.run(put(store), FileType.CSV, FileOptions(), replace(FAST, max_rows=1))
    assert limit.value.code == "E_FILE_LIMIT"
    with pytest.raises(UnsupportedFile):
        box.run(put(store, b"not a workbook"), FileType.XLSX, FileOptions(), FAST)
    with pytest.raises(ImportError_) as missing:
        box.run(
            put(store, make_xlsx({"S": sheet_xml("")})),
            FileType.XLSX,
            FileOptions(sheets=SheetSelector(index=4)),
            FAST,
        )
    assert missing.value.code == "E_SHEET_NOT_FOUND"
    with pytest.raises(FileLimitExceeded):
        box.run(put(store, b"x" * 100), FileType.CSV, FileOptions(), replace(FAST, max_bytes=50))


def test_hanging_reader_is_killed_by_the_wall_clock(store: TmpFiles) -> None:
    with pytest.raises(ReaderKilled) as exc:
        sandbox(store, "hang").run(
            put(store), FileType.CSV, FileOptions(), replace(FAST, wall_clock_seconds=2)
        )
    assert exc.value.code == "E_FILE_READER_KILLED"


def test_cpu_bound_reader_dies_of_rlimit_cpu(store: TmpFiles) -> None:
    limits = replace(FAST, rlimit_cpu_seconds=1, wall_clock_seconds=30)
    with pytest.raises(ReaderKilled):
        sandbox(store, "spin").run(put(store), FileType.CSV, FileOptions(), limits)


@pytest.mark.skipif(sys.platform == "darwin", reason="macOS does not enforce RLIMIT_AS")
def test_memory_hog_dies_of_rlimit_as(store: TmpFiles) -> None:
    limits = replace(FAST, rlimit_as_bytes=512 * 2**20)
    with pytest.raises(ReaderKilled):
        sandbox(store, "hog").run(put(store), FileType.CSV, FileOptions(), limits)


def test_crashing_and_misbehaving_readers(store: TmpFiles) -> None:
    for hook in ("crash", "raise_secret", "bad_cell"):
        with pytest.raises(ReaderKilled) as exc:
            sandbox(store, hook).run(put(store), FileType.CSV, FileOptions(), FAST)
        assert "1234" not in str(exc.value)


def test_child_environment_has_no_secrets(store: TmpFiles, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "SUPERVISOR_TOKEN",
        "CAUDAL_SECRET_KEY",
        "DB_PASSWORD",
        "SOME_API_KEY",
        "HARMLESS_SETTING",
    ):
        monkeypatch.setenv(name, "sentinel")
    book = sandbox(store, "env_names").run(put(store), FileType.CSV, FileOptions(), FAST)
    names = {r[0] for r in book.sheets[0].rows}
    assert "HARMLESS_SETTING" in names
    assert not {n for n in names if isinstance(n, str) and is_sensitive_env(n)}
    assert "SUPERVISOR_TOKEN" not in names
    # the parent gets everything back
    import os

    assert os.environ["SUPERVISOR_TOKEN"] == "sentinel"


def test_only_one_reader_at_a_time(store: TmpFiles) -> None:
    result: list[Workbook] = []
    first = threading.Thread(
        target=lambda: result.append(
            sandbox(store, "sleep_briefly").run(put(store), FileType.CSV, FileOptions(), FAST)
        )
    )
    first.start()
    try:
        # wait until the first reader is running
        import time

        time.sleep(0.6)
        with pytest.raises(ImportError_) as exc:
            sandbox(store, lock_timeout=0.2).run(put(store), FileType.CSV, FileOptions(), FAST)
        assert exc.value.code == "E_READER_BUSY"
    finally:
        first.join(30)
    assert result and result[0].sheets[0].rows == (("done",),)
    # lock released: the next one runs
    sandbox(store).run(put(store), FileType.CSV, FileOptions(), FAST)


def test_token_must_look_like_a_token(store: TmpFiles) -> None:
    with pytest.raises(UnsupportedFile):
        sandbox(store).run(TmpFile("../../etc/passwd", 0, ""), FileType.CSV, FileOptions(), FAST)


def test_wire_format_roundtrip_and_rejection() -> None:
    from datetime import datetime

    book = Workbook(
        FileType.XLSX,
        (
            Sheet(
                "é",
                (
                    (
                        Decimal("1.50"),
                        date(2024, 1, 2),
                        datetime(2024, 1, 2, 3, 4, 5),
                        True,
                        None,
                        "x\u202e",
                    ),
                ),
                ((0, 0, 1, 1),),
            ),
        ),
        ("W_FORMULA_NOT_EVALUATED",),
    )
    assert decode_workbook(encode_workbook(book), Limits()) == book
    for bad in (
        "not json",
        '{"file_type": "csv", "warnings": [], "sheets": [{"name": "s", "rows": [[["D", "NaN"]]], "merged": []}]}',
        '{"file_type": "csv", "warnings": [], "sheets": [{"name": "s", "rows": [[["X", "1"]]], "merged": []}]}',
        '{"file_type": "csv", "warnings": [], "sheets": [{"name": "s", "rows": [[{"a": 1}]], "merged": []}]}',
        '{"file_type": "csv", "warnings": ["free text"], "sheets": []}',
        '{"file_type": "nope", "warnings": [], "sheets": []}',
    ):
        with pytest.raises(ReaderKilled):
            decode_workbook(bad, Limits())


def test_parent_revalidates_cell_size_and_merged_ranges() -> None:
    limits = Limits(max_cell_chars=10)

    def wire(rows: str, merged: str) -> str:
        return (
            '{"file_type": "csv", "warnings": [], "sheets": '
            f'[{{"name": "s", "rows": {rows}, "merged": {merged}}}]}}'
        )

    ok = decode_workbook(wire('[["0123456789"]]', "[[0,0,0,0]]"), limits)
    assert ok.sheets[0].rows == (("0123456789",),)
    for bad in (
        wire('[["01234567890"]]', "[]"),
        wire('[[["D", "1234567890.5"]]]', "[]"),
        wire('[[["t", "2024-01-01T00:00:00.000000"]]]', "[]"),
        wire('[["a", "b"]]', "[[0,0,0,0],[0,0,0,0],[0,1,0,1]]"),  # more ranges than cells
        wire("[]", "[[0,0,0,0]]"),
    ):
        with pytest.raises(ReaderKilled):
            decode_workbook(bad, limits)
    many = ",".join(["[0,0,0,0]"] * 100_001)
    rows = "[" + ",".join(['["a"]'] * 200) + "]"
    big = Limits(max_rows=1_000, max_columns=1_000)
    assert decode_workbook(wire(rows, "[[0,0,0,0]]"), big)
    with pytest.raises(ReaderKilled):
        decode_workbook(wire(rows, f"[{many}]"), big)


def test_garbage_from_the_child_is_reader_killed(
    store: TmpFiles, monkeypatch: pytest.MonkeyPatch
) -> None:
    tmp = put(store)
    for raw in (b"\xff\xfe", b"{", b"[" * 100_000, b"NaN", b'{"ok": 3}', b"[]"):
        monkeypatch.setattr(ReaderSandbox, "_run_child", lambda self, t, p, h, lim, raw=raw: raw)
        with pytest.raises(ReaderKilled):
            sandbox(store).run(tmp, FileType.CSV, FileOptions(), FAST)
