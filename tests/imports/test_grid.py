"""The pure core of the editable grid (SPEC 6.7, 13 row 8b criteria 2, 4, 5, 6, 10)."""

from __future__ import annotations

import time
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from app.imports.cells import cell_text
from app.imports.grid import (
    GridEditRequest,
    GridLimits,
    GridOpError,
    GridRowState,
    apply_ops,
    copy_guard,
    decode_cells,
    encode_cells,
    parse_tsv,
    request_error,
    retype,
    to_workbook,
    trim,
)
from app.imports.types import FileType
from tests.fixtures import grid_data

LIMITS = GridLimits()


def request(ops: list[dict[str, Any]], version: int = 0) -> GridEditRequest:
    try:
        return GridEditRequest.model_validate({"version": version, "ops": ops})
    except ValidationError as exc:
        raise request_error(exc) from None


def grid(*rows: tuple[Any, ...]) -> list[GridRowState]:
    return [
        GridRowState(1, i, i * 1024, "file", False, trim(row), None)
        for i, row in enumerate(rows, start=1)
    ]


def merge(state: list[GridRowState], changed: Any) -> list[GridRowState]:
    out = {(r.sheet, r.row_key): r for r in state}
    out.update({(r.sheet, r.row_key): r for r in changed})
    return sorted(out.values(), key=lambda r: (r.sheet, r.position))


def run(state: list[GridRowState], ops: list[dict[str, Any]]) -> Any:
    result = apply_ops(state, request(ops).ops, LIMITS, sheets=[1])
    return merge(state, result.rows), result


def visible(state: list[GridRowState]) -> list[tuple[int, list[str]]]:
    out = []
    for row in sorted(state, key=lambda r: r.position):
        if not row.deleted:
            texts = [cell_text(v) for v in row.current]
            while texts and texts[-1] == "":
                texts.pop()
            out.append((row.row_key, texts))
    return out


# --------------------------------------------------------------------------- cells

_dates = st.dates(min_value=date(1900, 1, 1), max_value=date(2200, 1, 1))
_values: st.SearchStrategy[Any] = st.one_of(
    st.none(),
    st.booleans(),
    st.text(max_size=20),
    st.decimals(
        allow_nan=False, allow_infinity=False, places=4, min_value=-(10**9), max_value=10**9
    ),
    _dates,
    st.datetimes(min_value=datetime(1900, 1, 1), max_value=datetime(2200, 1, 1)),
)


@given(st.lists(_values, max_size=12))
def test_stored_cells_are_rebuilt_exactly(row: list[Any]) -> None:
    text = encode_cells(row)
    back = decode_cells(text)
    want = trim(row)
    assert len(back) == len(want)
    for a, b in zip(back, want, strict=True):
        assert type(a) is type(b) and (a == b or (a is None and b is None))
        if isinstance(a, Decimal):
            assert a.as_tuple() == b.as_tuple()  # same digits, never through float
    stored = GridRowState(1, 1, 1024, "file", False, back, None)
    book = to_workbook(FileType.XLSX, [("s", [stored])])
    assert tuple(book.sheets[0].rows[0]) == back


def test_retype_keeps_the_native_type_of_the_reference() -> None:
    number, day = Decimal("-61.2"), date(2025, 1, 7)
    assert retype("-61.20", number).as_tuple() == Decimal("-61.20").as_tuple()  # type: ignore[union-attr]
    assert retype("-61,20", number) == "-61,20"
    assert retype("2025-01-08", day) == date(2025, 1, 8)
    assert retype("08/01/2025", day) == "08/01/2025"
    assert retype("2025-02-30", day) == "2025-02-30"
    assert retype("true", False) is True
    assert retype("si", False) == "si"


@pytest.mark.parametrize("case", grid_data.COPY_GUARD_CASES)
def test_copy_guard(case: dict[str, str]) -> None:
    assert copy_guard(case["input"]) == case["output"]


# --------------------------------------------------------------------------- operations

_text = st.one_of(
    st.none(),
    st.sampled_from(["", "a", "12", "-4.50", "2025-01-03", "true", "x\ty\nz", "=1+1"]),
    st.text(
        st.characters(min_codepoint=32, max_codepoint=0x17F, exclude_categories=("Cc",)), max_size=8
    ),
)
_ref = st.one_of(st.integers(min_value=1, max_value=9), st.sampled_from(["+1", "+2", "+3"]))
_col = st.integers(min_value=1, max_value=5)


