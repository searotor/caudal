"""The editable grid of a preview against the database (SPEC 6.7, 8.2). Only an ``admin``.

The draft keeps the net state of every row read from the file (``import_grid_row``); the original
file is never stored or opened again. An edit request is applied in memory
(:func:`app.imports.grid.apply_ops`), the edited grid is interpreted again in the sandboxed child
and everything is written in one transaction with optimistic concurrency (``grid_version``). No
write transaction is open while the child works.

Nothing here logs or audits a value: ids, versions, counts and closed codes only.
"""

from __future__ import annotations

import json
import logging
import threading
from bisect import bisect_left
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, fields, replace
from datetime import date
from typing import TYPE_CHECKING, Any, Final, Literal

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.core.types import Actor
from app.db import models as m
from app.db.audit import AuditAction, acting_as, write_audit
from app.db.models import AuditOutcome, BatchSource, BatchStatus, ProfileStatus, RowStatus
from app.imports.assemble import Assembly, BatchState, Item, chunks
from app.imports.cells import cell_text
from app.imports.grid import (
    EditCounts,
    GridDiff,
    GridDiffItem,
    GridEditRequest,
    GridLimits,
    GridOp,
    GridOpError,
    GridRowState,
    apply_ops,
    count_key,
    decode_cells,
    diff_errors,
    encode_cell,
    encode_cells,
    record_ordinals,
    tombstone_fp,
)
from app.imports.interpret import GridJob, Interpretation, columns_of
from app.imports.transfer_groups import parse_group_key
from app.imports.types import CellValue, ImportError_, Limits, RawRecord, Workbook
from app.imports.values import clean_text
from app.logging import log_event
from app.prices.settings import local_today_factory, require_admin

if TYPE_CHECKING:  # app.imports.service imports this module
    from app.imports.service import Importer, Sandbox

_log = logging.getLogger("caudal.imports")

_INSERT_CHUNK: Final = 1000
_MARKED_MAX: Final = 5000  # rows per group that keep the mark of the last request
_DENIED: Final = frozenset(
    {"E_GRID_STALE", "E_GRID_BUSY", "E_GRID_NOT_EDITABLE", "E_PREVIEW_STALE", "E_GRID_LIMIT"}
)
_HINT_BATCHES: Final = 3
_HINT_NEEDED: Final = 2
_BIDI: Final = frozenset("\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")

CellKind = Literal["s", "n", "d", "t", "b"]
RowState = Literal["ok", "duplicate", "skipped", "ignored", "error", "outside"]
IssueView = tuple[str, str | None, Literal["error", "warning"], tuple[int, ...]]


@dataclass(frozen=True)
class GridCellView:
    text: str
    kind: CellKind | None
    edited: bool
    bidi: bool


@dataclass(frozen=True)
class GridRowView:
    row_key: int
    label: str  # the row number of the file; for an inserted row, "+k" (k-th of its sheet)
    ordinal: int  # visible position (1…) in the sheet
    origin: Literal["file", "inserted"]
    edited: bool
    status: RowState
    cells: Sequence[GridCellView]
    issues: Sequence[IssueView]
    last_diff: Literal["fixed", "persisting", "new"] | None


@dataclass(frozen=True)
class GridPage:
    batch_id: int
    version: int
    sheet: int
    sheets: Sequence[tuple[int, str, int, int]]  # (index, name, visible rows, columns)
    offset: int
    total: int
    rows: Sequence[GridRowView]
    counts: Mapping[str, int]  # errors, warnings, edited, inserted, deleted
    profile_hint: tuple[str, str] | None
    field_columns: Mapping[str, Mapping[str, Sequence[int]]]  # sheet -> field -> columns


@dataclass(frozen=True)
class GridEditResult:
    version: int
    changed: bool
    created: Sequence[tuple[int, int]]
    diff: GridDiff
    counts: Mapping[str, int]
    can_commit: bool
    undo: Sequence[GridOp]
    redo: Sequence[GridOp]
    decisions_dropped: int


@dataclass(frozen=True)
class GridInfo:
    """What the «Fichero» tab needs before asking for rows."""

    batch_id: int
    editable: bool
    reason: str | None  # unavailable, trial, source, status, legacy
    version: int
    sheets: Sequence[tuple[int, str, int, int]]
    field_columns: Mapping[str, Mapping[str, Sequence[int]]]
    counts: Mapping[str, int]
    profile_id: int | None
    profile_hint: tuple[str, str] | None


# --------------------------------------------------------------------------- storing and reading


