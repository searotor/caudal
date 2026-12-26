"""From a workbook to the rows of ``import_row`` (SPEC 6 steps 3-4; 6.7.3).

Pure and free of the database: the service calls it for the workbook a reader gave, and the
sandboxed child calls it for the edited grid of a preview. The result is a strict pydantic model
so that what comes back from the child is validated before the parent uses it.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Annotated, Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.core.types import MovementType
from app.imports.batch import parse_records
from app.imports.extract import AMOUNT_INDICATOR, UNITS_INDICATOR, ExtractStats, TableExtractor
from app.imports.grid import decode_cells, record_ordinals, safe_field
from app.imports.parse import TypeIssue
from app.imports.profile import ImportProfile
from app.imports.store import encode_row, error_payload, ignored_payload
from app.imports.types import (
    FileType,
    ImportError_,
    RawRecord,
    RowIssue,
    Sheet,
    Workbook,
)
from app.imports.values import clean_text

MAX_TYPE_MAPPING: Final = 300
MAX_WARNINGS: Final = 500
_MAX_ROWS: Final = 200_000  # rows of one result: the grid limit plus synthetic openings

_Code = Annotated[str, StringConstraints(pattern=r"^[EW]_[A-Z0-9_]{1,60}$")]
_Field = Annotated[str, StringConstraints(max_length=80)] | None
_Index = Annotated[int, Field(ge=0, le=2**31)]
_Sha = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class RowOut(_Model):
    sheet_index: _Index
    row_number: _Index
    status: Literal["ok", "duplicate", "skipped", "ignored", "error"]
    payload: Annotated[str, Field(max_length=65_536)] | None
    error_code: _Code | None = None
    error_field: _Field = None
    position: int | None = None
    record_sha: _Sha | None = None
    record_ord: Annotated[int, Field(ge=1)] | None = None


class Interpretation(_Model):
    """``GridParseResult`` of SPEC 8.2 (also the first reading of a file)."""

    rows: Annotated[list[RowOut], Field(max_length=_MAX_ROWS)]
    warnings: Annotated[
        list[tuple[_Index, _Index, _Code, _Field]], Field(max_length=MAX_WARNINGS)
    ] = []
    warnings_omitted: int = 0
    type_mapping: Annotated[list[tuple[str, str]], Field(max_length=MAX_TYPE_MAPPING)] = []
    balances: Annotated[
        list[tuple[str | None, str, str, str, int]], Field(max_length=_MAX_ROWS)
    ] = []
    # kind cash: account references whose statement starts at zero, with the first date
    zero_openings: Annotated[list[tuple[str | None, str]], Field(max_length=_MAX_ROWS)] = []
    ignored: int = 0
    skipped: int = 0
    ignored_rows: Annotated[list[tuple[int, int]], Field(max_length=_MAX_ROWS)] = []
    skipped_rows: Annotated[list[tuple[int, int]], Field(max_length=_MAX_ROWS)] = []
    # sheet -> canonical field -> 1-based columns it is read from
    field_columns: dict[int, dict[str, list[int]]] = {}
    # errors of the whole file (code, field): the edited grid no longer fits the profile
    batch_errors: Annotated[list[tuple[_Code, _Field]], Field(max_length=10)] = []


GridParseResult = Interpretation


@dataclass(frozen=True)
class GridJob:
    """What the child needs to interpret the grid again (plain values only)."""

    profile_yaml: str
    kind: str
    file_type: str
    # (name, [(row_key, position, JSON of the cells)]) of each sheet, rows in position order
    sheets: Sequence[tuple[str, Sequence[tuple[int, int, str]]]]
    today: str
    as_of: str | None

    def workbook(self) -> Workbook:
        return Workbook(
            FileType(self.file_type),
            tuple(
                Sheet(
                    name,
                    tuple(decode_cells(cells) for _k, _p, cells in rows),
                    row_keys=tuple(k for k, _p, _c in rows),
                )
                for name, rows in self.sheets
            ),
        )


def interpret(
    workbook: Workbook,
    profile: ImportProfile,
    *,
    today: date,
    as_of: date | None,
    positions: dict[tuple[int, int], int] | None = None,
) -> tuple[Interpretation, list[RawRecord]]:
    """Extract and parse ``workbook``. ``positions``: order of each row when there is a grid.
    File level problems raise :class:`ImportError_`."""
    stats = ExtractStats()
    records: list[RawRecord | RowIssue] = list(TableExtractor().extract(workbook, profile, stats))
    parsed = parse_records(records, profile, today=today, default_as_of=as_of)
    raw = [r for r in records if isinstance(r, RawRecord)]
    ordinals = record_ordinals(raw)
    shas = {(ref.sheet, ref.row): value for ref, value in ordinals.items()}
    stored, warnings = _store_rows(parsed)
    rows: list[RowOut] = []
    for row in stored:
        key = (row["sheet_index"], row["row_number"])
        sha, ordinal = shas.get(key, (None, None))
        rows.append(
            RowOut(
                **row,
                record_sha=sha,
                record_ord=ordinal,
                position=None if positions is None else positions.get(key),
            )
        )
    return (
        Interpretation(
            rows=rows,
            warnings=[(w.ref.sheet, w.ref.row, w.code, w.field) for w in warnings[:MAX_WARNINGS]],
            warnings_omitted=max(0, len(warnings) - MAX_WARNINGS),
            type_mapping=_type_mapping(records, parsed.rows, parsed.ignored, profile),
            balances=[
                (
                    b.account_ref,
                    b.currency,
                    b.as_of.isoformat(),
                    format(b.balance, "f"),
                    b.position,
                )
                for b in parsed.balances
            ],
            zero_openings=[(ref, day.isoformat()) for ref, day in parsed.zero_openings],
            ignored=stats.ignored,
            skipped=stats.skipped,
            ignored_rows=stats.ignored_rows,
            skipped_rows=stats.skipped_rows,
            field_columns={
                sheet: {name: sorted(cols) for name, cols in fields.items()}
                for sheet, fields in stats.field_columns.items()
            },
        ),
        raw,
    )


def interpret_job(job: GridJob) -> Interpretation:
    """The work of the child: a file level error becomes a batch error, never an exception."""
    profile = ImportProfile.from_yaml(job.profile_yaml)
    positions: dict[tuple[int, int], int] = {}
    for number, (_name, rows) in enumerate(job.sheets, start=1):
        for key, position, _cells in rows:
            positions[(number, key)] = position
    try:
        result, _records = interpret(
            job.workbook(),
            profile,
            today=date.fromisoformat(job.today),
            as_of=None if job.as_of is None else date.fromisoformat(job.as_of),
            positions=positions,
        )
    except ImportError_ as exc:
        return Interpretation(rows=[], batch_errors=[(exc.code, safe_field(exc.detail))])
    return result


def columns_of(field_columns: dict[str, list[int]], field: str | None) -> tuple[int, ...]:
    """The columns to highlight for an error on ``field``."""
    if not field:
        return ()
    names = {
        "amount": ("amount", "debit", "credit", AMOUNT_INDICATOR),
        "units": ("units", UNITS_INDICATOR),
        "isin": ("isin", "ticker", "other_code", "name"),
    }.get(field, (field,))
    return tuple(sorted({c for name in names for c in field_columns.get(name, [])}))


def _type_mapping(
    records: Sequence[RawRecord | RowIssue],
    rows: Sequence[Any],
    ignored: Sequence[Any],
    prof: ImportProfile,
) -> list[tuple[str, str]]:
    """Distinct (type text -> movement type) pairs applied, for the preview table."""
    if prof.types is None:
        return []
    source = prof.types.source
    texts: dict[tuple[int, int], str] = {}
    for rec in records:
        if isinstance(rec, RawRecord):
            clean = clean_text(rec.fields.get(source), 100)
            if clean is not None:
                texts[(rec.ref.sheet, rec.ref.row)] = clean.text
    seen: dict[tuple[str, str], None] = {}
    for row in rows:
        mtype = getattr(row, "type", None)
        text = texts.get((row.ref.sheet, row.ref.row))
        if isinstance(mtype, MovementType) and text is not None:
            seen.setdefault((text, mtype.value), None)
    for row in ignored:
        text = texts.get((row.ref.sheet, row.ref.row))
        if text is not None:
            seen.setdefault((text, "ignore"), None)
    return list(seen)[:MAX_TYPE_MAPPING]


def _store_rows(parsed: Any) -> tuple[list[dict[str, Any]], list[RowIssue]]:
    """``import_row`` values for every parsed item and the non-error issues (warnings)."""
    errors: dict[tuple[int, int], RowIssue] = {}
    warnings: list[RowIssue] = []
    for issue in parsed.issues:
        if issue.severity == "error":
            errors.setdefault((issue.ref.sheet, issue.ref.row), issue)
        else:
            warnings.append(issue)
    out: dict[tuple[int, int], dict[str, Any]] = {}

    def error_row(err: RowIssue, text: str | None = None) -> dict[str, Any]:
        return {
            "status": "error",
            "payload": error_payload(text, (err.code, err.field)),
            "error_code": err.code,
            "error_field": err.field,
        }

    for row in parsed.rows:
        key = (row.ref.sheet, row.ref.row)
        err = errors.get(key)
        out[key] = {
            "status": "error" if err else "ok",
            "payload": encode_row(row, {"pe": [err.code, err.field]} if err else None),
            "error_code": err.code if err else None,
            "error_field": err.field if err else None,
        }
    for ign in parsed.ignored:
        ign_err = errors.get((ign.ref.sheet, ign.ref.row))
        if ign_err is not None:  # e.g. E_BALANCE_MISMATCH on a row `ignore`d by its type
            out[(ign.ref.sheet, ign.ref.row)] = error_row(ign_err)
            continue
        out[(ign.ref.sheet, ign.ref.row)] = {
            "status": "ignored",
            "payload": ignored_payload(),
            "error_code": None,
            "error_field": None,
        }
    for dup in parsed.duplicates:
        out[(dup.ref.sheet, dup.ref.row)] = {
            "status": "duplicate",
            "payload": encode_row(dup, {"pd": 1}),
            "error_code": None,
            "error_field": None,
        }
    for key, err in errors.items():
        if key not in out:
            out[key] = error_row(err, err.text if isinstance(err, TypeIssue) else None)
    for number, line in enumerate(parsed.opening, start=1):
        out[(0, number)] = {
            "status": "ok",
            "payload": encode_row(line),
            "error_code": None,
            "error_field": None,
        }
    rows = [
        {"sheet_index": sheet, "row_number": row, **values}
        for (sheet, row), values in sorted(out.items())
    ]
    return rows, warnings