@st.composite
def _op(draw: st.DrawFn) -> dict[str, Any]:
    name = draw(
        st.sampled_from(
            [
                "set_cells",
                "paste",
                "insert_rows",
                "append_rows",
                "delete_rows",
                "restore_rows",
                "replace",
            ]
        )
    )
    op: dict[str, Any] = {"op": name, "sheet": 1}
    if name == "set_cells":
        op["cells"] = draw(st.lists(st.tuples(_ref, _col, _text).map(list), min_size=1, max_size=4))
    elif name == "paste":
        op |= {
            "row": draw(_ref),
            "col": draw(_col),
            "text": draw(st.text(st.sampled_from('ab1\t\n\r"- '), max_size=30)),
        }
    elif name == "insert_rows":
        op[draw(st.sampled_from(["before", "after"]))] = draw(_ref)
        op["count"] = draw(st.integers(1, 3))
    elif name == "append_rows":
        op["count"] = draw(st.integers(1, 3))
    elif name == "delete_rows":
        op["rows"] = draw(st.lists(_ref, min_size=1, max_size=3))
    elif name == "restore_rows":
        op["rows"] = draw(st.lists(st.integers(1, 9), min_size=1, max_size=3))
    else:
        op |= {
            "col": draw(st.one_of(st.none(), _col)),
            "find": draw(st.sampled_from(["a", "1", "-", "2025"])),
            "replace": draw(st.sampled_from(["", "b", "22"])),
        }
    return op


_cells = st.lists(
    st.one_of(
        st.none(),
        st.sampled_from(["a", "b 1", "-4,50", ""]),
        st.sampled_from([Decimal("-61.2"), Decimal("10"), date(2025, 1, 7), True]),
    ),
    max_size=4,
).map(tuple)