def store_grid(
    session: Session,
    batch_id: int,
    workbook: Workbook,
    records: Sequence[RawRecord],
    limits: GridLimits,
) -> tuple[Literal["available", "unavailable"], list[list[Any]]]:
    """Keep every row read from the file (SPEC 6.7.1) if it fits; returns the status and the
    ``[index, name, columns]`` of each sheet."""
    ordinals = record_ordinals(records)
    shas = {(ref.sheet, ref.row): value for ref, value in ordinals.items()}
    sheets: list[list[Any]] = []
    total_rows = sum(len(s.rows) for s in workbook.sheets)
    if total_rows > limits.max_rows:
        return "unavailable", sheets
    values: list[dict[str, Any]] = []
    size = 0
    for number, sheet in enumerate(workbook.sheets, start=1):
        width = 0
        for index, row in enumerate(sheet.rows):
            key = index + 1
            text = encode_cells(row)
            size += len(text)
            if len(row) > limits.max_columns or size > limits.max_bytes:
                return "unavailable", []
            width = max(width, len(row))
            sha, ordinal = shas.get((number, key), (None, None))
            values.append(
                {
                    "batch_id": batch_id,
                    "sheet_index": number,
                    "row_key": key,
                    "position": key * 1024,
                    "origin": "file",
                    "deleted": False,
                    "orig_cells": text,
                    "cells": None,
                    "record_sha": sha,
                    "record_ord": ordinal,
                }
            )
        sheets.append([number, sheet.name, width])
    for start in range(0, len(values), _INSERT_CHUNK):
        session.execute(insert(m.ImportGridRow), values[start : start + _INSERT_CHUNK])
    return "available", sheets


def _load_states(session: Session, batch_id: int) -> list[GridRowState]:
    g = m.ImportGridRow
    query = select(
        g.sheet_index, g.row_key, g.position, g.origin, g.deleted, g.orig_cells, g.cells
    ).where(g.batch_id == batch_id)
    return [
        GridRowState(
            sheet,
            key,
            position,
            "file" if origin == "file" else "inserted",
            bool(deleted),
            None if orig is None else decode_cells(orig),
            None if cells is None else decode_cells(cells),
            size=len(orig or "") + len(cells or ""),
        )
        for sheet, key, position, origin, deleted, orig, cells in session.execute(query)
    ]


def _errors(session: Session, batch_id: int) -> dict[tuple[int, int], tuple[str, str | None]]:
    r = m.ImportRow
    query = select(r.sheet_index, r.row_number, r.error_code, r.error_field).where(
        r.batch_id == batch_id, r.status == RowStatus.ERROR, r.sheet_index > 0
    )
    return {
        (s, n): (code or "E_UNKNOWN", field) for s, n, code, field in session.execute(query).all()
    }


def _error_counts(
    errors: Iterable[tuple[str, str | None]], batch_errors: Iterable[Sequence[Any]]
) -> Counter[str]:
    out: Counter[str] = Counter(count_key(code, field) for code, field in errors)
    out.update(count_key(str(e[0]), e[1]) for e in batch_errors)
    return out


def live_counts(session: Session, batch_id: int, version: int) -> EditCounts:
    g = m.ImportGridRow
    query = (
        select(g.origin, g.deleted, func.count(), func.count(g.cells))
        .where(g.batch_id == batch_id)
        .group_by(g.origin, g.deleted)
    )
    edited = inserted = deleted = 0
    for origin, gone, rows, with_cells in session.execute(query):
        if origin == "file":
            if gone:
                deleted += rows
            else:
                edited += with_cells
        elif not gone:
            inserted += rows
    return EditCounts(edited=edited, inserted=inserted, deleted=deleted, requests=version)


def drop_grid(session: Session, batch_id: int) -> None:
    session.execute(delete(m.ImportGridRow).where(m.ImportGridRow.batch_id == batch_id))


def profile_hint(
    session: Session, profile_id: int | None, current: Iterable[str]
) -> tuple[str, str] | None:
    """SPEC 6.7.6: a ``code:field`` of this preview that was corrected by hand in at least 2 of
    the last 3 committed imports of the profile."""
    wanted = set(current)
    if profile_id is None or not wanted:
        return None
    b = m.ImportBatch
    query = (
        select(b.edit_counts)
        .where(b.profile_id == profile_id, b.status == BatchStatus.COMMITTED)
        .order_by(b.committed_at.desc(), b.id.desc())
        .limit(_HINT_BATCHES)
    )
    seen: Counter[str] = Counter()
    for text in session.scalars(query):
        if text:
            counts = EditCounts.model_validate_json(text)
            seen.update(k for k, n in counts.fixed.items() if n > 0)
    hits = sorted((k for k in wanted if seen[k] >= _HINT_NEEDED), key=lambda k: (-seen[k], k))
    if not hits:
        return None
    code, _, field = hits[0].partition(":")
    return code, field


# --------------------------------------------------------------------------- commit


@dataclass(frozen=True)
class CommitEdits:
    edited_rows: frozenset[tuple[int, int]]  # rows whose movements get ``edited_row``
    counts: EditCounts | None


def commit_edits(
    session: Session, batch: m.ImportBatch, state: BatchState, items: Sequence[Item]
) -> CommitEdits:
    """Inside the commit transaction: which rows were changed, the tombstones and the counts."""
    if batch.grid_version == 0:
        return CommitEdits(frozenset(), None)
    g = m.ImportGridRow
    original: dict[tuple[int, int], tuple[str, int, bool]] = {
        (sheet, key): (sha, ordinal, bool(gone))
        for sheet, key, sha, ordinal, gone in session.execute(
            select(g.sheet_index, g.row_key, g.record_sha, g.record_ord, g.deleted).where(
                g.batch_id == batch.id, g.record_sha.is_not(None)
            )
        )
        if sha is not None and ordinal is not None
    }
    current = {it.key: it.record_sha for it in items if it.record_sha is not None}
    changed = {k for k, sha in current.items() if k not in original or original[k][0] != sha}
    edited: set[tuple[int, int]] = set(changed)
    for it in items:  # a synthetic opening inherits the mark of the row it comes from
        if it.synthetic and it.parsed is not None:
            source = (it.parsed.ref.sheet, it.parsed.ref.row)
            if source in changed:
                edited.add(it.key)
    tombstones = 0
    kind = batch.kind.value
    if kind in ("transactions", "cash"):
        values = [
            {
                "batch_id": batch.id,
                "kind": kind,
                "fp": tombstone_fp(kind, batch.account_id, sha, ordinal),
                "reason": "deleted" if gone else "edited",
            }
            for key, (sha, ordinal, gone) in sorted(original.items())
            if current.get(key) != sha
        ]
        for start in range(0, len(values), _INSERT_CHUNK):
            session.execute(insert(m.ImportEditTombstone), values[start : start + _INSERT_CHUNK])
        tombstones = len(values)
    final = _error_counts((it.error for it in items if it.status == "error" and it.error), [])
    before: Mapping[str, int] = state.grid.get("original", {})
    fixed = {k: n - final.get(k, 0) for k, n in before.items() if n > final.get(k, 0)}
    base = live_counts(session, batch.id, batch.grid_version)
    counts = EditCounts(
        edited=base.edited,
        inserted=base.inserted,
        deleted=base.deleted,
        requests=base.requests,
        tombstones=tombstones,
        fixed=fixed,
    )
    return CommitEdits(frozenset(edited), EditCounts.model_validate_json(counts.dump()))


# --------------------------------------------------------------------------- decisions


def _decisions(state: BatchState) -> int:
    return (
        len(state.categories)
        + len(state.pairs)
        + len(state.match_accepted)
        + len(state.match_dismissed)
        + len(state.group_accepted)
        + len(state.group_dismissed)
    )


def _group_sides(entry: list[str]) -> tuple[Any, ...]:
    key = parse_group_key(entry[0])
    return (key.single, *key.many)


def _decided_rows(state: BatchState) -> set[tuple[int, int]]:
    rows = {(int(s), int(r)) for s, r, _c in state.categories}
    for pair in state.pairs:
        rows.update((side.sheet, side.row) for side in pair if not isinstance(side, int))
    for key in (*state.accepted_keys(), *state.dismissed_keys()):
        rows.update(
            (side.sheet, side.row) for side in (key.first, key.second) if not isinstance(side, int)
        )
    for entry in (*state.group_accepted, *state.group_dismissed):
        rows.update(
            (side.sheet, side.row) for side in _group_sides(entry) if not isinstance(side, int)
        )
    return rows


def _drop_decisions(state: BatchState, rows: set[tuple[int, int]]) -> None:
    """Forget the decisions that name one of ``rows`` (aliases, keyed by text, stay)."""
    if not rows:
        return

    def touches(sides: Iterable[Any]) -> bool:
        return any(not isinstance(s, int) and (s.sheet, s.row) in rows for s in sides)

    state.categories = [c for c in state.categories if (int(c[0]), int(c[1])) not in rows]
    state.pairs = [p for p in state.pairs if not touches(p)]
    state.match_accepted = [
        entry
        for entry, key in zip(state.match_accepted, state.accepted_keys(), strict=True)
        if not touches((key.first, key.second))
    ]
    state.match_dismissed = [
        text
        for text, key in zip(state.match_dismissed, state.dismissed_keys(), strict=True)
        if not touches((key.first, key.second))
    ]
    state.group_accepted = [e for e in state.group_accepted if not touches(_group_sides(e))]
    state.group_dismissed = [e for e in state.group_dismissed if not touches(_group_sides(e))]


# --------------------------------------------------------------------------- import_row


@dataclass
class _Row:
    """A row of ``import_row``, as the assembly reads it."""

    sheet_index: int
    row_number: int
    status: RowStatus
    payload: str | None
    error_code: str | None
    error_field: str | None
    position: int | None
    record_sha: str | None
    record_ord: int | None

    def order(self) -> tuple[int, int, int]:
        place = self.row_number if self.position is None else self.position
        return self.sheet_index, place, self.row_number

    def values(self) -> dict[str, Any]:
        return {f.name: getattr(self, f.name) for f in fields(self)}


def _stored_rows(session: Session, batch_id: int) -> dict[tuple[int, int], _Row]:
    r = m.ImportRow
    query = select(*(getattr(r, f.name) for f in fields(_Row))).where(r.batch_id == batch_id)
    return {(row[0], row[1]): _Row(*row) for row in session.execute(query)}