@settings(max_examples=1500, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(st.lists(_cells, min_size=1, max_size=6), st.lists(_op(), min_size=1, max_size=6))
def test_apply_undo_redo(rows: list[tuple[Any, ...]], ops: list[dict[str, Any]]) -> None:
    state = grid(*rows)
    frozen = list(state)
    try:
        after, first = run(state, ops)
    except GridOpError:
        assert state == frozen  # all or nothing: nothing was touched
        return
    again, _ = run(state, ops)
    assert again == after  # deterministic
    assert len({r.position for r in after}) == len(after)
    keys = [r.row_key for r in after]
    assert len(set(keys)) == len(keys)
    assert [k for _s, k in first.created] == sorted({k for _s, k in first.created})
    assert all(k > len(rows) for _s, k in first.created)  # never reused
    if not first.changed:
        assert visible(after) == visible(state)
        return
    if not first.undo:
        return
    undone, _ = run(after, [op.model_dump(mode="json", exclude_none=False) for op in first.undo])
    assert visible(undone) == visible(state)
    if first.redo:
        redone, _ = run(
            undone, [op.model_dump(mode="json", exclude_none=False) for op in first.redo]
        )
        assert visible(redone) == visible(after)


@settings(max_examples=10_000, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(st.text(st.one_of(st.sampled_from('\t\r\n" ab'), st.characters()), max_size=60))
def test_fuzz_parse_tsv(text: str) -> None:
    try:
        lines = parse_tsv(text, LIMITS)
    except GridOpError as exc:
        refused = exc.code
        lines = []
    else:
        refused = "E_"
    assert refused.startswith("E_")
    assert len(lines) <= LIMITS.max_paste_lines
    assert all(len(line) <= LIMITS.max_columns for line in lines)


_junk = st.recursive(
    st.one_of(st.none(), st.booleans(), st.integers(-5, 10**6), st.text(max_size=8)),
    lambda inner: st.one_of(
        st.lists(inner, max_size=3),
        st.dictionaries(
            st.sampled_from(["op", "sheet", "cells", "row", "col", "text", "rows", "count", "x"]),
            inner,
            max_size=4,
        ),
    ),
    max_leaves=10,
)


@settings(max_examples=10_000, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(st.lists(st.one_of(_op(), _junk), max_size=4))
def test_fuzz_apply_ops(ops: list[Any]) -> None:
    closed = ("E_BODY_INVALID", "E_GRID_LIMIT", "E_GRID_ROW_INVALID", "E_GRID_CELL_CHARS")
    code = closed[0]
    try:
        run(grid(("a", "1"), ("b", Decimal(2))), ops)
    except GridOpError as exc:
        code = exc.code
    assert code in closed


def test_paste_of_a_thousand_rows_with_quoted_fields() -> None:
    cells = [[f"r{i}c{j}" for j in range(8)] for i in range(1000)]
    cells[0][1] = 'with\ttab and "quotes"'
    cells[1][2] = "two\nlines"

    def field(text: str) -> str:
        return '"' + text.replace('"', '""') + '"' if set('\t\n"') & set(text) else text

    tsv = "".join("\t".join(field(c) for c in row) + "\r\n" for row in cells)
    after, result = run(
        grid(("h",)),
        [
            {"op": "append_rows", "sheet": 1, "count": 1000},
            {"op": "paste", "sheet": 1, "row": "+1", "col": 1, "text": tsv},
        ],
    )
    got = [texts for _key, texts in visible(after)][1:]
    want = [[c.replace("\t", " ").replace("\n", " ") for c in row] for row in cells]
    assert got == want and len(result.created) == 1000
    with pytest.raises(GridOpError) as exc:
        run(grid(("h",)), [{"op": "paste", "sheet": 1, "row": 1, "col": 1, "text": "a\n" * 2001}])
    assert (exc.value.code, exc.value.reason) == ("E_GRID_LIMIT", "paste")


def _set(n: int, value: str = "x", col: int = 1) -> dict[str, Any]:
    return {"op": "set_cells", "sheet": 1, "cells": [[1, col, value]] * n}


def _refused(ops: list[dict[str, Any]]) -> tuple[str, str | None]:
    with pytest.raises(GridOpError) as exc:
        run(grid(("a",)), ops)
    return exc.value.code, exc.value.reason


def test_limits_at_the_exact_value_and_one_more() -> None:
    run(grid(("a",)), [_set(1, "x" * 500)])
    assert _refused([_set(1, "x" * 501)]) == ("E_GRID_LIMIT", "cell")
    run(grid(("a",)), [_set(1, col=200)])
    assert _refused([_set(1, col=201)]) == ("E_GRID_LIMIT", "columns")
    delete_restore = [{"op": "delete_rows", "sheet": 1, "rows": [1]}]
    run(grid(("a",)), [_set(1)] * 5000)
    assert _refused([*delete_restore, *([_set(1)] * 5000)]) == ("E_GRID_LIMIT", "ops")
    run(grid(("a",)), [_set(50_000)])
    assert _refused([_set(50_000), _set(1, "y")])[0] == "E_GRID_LIMIT"
    append = {"op": "append_rows", "sheet": 1, "count": 1000}
    run(grid(("a",)), [append, append])
    assert _refused([append, append, {**append, "count": 1}]) == ("E_GRID_LIMIT", "rows")


@pytest.mark.parametrize("bad", ["\x00", "\x01", "\x1f", "\x7f", "\x85", "\ud800", "\u2028"])
def test_control_characters_are_refused(bad: str) -> None:
    assert _refused([_set(1, f"a{bad}b")])[0] == "E_GRID_CELL_CHARS"


def test_tabs_and_newlines_become_spaces_and_bad_references_are_refused() -> None:
    after, _ = run(grid(("a",)), [_set(1, "a\tb\nc")])
    assert visible(after) == [(1, ["a b c"])]
    assert (
        _refused([{"op": "set_cells", "sheet": 1, "cells": [["+1", 1, "x"]]}])[0]
        == "E_GRID_ROW_INVALID"
    )
    assert (
        _refused([{"op": "delete_rows", "sheet": 1, "rows": [1]}, _set(1)])[0]
        == "E_GRID_ROW_INVALID"
    )
    assert _refused([{**_set(1), "sheet": 2}])[0] == "E_GRID_ROW_INVALID"


# --------------------------------------------------------------------------- review F10


def test_find_and_replace_is_charged_by_characters() -> None:
    row = tuple("x" * 4000 for _ in range(200))
    state = grid(*[row] * 40)
    none = {"op": "replace", "sheet": 1, "col": None, "find": "zz", "replace": ""}
    for ops in ([none] * 700, [none] * 20):
        started = time.perf_counter()
        with pytest.raises(GridOpError) as exc:
            run(state, ops)
        assert (exc.value.code, exc.value.reason) == ("E_GRID_LIMIT", "cells")
        assert time.perf_counter() - started < 2
    one_column = {**none, "col": 1}
    run(grid(("a",)), [one_column] * 20)
    with pytest.raises(GridOpError) as exc:
        run(grid(("a",)), [one_column] * 21)
    assert exc.value.reason == "ops"


def test_undo_and_redo_must_fit_in_a_request() -> None:
    state = grid(*[("a",) * 200] * 250)
    op = {"op": "replace", "sheet": 1, "col": None, "find": "a", "replace": "b" * 500}
    with pytest.raises(GridOpError) as exc:
        run(state, [op])
    assert (exc.value.code, exc.value.reason) == ("E_GRID_LIMIT", "body")