def _replace_rows(
    session: Session,
    batch_id: int,
    gone: Sequence[tuple[int, int]],
    added: Sequence[dict[str, Any]],
    changed: Sequence[dict[str, Any]],
) -> None:
    r = m.ImportRow
    by_sheet: dict[int, list[int]] = {}
    for sheet, number in gone:
        by_sheet.setdefault(sheet, []).append(number)
    for sheet, numbers in by_sheet.items():
        for chunk in chunks(numbers):
            session.execute(
                delete(r).where(
                    r.batch_id == batch_id, r.sheet_index == sheet, r.row_number.in_(chunk)
                )
            )
    for start in range(0, len(added), _INSERT_CHUNK):
        session.execute(insert(r), added[start : start + _INSERT_CHUNK])
    for start in range(0, len(changed), _INSERT_CHUNK):
        session.execute(update(r), changed[start : start + _INSERT_CHUNK])


# --------------------------------------------------------------------------- the service


class GridService:
    """SPEC 8.2 ``GridService``: pages of the grid and edit requests (``admin``)."""

    def __init__(
        self,
        factory: sessionmaker[Session],
        sandbox: Sandbox,
        *,
        importer: Importer,
        today: Callable[[], date] | None = None,
        limits: GridLimits | None = None,
        reader_limits: Limits | None = None,
    ) -> None:
        self._factory = factory
        self._sandbox = sandbox
        self._importer = importer
        self._today = today or local_today_factory(factory)
        self.limits = limits or GridLimits()
        self._reader_limits = reader_limits or Limits()
        self._busy: set[int] = set()
        self._busy_lock = threading.Lock()

    def store_initial(
        self, session: Session, batch: m.ImportBatch, wb: Workbook, records: Sequence[RawRecord]
    ) -> Literal["available", "unavailable"]:
        return store_grid(session, batch.id, wb, records, self.limits)[0]

    # ------------------------------------------------------------------ guards

    @staticmethod
    def _existing(session: Session, batch_id: int) -> m.ImportBatch:
        batch = session.get(m.ImportBatch, batch_id)
        if batch is None:
            raise ImportError_("E_BATCH_NOT_FOUND")
        return batch

    @staticmethod
    def _not_editable(batch: m.ImportBatch, state: BatchState) -> str | None:
        if batch.source is not BatchSource.PROFILE:
            return "source"
        if batch.status is not BatchStatus.PREVIEW:
            return "status"
        if state.opts.get("trial"):
            return "trial"
        if batch.grid_status == "unavailable":
            return "unavailable"
        if batch.grid_status != "available":
            return "legacy"
        return None

    def _editable(self, session: Session, batch_id: int) -> tuple[m.ImportBatch, BatchState]:
        batch = self._existing(session, batch_id)
        state = BatchState.load(batch.state)
        if self._not_editable(batch, state) is not None:
            raise ImportError_("E_GRID_NOT_EDITABLE")
        return batch, state

    @contextmanager
    def _exclusive(self, batch_id: int) -> Iterator[None]:
        with self._busy_lock:
            if batch_id in self._busy:
                raise ImportError_("E_GRID_BUSY")
            self._busy.add(batch_id)
        try:
            yield
        finally:
            with self._busy_lock:
                self._busy.discard(batch_id)

    def deny(self, batch_id: int, code: str, actor: Actor) -> None:
        """Audit a refused edit request: only the code."""
        require_admin(actor)
        if code not in _DENIED:
            return
        with acting_as(actor), self._factory.begin() as session:
            if session.get(m.ImportBatch, batch_id) is None:
                return
            write_audit(
                session.connection(),
                AuditAction.IMPORT_GRID_EDIT,
                outcome=AuditOutcome.DENIED,
                object_type="import_batch",
                object_id=batch_id,
                detail={"code": code.lower()},
                actor=actor,
            )
        log_event(_log, logging.WARNING, "import.grid_denied", batch_id=batch_id, error=code)

    # ------------------------------------------------------------------ reading

    def _sheets(
        self, session: Session, batch_id: int, state: BatchState
    ) -> list[tuple[int, str, int, int]]:
        g = m.ImportGridRow
        visible: dict[int, int] = {
            sheet: n
            for sheet, n in session.execute(
                select(g.sheet_index, func.count())
                .where(g.batch_id == batch_id, g.deleted.is_(False))
                .group_by(g.sheet_index)
            )
        }
        out = []
        for index, name, columns in state.grid.get("sheets", []):
            clean = clean_text(str(name), 100)
            out.append(
                (int(index), "" if clean is None else clean.text, visible.get(int(index), 0),
                 int(columns))
            )  # fmt: skip
        return out

    def _counts(self, session: Session, batch: m.ImportBatch, state: BatchState) -> dict[str, int]:
        edits = live_counts(session, batch.id, batch.grid_version)
        errors = session.scalar(
            select(func.count())
            .select_from(m.ImportRow)
            .where(m.ImportRow.batch_id == batch.id, m.ImportRow.status == RowStatus.ERROR)
        )
        warnings = len(state.warnings) + state.warnings_omitted + len(state.row_warnings)
        return {
            "errors": int(errors or 0) + len(state.batch_errors),
            "warnings": warnings,
            "edited": edits.edited,
            "inserted": edits.inserted,
            "deleted": edits.deleted,
        }

    def _hint(
        self, session: Session, batch: m.ImportBatch, state: BatchState
    ) -> tuple[str, str] | None:
        errors = _errors(session, batch.id).values()
        return profile_hint(
            session, batch.profile_id, _error_counts(errors, state.batch_errors).keys()
        )

    def info(self, batch_id: int, actor: Actor) -> GridInfo:
        require_admin(actor)
        with self._factory() as session:
            batch = self._existing(session, batch_id)
            state = BatchState.load(batch.state)
            reason = self._not_editable(batch, state)
            if reason is not None:
                return GridInfo(
                    batch_id, False, reason, batch.grid_version, [], {}, {}, batch.profile_id, None
                )
            return GridInfo(
                batch_id,
                True,
                None,
                batch.grid_version,
                self._sheets(session, batch_id, state),
                state.grid.get("columns", {}),
                self._counts(session, batch, state),
                batch.profile_id,
                self._hint(session, batch, state),
            )

    def page(
        self,
        batch_id: int,
        actor: Actor,
        *,
        sheet: int = 1,
        offset: int = 0,
        limit: int = 200,
        problems: bool = False,
        around: int | None = None,
    ) -> GridPage:
        """``around``: a row key; the page (of ``limit`` rows) holding it replaces ``offset``.
        A key that is not shown (deleted, unknown or filtered out) leaves ``offset`` as is."""
        require_admin(actor)
        if offset < 0 or not 1 <= limit <= self.limits.max_page:
            raise ImportError_("E_RANGE", "limit")
        g = m.ImportGridRow
        with self._factory() as session:
            batch, state = self._editable(session, batch_id)
            sheets = self._sheets(session, batch_id, state)
            width = next((s[3] for s in sheets if s[0] == sheet), None)
            if width is None:
                raise ImportError_("E_RANGE", "sheet")
            keys = list(
                session.scalars(
                    select(g.row_key)
                    .where(g.batch_id == batch_id, g.sheet_index == sheet, g.deleted.is_(False))
                    .order_by(g.position)
                )
            )
            r = m.ImportRow
            warnings: dict[int, list[tuple[str, str | None]]] = {}
            for s, row, code, field in (*state.warnings, *state.row_warnings):
                if int(s) == sheet and int(row) > 0:
                    found = warnings.setdefault(int(row), [])
                    if (str(code), field) not in found:
                        found.append((str(code), field))
            wanted = keys
            if problems:
                marked = set(warnings)
                marked.update(
                    session.scalars(
                        select(r.row_number).where(
                            r.batch_id == batch_id,
                            r.sheet_index == sheet,
                            r.status == RowStatus.ERROR,
                        )
                    )
                )
                wanted = [k for k in keys if k in marked]
            if around is not None and around in wanted:  # one linear search
                offset = wanted.index(around) // limit * limit
            page_keys = wanted[offset : offset + limit]
            ordinal = {k: i for i, k in enumerate(keys, start=1)}
            stored = {
                row.row_key: row
                for row in session.execute(
                    select(g.row_key, g.origin, g.orig_cells, g.cells).where(
                        g.batch_id == batch_id,
                        g.sheet_index == sheet,
                        g.row_key.in_(page_keys),
                    )
                )
            }
            parsed: dict[int, tuple[RowState, str | None, str | None]] = {
                number: (status.value, code, field)
                for number, status, code, field in session.execute(
                    select(r.row_number, r.status, r.error_code, r.error_field).where(
                        r.batch_id == batch_id,
                        r.sheet_index == sheet,
                        r.row_number.in_(page_keys),
                    )
                )
            }
            inserted = list(
                session.scalars(
                    select(g.row_key)
                    .where(g.batch_id == batch_id, g.sheet_index == sheet, g.origin == "inserted")
                    .order_by(g.row_key)
                )
            )
            counts = self._counts(session, batch, state)
            hint = self._hint(session, batch, state)
            version = batch.grid_version
        ignored = {row for s, row in state.grid.get("ignored_rows", []) if s == sheet}
        skipped = {row for s, row in state.grid.get("skipped_rows", []) if s == sheet}
        columns = state.grid.get("columns", {}).get(str(sheet), {})
        marks: dict[int, Literal["fixed", "persisting", "new"]] = {}
        groups: tuple[Literal["fixed", "persisting", "new"], ...] = ("fixed", "persisting", "new")
        for group in groups:
            for s, row in state.grid.get("diff", {}).get(group, []):
                if s == sheet:
                    marks[row] = group
        rows: list[GridRowView] = []
        for key in page_keys:
            entry = stored[key]
            orig = None if entry.orig_cells is None else decode_cells(entry.orig_cells)
            current = decode_cells(entry.cells) if entry.cells is not None else (orig or ())
            cells: list[GridCellView] = []
            for col in range(width):
                value = current[col] if col < len(current) else None
                text = cell_text(value)
                if orig is None:
                    changed = text != ""
                else:
                    old = orig[col] if col < len(orig) else None
                    changed = entry.cells is not None and (
                        cell_text(old) != text or _kind(old) != _kind(value)
                    )
                bidi = not text.isascii() and any(c in _BIDI for c in text)
                cells.append(GridCellView(text, _kind(value), changed, bidi))
            status: RowState = "outside"
            issues: list[IssueView] = []
            found_row = parsed.get(key)
            if found_row is not None:
                status = found_row[0]
                if found_row[1] is not None and status == "error":
                    issues.append(
                        (found_row[1], found_row[2], "error", columns_of(columns, found_row[2]))
                    )
            elif key in ignored:
                status = "ignored"
            elif key in skipped:
                status = "skipped"
            issues.extend(
                (code, field, "warning", columns_of(columns, field))
                for code, field in warnings.get(key, [])
            )
            is_new = entry.origin == "inserted"
            label = f"+{bisect_left(inserted, key) + 1}" if is_new else str(key)
            rows.append(
                GridRowView(
                    key,
                    label,
                    ordinal[key],
                    "inserted" if is_new else "file",
                    not is_new and entry.cells is not None,
                    status,
                    cells,
                    issues,
                    marks.get(key),
                )
            )
        return GridPage(
            batch_id,
            version,
            sheet,
            sheets,
            offset,
            len(wanted),
            rows,
            counts,
            hint,
            state.grid.get("columns", {}),
        )

    # ------------------------------------------------------------------ editing

    def edit(self, batch_id: int, request: GridEditRequest, actor: Actor) -> GridEditResult:
        """Apply one edit request (SPEC 6.7.3): all of it or nothing."""
        require_admin(actor)
        try:
            with self._exclusive(batch_id):
                return self._edit(batch_id, request, actor)
        except ImportError_ as exc:
            if exc.code != "E_BATCH_NOT_FOUND":
                self.deny(batch_id, exc.code, actor)
            raise

    def _edit(self, batch_id: int, request: GridEditRequest, actor: Actor) -> GridEditResult:
        version = request.version
        with self._factory() as session:  # read only: nothing is locked while the child works
            batch, state = self._editable(session, batch_id)
            row = (
                None if batch.profile_id is None else session.get(m.ImportProfile, batch.profile_id)
            )
            if (
                row is None
                or row.status is not ProfileStatus.VERIFIED
                or row.sha256 != batch.profile_sha256
            ):
                raise ImportError_("E_PREVIEW_STALE")
            if batch.grid_version != version:
                raise ImportError_("E_GRID_STALE")
            profile_yaml, kind = row.yaml, batch.kind.value
            states = _load_states(session, batch_id)
        sheets = [(int(i), str(n)) for i, n, _c in state.grid.get("sheets", [])]
        applied = apply_ops(states, request.ops, self.limits, sheets=[i for i, _n in sheets])
        if not applied.changed:
            return self._unchanged(batch_id, version)

        merged = {(r.sheet, r.row_key): r for r in states}
        newly_deleted: set[tuple[int, int]] = set()
        for new in applied.rows:
            old = merged.get((new.sheet, new.row_key))
            if new.deleted and (old is None or not old.deleted):
                newly_deleted.add((new.sheet, new.row_key))
            merged[(new.sheet, new.row_key)] = new
        by_sheet: dict[int, list[GridRowState]] = {index: [] for index, _n in sheets}
        for state_row in merged.values():
            by_sheet[state_row.sheet].append(state_row)
        for rows in by_sheet.values():
            rows.sort(key=lambda r: r.position)
        today = str(state.opts.get("today") or self._today().isoformat())
        job = GridJob(
            profile_yaml=profile_yaml,
            kind=kind,
            file_type=str(state.opts.get("file_type", "csv")),
            sheets=tuple(
                (
                    name,
                    tuple(
                        (r.row_key, r.position, encode_cells(r.current))
                        for r in by_sheet[index]
                        if not r.deleted
                    ),
                )
                for index, name in sheets
            ),
            today=today,
            as_of=state.opts.get("as_of"),
        )
        result = self._sandbox.run_grid(job, self._reader_limits)
        widths = {
            index: max((len(r.current) for r in by_sheet[index]), default=0) for index, _n in sheets
        }
        return self._store(
            batch_id, version, request, actor, applied, result, newly_deleted, widths
        )

    def _unchanged(self, batch_id: int, version: int) -> GridEditResult:
        with self._factory() as session:
            batch, state = self._editable(session, batch_id)
            asm, _items = self._importer.assemble_batch(session, batch, state)
            counts = self._counts(session, batch, state)
        empty = GridDiff([], [], [], [], {}, counts["warnings"], counts["warnings"])
        return GridEditResult(version, False, [], empty, counts, asm.can_commit, [], [], 0)

    def _write_rows(self, session: Session, batch_id: int, changed: Sequence[GridRowState]) -> None:
        g = m.ImportGridRow
        known: set[tuple[int, int]] = set()
        by_sheet: dict[int, list[int]] = {}
        for row in changed:
            by_sheet.setdefault(row.sheet, []).append(row.row_key)
        for sheet, keys in by_sheet.items():
            for chunk in chunks(sorted(keys)):
                found = session.scalars(
                    select(g.row_key).where(
                        g.batch_id == batch_id, g.sheet_index == sheet, g.row_key.in_(chunk)
                    )
                )
                known.update((sheet, key) for key in found)
            # Positions move first to free values (they are unique per sheet).
            for chunk in chunks(sorted(k for s, k in known if s == sheet)):
                session.execute(
                    update(g)
                    .where(g.batch_id == batch_id, g.sheet_index == sheet, g.row_key.in_(chunk))
                    .values(position=-1 - g.position)
                    .execution_options(synchronize_session=False)
                )
        updates: list[dict[str, Any]] = []
        inserts: list[dict[str, Any]] = []
        for row in changed:
            values = {
                "batch_id": batch_id,
                "sheet_index": row.sheet,
                "row_key": row.row_key,
                "position": row.position,
                "deleted": row.deleted,
                "cells": None if row.cells is None else encode_cells(row.cells),
            }
            if (row.sheet, row.row_key) in known:
                updates.append(values)
            else:
                inserts.append({**values, "origin": "inserted", "orig_cells": None})
        for start in range(0, len(updates), _INSERT_CHUNK):
            session.execute(update(g), updates[start : start + _INSERT_CHUNK])
        for start in range(0, len(inserts), _INSERT_CHUNK):
            session.execute(insert(g), inserts[start : start + _INSERT_CHUNK])

    def _store(
        self,
        batch_id: int,
        version: int,
        request: GridEditRequest,
        actor: Actor,
        applied: Any,
        result: Interpretation,
        newly_deleted: set[tuple[int, int]],
        widths: Mapping[int, int],
    ) -> GridEditResult:
        """Everything is computed in a read session; the write transaction only puts in what
        changed, so that it stays well under ``busy_timeout`` (F10-M2). It is refused if the
        version, the status or the state of the batch moved in between."""
        with self._factory() as session:
            batch = self._existing(session, batch_id)
            if batch.grid_version != version or batch.status is not BatchStatus.PREVIEW:
                raise ImportError_("E_GRID_STALE")
            old_state = batch.state
            state = BatchState.load(old_state)
            stored = _stored_rows(session, batch_id)
            before = {
                key: (row.error_code or "E_UNKNOWN", row.error_field)
                for key, row in stored.items()
                if row.status is RowStatus.ERROR and key[0] > 0
            }
            batch_before = {(str(c), f) for c, f in state.batch_errors}
            warnings_before = len(state.warnings) + state.warnings_omitted + len(state.row_warnings)
            if version == 0:
                state.grid["original"] = dict(_error_counts(before.values(), state.batch_errors))
            decisions = _decisions(state)
            decided = _decided_rows(state)
            apply_result(state, result)
            state.grid["sheets"] = [
                [index, name, max(width, widths.get(int(index), 0))]
                for index, name, width in state.grid.get("sheets", [])
            ]
            rows = sorted(
                (_Row(**{**r.model_dump(), "status": RowStatus(r.status)}) for r in result.rows),
                key=_Row.order,
            )
            new = {(r.sheet_index, r.row_number): r for r in rows}

            # A decision goes away with its row, or when what the row means changes.
            _drop_decisions(
                state,
                {
                    k
                    for k in decided
                    if k not in new or (k in stored and new[k].payload != stored[k].payload)
                },
            )
            asm, items = self._importer.assemble_rows(session, batch, state, rows)
            status = {it.key: it.status for it in items}
            moved = {
                k
                for k in _decided_rows(state)
                if k in stored and k in status and status[k] != stored[k].status.value
            }
            _drop_decisions(state, moved)
            dropped = decisions - _decisions(state)
            if dropped:
                state.warnings.append([0, 0, "W_DECISION_DROPPED", None])
                asm, items = self._importer.assemble_rows(session, batch, state, rows)
            self._derive(state, asm, items)

        for it in items:  # the derived status and error of every row
            row = new[it.key]
            row.status = RowStatus(it.status)
            row.error_code, row.error_field = it.error if it.error is not None else (None, None)
        after = {
            key: (row.error_code or "E_UNKNOWN", row.error_field)
            for key, row in new.items()
            if row.status is RowStatus.ERROR and key[0] > 0
        }
        batch_after = {(str(c), f) for c, f in state.batch_errors}
        diff = diff_errors(before, after, newly_deleted, batch_before, batch_after)
        diff = replace(
            diff,
            warnings_before=warnings_before,
            warnings_after=len(state.warnings) + state.warnings_omitted + len(state.row_warnings),
        )
        state.grid["diff"] = {
            "fixed": _marked(before.keys() - after.keys() - newly_deleted),
            "persisting": _marked(before.keys() & after.keys()),
            "new": _marked(after.keys() - before.keys()),
        }
        gone = sorted(k for k in stored if k not in new)
        added = [
            {"batch_id": batch_id, **row.values()} for k, row in new.items() if k not in stored
        ]
        changed = [
            {"batch_id": batch_id, **row.values()}
            for k, row in new.items()
            if k in stored and row != stored[k]
        ]
        state_text = state.dump()
        counts_text = json.dumps(asm.counts, separators=(",", ":"))
        detail = {
            "version": version + 1,
            "ops": len(request.ops),
            "cells": applied.cells_written,
            "rows_inserted": len(applied.created),
            "rows_deleted": applied.rows_deleted,
            "rows_restored": applied.rows_restored,
            "errors_before": len(before) + len(batch_before),
            "errors_after": len(after) + len(batch_after),
            "fixed": diff.count("fixed"),
            "persisting": diff.count("persisting"),
            "new": diff.count("new"),
            "removed": diff.count("removed"),
            "decisions_dropped": dropped,
        }

        with acting_as(actor), self._factory.begin() as session:
            claimed = session.execute(
                update(m.ImportBatch)
                .where(
                    m.ImportBatch.id == batch_id,
                    m.ImportBatch.grid_version == version,
                    m.ImportBatch.status == BatchStatus.PREVIEW,
                    m.ImportBatch.state == old_state,  # no answer was saved meanwhile
                )
                .values(grid_version=version + 1)
                .returning(m.ImportBatch.id)
            ).all()
            if not claimed:
                raise ImportError_("E_GRID_STALE")
            batch = self._existing(session, batch_id)
            batch.state, batch.counts = state_text, counts_text  # ORM: audited as before
            self._write_rows(session, batch_id, applied.rows)
            _replace_rows(session, batch_id, gone, added, changed)
            write_audit(
                session.connection(),
                AuditAction.IMPORT_GRID_EDIT,
                object_type="import_batch",
                object_id=batch_id,
                detail=detail,
                actor=actor,
            )

        with self._factory() as session:
            batch = self._existing(session, batch_id)
            diff = self._decorate(session, batch_id, state, diff)
            counts = self._counts(session, batch, state)
        log_event(
            _log,
            logging.INFO,
            "import.grid_edit",
            batch_id=batch_id,
            version=version + 1,
            errors=counts["errors"],
        )
        return GridEditResult(
            version + 1,
            True,
            applied.created,
            diff,
            counts,
            asm.can_commit,
            applied.undo,
            applied.redo,
            dropped,
        )

    @staticmethod
    def _derive(state: BatchState, asm: Assembly, items: Sequence[Item]) -> None:
        from app.imports.service import derive_state  # it imports this module

        derive_state(state, asm, items)

    @staticmethod
    def _decorate(session: Session, batch_id: int, state: BatchState, diff: GridDiff) -> GridDiff:
        """Labels and highlighted columns of the entries of the diff."""
        g = m.ImportGridRow
        inserted: dict[int, list[int]] = {}
        for sheet, key in session.execute(
            select(g.sheet_index, g.row_key)
            .where(g.batch_id == batch_id, g.origin == "inserted")
            .order_by(g.sheet_index, g.row_key)
        ):
            inserted.setdefault(sheet, []).append(key)

        def item(entry: GridDiffItem) -> GridDiffItem:
            if entry.row_key is None:
                return entry
            keys = inserted.get(entry.sheet, [])
            at = bisect_left(keys, entry.row_key)
            label = entry.label
            if at < len(keys) and keys[at] == entry.row_key:
                label = f"+{at + 1}"
            columns = state.grid.get("columns", {}).get(str(entry.sheet), {})
            field = entry.new_field if entry.changed else entry.field
            return replace(entry, label=label, columns=columns_of(columns, field))

        return replace(
            diff,
            fixed=[item(e) for e in diff.fixed],
            persisting=[item(e) for e in diff.persisting],
            new=[item(e) for e in diff.new],
            removed=[item(e) for e in diff.removed],
        )


def _marked(keys: Iterable[tuple[int, int]]) -> list[list[int]]:
    return [[s, r] for s, r in sorted(keys)[:_MARKED_MAX]]


def _kind(value: CellValue) -> CellKind | None:
    if value == "":
        return None
    coded = encode_cell(value)
    if coded is None:
        return None
    if isinstance(coded, str):
        return "s"
    tag = coded[0]
    return "n" if tag == "n" else "t" if tag == "t" else "b" if tag == "b" else "d"


def apply_result(state: BatchState, result: Interpretation) -> None:
    """Put what an interpretation found into the state of the batch."""
    state.type_mapping = [list(x) for x in result.type_mapping]
    state.balances = [list(x) for x in result.balances]
    state.grid["zero_openings"] = [list(x) for x in result.zero_openings]
    state.ignored = result.ignored
    state.skipped = result.skipped
    state.batch_errors = [[code, field] for code, field in result.batch_errors]
    state.warnings = [[0, 0, code, None] for code in state.grid.get("book_warnings", [])]
    state.warnings.extend(list(w) for w in result.warnings)
    state.warnings_omitted = result.warnings_omitted
    state.grid["ignored_rows"] = [list(x) for x in result.ignored_rows]
    state.grid["skipped_rows"] = [list(x) for x in result.skipped_rows]
    if result.field_columns:
        state.grid["columns"] = {
            str(sheet): fields for sheet, fields in result.field_columns.items()
        }


__all__ = [
    "CommitEdits",
    "GridCellView",
    "GridEditResult",
    "GridInfo",
    "GridOpError",
    "GridPage",
    "GridRowView",
    "GridService",
    "apply_result",
    "commit_edits",
    "drop_grid",
    "live_counts",
    "profile_hint",
    "store_grid",
]
