"""Import service: preview, decisions, confirmation, rollback (SPEC 6 and 8.2).

Flow of ``preview``: the upload goes to ``/data/tmp`` (``TmpFiles``, deleted always: acceptance
criterion 12) -> type detected by content and compared with ``file.type`` -> read in the sandboxed
child process -> table extraction -> row interpretation -> the parsed rows are stored in
``import_row`` (``import_batch.status = 'preview'``) and everything that depends on the database
or on the user's decisions is derived from them by ``assemble`` (accounts, instruments, duplicates,
transfer proposals, prices). ``resolve`` stores decisions in ``import_batch.state`` and derives the
preview again; ``commit`` derives it once more inside one transaction and writes. All or nothing:
a single error row, an unresolved account or instrument, or an unacknowledged ``W_DEDUPE_HIGH``
blocks the commit.

Only ``verified`` profiles are used (PER-S1). Only an ``admin`` imports (SPEC 6.4, 9.1). Logs carry
ids, counts and codes, never cells, names or amounts; the audit row of a commit carries counts.

Categorisation (SPEC 5.10, 6 step 6b, phase 4b): every categorizable row gets a proposed category
from the user's overrides or the rules (``app.imports.categorize_rows``); the preview carries the
totals by category and ``preview_rows`` the proposal row by row; the commit stores category,
source and rule of each movement exactly as the preview showed them.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from collections import OrderedDict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import Any, Final, Literal, Protocol, cast, get_args

from sqlalchemy import CursorResult, NotNullable, Result, delete, func, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.core.types import Actor, AssetClass, InstrumentKind, MovementType
from app.db import models as m
from app.db.audit import AuditAction, acting_as, write_audit
from app.db.engine import truncate_wal
from app.db.models import (
    BatchKind,
    BatchSource,
    BatchStatus,
    MovementOrigin,
    PriceSourceKind,
    ProfileStatus,
    RowStatus,
)
from app.db.repository import SqlLedgerRepository, first_day
from app.db.types import utc_now_text
from app.imports.adapt import (
    ADAPT_CANDIDATES_MAX,
    E_PROFILE_ADAPT,
    adapt_profile,
    adaptable_fits,
    can_adapt,
)
from app.imports.anticipate import anticipate
from app.imports.assemble import (
    Assembly,
    BatchState,
    Item,
    PairSide,
    assemble,
    item_from_row,
    pair_legs,
)
from app.imports.batch import chronological
from app.imports.catalog import import_profile_yaml
from app.imports.categorize_rows import (
    category_fingerprint,
    check_override_count,
    merge_overrides,
    propose_categories,
    row_amount,
    summarize,
)
from app.imports.extract import file_options, select_profile_sheets
from app.imports.grid import GridLimits, count_key
from app.imports.grid_service import (
    apply_result,
    commit_edits,
    drop_grid,
    live_counts,
    profile_hint,
    store_grid,
)
from app.imports.group_preview import (
    GroupPlan,
    GroupPreviewRows,
    apply_group_decisions,
    compose_options,
    describe_groups,
    has_group_decisions,
    plan_groups,
)
from app.imports.group_store import GroupLegView, record_group, record_group_dismissal
from app.imports.interpret import GridJob, Interpretation, interpret
from app.imports.match import profile_matches
from app.imports.match_preview import (
    MatchPlan,
    MatchPreviewRows,
    apply_decisions,
    describe_rows,
    file_info,
    plan_matches,
)
from app.imports.matches import FileRowInfo, MatchService
from app.imports.matching import MatchKey, MatchSideRef
from app.imports.opening_move import (
    detach_openings,
    is_held_by_another,
    restore_openings,
    saved_of,
    state_text,
)
from app.imports.possible import apply_answers, forget_batch, remember
from app.imports.possible import shown as possible_shown
from app.imports.profile import ImportProfile
from app.imports.readers.csv_detect import SAMPLE_BYTES as CSV_SAMPLE_BYTES
from app.imports.readers.csv_detect import detect_csv
from app.imports.readers.sniff import TAIL_BYTES, sniff
from app.imports.reconciliation import store_cash_snapshots
from app.imports.resolve import (
    ALIAS_MAX,
    TRIAL_ACCOUNT_ID,
    InstrumentDecision,
    alias_texts,
    identity_text,
)
from app.imports.rules import pairing_error
from app.imports.textnorm import normalize_text
from app.imports.tmpfiles import TmpFiles
from app.imports.types import (
    FileOptions,
    FileType,
    ImportError_,
    ImportPreview,
    ImportResult,
    ImportTarget,
    InstrumentKey,
    Limits,
    NewInstrument,
    ParsedCashLine,
    ParsedMovement,
    ParsedPosition,
    ParsedPrice,
    PreviewDecisions,
    PreviewReconciliation,
    PreviewRow,
    ProposedProfile,
    RowIssue,
    SettledCash,
    SheetSelector,
    SourceRef,
    TmpFile,
    UnsupportedFile,
    Workbook,
)
from app.imports.values import clean_text
from app.logging import log_event
from app.prices.settings import local_today_factory, require_admin
from app.prices.store import WriteOutcome, rollback_batch_prices, write_price
from app.prices.validate import CURRENCY_RE, ISIN_RE, TICKER_RE, isin_check_digit_ok

_log = logging.getLogger("caudal.imports")

MAX_ISSUES: Final = 500
MAX_ROW_WARNINGS: Final = 500
MAX_ROWS_PAGE: Final = 1000
_MAX_CATEGORIES: Final = 500  # categories that can exist (app.cashflow.categories)
_ROWS_CACHE_ROWS: Final = 100_000  # rows (all cached batches together) kept for paging
HEAD_BYTES: Final = 8192
PREVIEW_TTL: Final = timedelta(hours=24)
_INSERT_CHUNK: Final = 1000
_MAX_NAME: Final = 120
_NOREF: Final = SourceRef(0, 0, None)
_KINDS: Final = frozenset(get_args(InstrumentKind))
_ASSET_CLASSES: Final = frozenset(get_args(AssetClass))
_SAFE_NAME = re.compile(r"[^\w .,()+@-]")


class Sandbox(Protocol):
    """``ReaderSandbox`` (the child process) or an in-process stand-in for tests."""

    def run(
        self, tmp_path: TmpFile, file_type: FileType, options: FileOptions, limits: Limits
    ) -> Workbook: ...

    def run_grid(self, job: GridJob, limits: Limits) -> Interpretation: ...


def _actor_text(actor: Actor) -> str:
    return f"{actor.kind}:{actor.id}" if actor.id else actor.kind


def _safe_name(name: str) -> str:
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    base = "".join(c for c in base if c.isprintable())
    return _SAFE_NAME.sub("_", base).strip()[:255] or "import"


@dataclass(frozen=True, slots=True)
class _LoadedProfile:
    row_id: int
    sha256: str
    profile: ImportProfile


def _preview_rows_of(items: Sequence[Item]) -> list[PreviewRow]:
    out: list[PreviewRow] = []
    for it in items:
        row = it.parsed
        if it.category is None or it.status != "ok":
            continue
        if not isinstance(row, ParsedMovement | ParsedCashLine):
            continue  # pragma: no cover - a category implies a movement row
        out.append(
            PreviewRow(
                it.ref,
                row.trade_date,
                row_amount(it),
                it.currency,
                row.description,
                row.counterparty,
                it.category,
            )
        )
    return out


class Importer:
    """SPEC 8.2 ``Importer``: preview, resolve, commit, discard and rollback of a batch."""

    def __init__(
        self,
        factory: sessionmaker[Session],
        tmp: TmpFiles,
        sandbox: Sandbox,
        *,
        today: Callable[[], date] | None = None,
        limits: Limits | None = None,
        grid_limits: GridLimits | None = None,
    ) -> None:
        self._grid_limits = grid_limits or GridLimits()
        self._factory = factory
        self._tmp = tmp
        self._sandbox = sandbox
        self._today = today or local_today_factory(factory)
        self._limits = limits or Limits()
        self._matches = MatchService(factory, today=self._today)
        # Pages of ``preview_rows`` come from the rows assembled for one state of one batch.
        self._rows_cache: OrderedDict[tuple[int, str, int], list[PreviewRow]] = OrderedDict()
        self._rows_lock = threading.Lock()

    # ------------------------------------------------------------------ profiles

    @staticmethod
    def _load_profile(
        session: Session, profile: ImportProfile | int, *, trial: bool = False
    ) -> _LoadedProfile:
        """The stored, verified profile. An ``unverified`` one is never used (PER-S1), except
        for the trial preview of its verification screen (``trial``), which cannot be committed
        while the profile stays unverified."""
        if isinstance(profile, int):
            row = session.get(m.ImportProfile, profile)
        else:
            row = session.execute(
                select(m.ImportProfile).where(
                    m.ImportProfile.sha256 == profile.sha256(),
                    m.ImportProfile.archived_at.is_(None),
                )
            ).scalar_one_or_none()
        if row is None or row.archived_at is not None:
            raise ImportError_("E_PROFILE_NOT_FOUND")
        if row.status is not ProfileStatus.VERIFIED and not trial:
            raise ImportError_("E_PROFILE_UNVERIFIED")
        parsed = ImportProfile.from_yaml(row.yaml)
        if parsed.sha256() != row.sha256:  # edited without going through verification
            raise ImportError_("E_PROFILE_UNVERIFIED", "sha256")
        return _LoadedProfile(row.id, row.sha256, parsed)

    def propose_profiles(self, data: bytes | TmpFile, actor: Actor) -> list[ProposedProfile]:
        """Verified profiles whose ``file.type`` and ``match`` fit the file (they only propose)."""
        tmp = data if isinstance(data, TmpFile) else None
        try:
            require_admin(actor)  # inside the try: the temporary file is deleted either way
            if tmp is None:
                if not isinstance(data, bytes):
                    raise TypeError("data")
                tmp = self._tmp.write([data], self._limits.max_bytes)
            file_type = self._sniff(tmp)
            if file_type is FileType.PP_XML:
                return []
            with self._factory() as session:
                rows = list(
                    session.execute(
                        select(m.ImportProfile.id, m.ImportProfile.yaml, m.ImportProfile.sha256)
                        .where(
                            m.ImportProfile.status == ProfileStatus.VERIFIED,
                            m.ImportProfile.archived_at.is_(None),
                        )
                        .order_by(m.ImportProfile.name)
                    )
                )
            candidates: list[tuple[int, ImportProfile]] = []
            others: list[tuple[int, ImportProfile]] = []  # of another type: could be adapted
            for row_id, text, sha in rows:
                try:
                    profile = ImportProfile.from_yaml(text)
                except ImportError_:
                    continue
                if profile.match is None or profile.sha256() != sha:
                    continue
                if profile.file.type == file_type.value:
                    candidates.append((row_id, profile))
                elif can_adapt(profile, file_type) and len(others) < ADAPT_CANDIDATES_MAX:
                    others.append((row_id, profile))
            books: dict[FileOptions, Workbook | None] = {}
            out: list[ProposedProfile] = []
            for row_id, profile in candidates:
                options = file_options(profile)
                if options not in books:
                    try:
                        books[options] = self._sandbox.run(tmp, file_type, options, self._limits)
                    except ImportError_ as exc:
                        log_event(_log, logging.INFO, "import.propose_read_failed", error=exc.code)
                        books[options] = None
                book = books[options]
                if book is not None and profile_matches(book, profile):
                    out.append(
                        ProposedProfile(row_id, profile.name, profile.kind, profile.sha256())
                    )
            if others and len(out) == 0:
                whole = self._read_any(tmp, file_type)
                for row_id, profile in others:
                    if whole is not None and adaptable_fits(profile, whole[0]):
                        out.append(
                            ProposedProfile(
                                row_id, profile.name, profile.kind, profile.sha256(), adapt=True
                            )
                        )
            return out
        finally:
            if tmp is not None:
                self._tmp.delete(tmp)

    def _read_any(
        self, tmp: TmpFile, file_type: FileType
    ) -> tuple[Workbook, str | None, str | None] | None:
        """Every sheet of the file, with the delimiter and encoding of a CSV (detected)."""
        delimiter = encoding = None
        try:
            if file_type is FileType.CSV:
                with self._tmp.path(tmp).open("rb") as handle:
                    sample = handle.read(CSV_SAMPLE_BYTES)
                delimiter, encoding = detect_csv(sample)
            options = FileOptions(
                encoding=encoding, delimiter=delimiter, sheets=SheetSelector(all=True)
            )
            return self._sandbox.run(tmp, file_type, options, self._limits), delimiter, encoding
        except ImportError_ as exc:
            log_event(_log, logging.INFO, "import.adapt_read_failed", error=exc.code)
            return None

    def adapt_profile(self, data: bytes | TmpFile, profile_id: int, actor: Actor) -> int:
        """Install a copy of a profile for the type of this file (IMPORT_PROFILES § 17 ter):
        ``user`` / ``unverified``, so it goes through the trial preview of the verification
        screen before anything is imported. The original stays as it is."""
        tmp = data if isinstance(data, TmpFile) else None
        try:
            require_admin(actor)
            if tmp is None:
                if not isinstance(data, bytes):
                    raise TypeError("data")
                tmp = self._tmp.write([data], self._limits.max_bytes)
            file_type = self._sniff(tmp)
            with self._factory() as session:
                loaded = self._load_profile(session, profile_id)
            if not can_adapt(loaded.profile, file_type):
                raise ImportError_(E_PROFILE_ADAPT, "type")
            whole = self._read_any(tmp, file_type)
            if whole is None:
                raise ImportError_(E_PROFILE_ADAPT, "read")
            book, delimiter, encoding = whole
            adapted = adapt_profile(loaded.profile, book, delimiter=delimiter, encoding=encoding)
            new_id = import_profile_yaml(self._factory, adapted.to_yaml(), actor)
            log_event(_log, logging.INFO, "import.profile_adapted", profile_id=new_id)
            return new_id
        finally:
            if tmp is not None:
                self._tmp.delete(tmp)

    # ------------------------------------------------------------------ preview

    def _head(self, tmp: TmpFile) -> bytes:
        with self._tmp.path(tmp).open("rb") as handle:
            return handle.read(HEAD_BYTES)

    def _sniff(self, tmp: TmpFile) -> FileType:
        """Type by content: the first bytes and, for a zip, the central directory at the end."""
        with self._tmp.path(tmp).open("rb") as handle:
            head = handle.read(HEAD_BYTES)
            handle.seek(max(0, tmp.size - TAIL_BYTES))
            tail = handle.read(TAIL_BYTES)
        return sniff(head, tail)

    def preview(
        self,
        data: bytes | TmpFile,
        profile: ImportProfile | int,
        target: ImportTarget,
        actor: Actor,
        *,
        file_name: str = "import",
        trial: bool = False,
    ) -> ImportPreview:
        """Read ``data`` with a verified profile and store the preview. Deletes the tmp file.

        ``trial=True`` is the test on a file of the verification screen of an ``unverified``
        profile (IMPORT_PROFILES 17 bis): the batch is a normal preview, but it cannot be
        committed until the profile is verified, and ``verify_profile`` asks for it.
        """
        tmp = data if isinstance(data, TmpFile) else None
        try:
            require_admin(actor)
            if tmp is None:
                if not isinstance(data, bytes):
                    raise TypeError("data")
                tmp = self._tmp.write([data], self._limits.max_bytes)
            return self._preview(tmp, profile, target, actor, file_name, trial)
        except ImportError_ as exc:
            log_event(_log, logging.WARNING, "import.preview_failed", error=exc.code)
            raise
        finally:
            if tmp is not None:
                self._tmp.delete(tmp)

    def _preview(
        self,
        tmp: TmpFile,
        profile: ImportProfile | int,
        target: ImportTarget,
        actor: Actor,
        file_name: str,
        trial: bool = False,
    ) -> ImportPreview:
        with self._factory() as session:
            loaded = self._load_profile(session, profile, trial=trial)
            if target.account_id is not None and session.get(m.Account, target.account_id) is None:
                raise ImportError_("E_ACCOUNT_NOT_FOUND")
        prof = loaded.profile
        detected = self._sniff(tmp)  # first: the type tells which profile reads the file at all
        if detected.value != prof.file.type:
            raise UnsupportedFile("E_FILE_PROFILE_TYPE", detected.value)
        fields = prof.available_fields()
        no_account = (
            prof.kind != "prices" and target.account_id is None and "account_ref" not in fields
        )
        if no_account and not trial:
            raise ImportError_("E_ACCOUNT_REQUIRED")
        if prof.kind == "positions" and target.as_of is None and "as_of" not in fields:
            if not trial:
                raise ImportError_("E_AS_OF_REQUIRED")
            target = replace(target, as_of=self._today())  # a trial: any date shows the reading
        workbook = self._sandbox.run(tmp, detected, file_options(prof), self._limits)
        workbook = select_profile_sheets(workbook, prof)
        today = self._today()
        positions = {
            (number, index): index * 1024
            for number, sheet in enumerate(workbook.sheets, start=1)
            for index in range(1, len(sheet.rows) + 1)
        }
        result, records = interpret(workbook, prof, today=today, as_of=target.as_of)
        state = BatchState(opts=_options(prof))
        state.opts.update(
            {
                "trial": trial,
                "trial_no_account": trial and no_account,
                "today": today.isoformat(),
                "as_of": None if target.as_of is None else target.as_of.isoformat(),
                "file_type": detected.value,
            }
        )
        state.grid["book_warnings"] = list(workbook.warnings)
        apply_result(state, result)
        if trial and no_account:
            state.warnings.append([0, 0, "W_TRIAL_NO_ACCOUNT", None])
        with acting_as(actor), self._factory.begin() as session:
            batch = m.ImportBatch(
                source=BatchSource.PROFILE,
                profile_id=loaded.row_id,
                profile_sha256=loaded.sha256,
                kind=BatchKind(prof.kind),
                account_id=target.account_id,
                file_sha256=tmp.sha256,
                file_name=_safe_name(file_name),
                file_size=tmp.size,
                status=BatchStatus.PREVIEW,
                counts="{}",
                created_by=_actor_text(actor),
                state=state.dump(),
            )
            session.add(batch)
            session.flush()
            grid_status, sheets = store_grid(
                session, batch.id, workbook, records, self._grid_limits
            )
            batch.grid_status = grid_status
            if grid_status == "available":
                state.grid["sheets"] = sheets
            else:
                state.grid = {}
                state.warnings.append([0, 0, "W_GRID_UNAVAILABLE", None])
            stored = [
                {
                    "batch_id": batch.id,
                    **row.model_dump(),
                    "position": (
                        positions.get((row.sheet_index, row.row_number))
                        if grid_status == "available"
                        else None
                    ),
                }
                for row in result.rows
            ]
            for start in range(0, len(stored), _INSERT_CHUNK):
                session.execute(insert(m.ImportRow), stored[start : start + _INSERT_CHUNK])
            preview = self._refresh(session, batch, state)
        log_event(
            _log,
            logging.INFO,
            "import.preview",
            batch_id=preview.batch_id,
            ok=preview.counts["ok"],
            duplicate=preview.counts["duplicate"],
            error=preview.counts["error"],
        )
        return preview

    # ------------------------------------------------------------------ shared steps

    @staticmethod
    def _batch(session: Session, batch_id: int, status: BatchStatus) -> m.ImportBatch:
        batch = session.get(m.ImportBatch, batch_id)
        if batch is None or batch.source is not BatchSource.PROFILE:
            raise ImportError_("E_BATCH_NOT_FOUND")
        if batch.status is not status:
            raise ImportError_("E_BATCH_STATE")
        return batch

    def _assemble(
        self, session: Session, batch: m.ImportBatch, state: BatchState, *, strict: bool = False
    ) -> tuple[Assembly, list[Item]]:
        rows = session.execute(
            select(
                m.ImportRow.sheet_index,
                m.ImportRow.row_number,
                m.ImportRow.status,
                m.ImportRow.payload,
                m.ImportRow.error_code,
                m.ImportRow.error_field,
                m.ImportRow.record_sha,
                m.ImportRow.record_ord,
            )
            .where(m.ImportRow.batch_id == batch.id)
            .order_by(
                m.ImportRow.sheet_index,
                func.coalesce(m.ImportRow.position, m.ImportRow.row_number),
                m.ImportRow.row_number,
            )
        )
        return self.assemble_rows(session, batch, state, rows, strict=strict)

    def assemble_rows(
        self,
        session: Session,
        batch: m.ImportBatch,
        state: BatchState,
        rows: Iterable[Any],
        *,
        strict: bool = False,
    ) -> tuple[Assembly, list[Item]]:
        """Assemble rows shaped as ``import_row`` (in file order). Reads only: the grid service
        runs it before it opens its write transaction."""
        items = [item_from_row(r) for r in rows]
        asm = assemble(session, batch, state, items)
        plan_groups(session, batch, state, asm, items, strict=strict)  # SPEC 6.8.8
        propose_categories(
            SqlLedgerRepository(self._factory), session, batch, state, items, strict=strict
        )
        plan_matches(session, batch, state, asm, items, strict=strict)  # step 6c (SPEC 6.6.3)
        return asm, items

    def _refresh(self, session: Session, batch: m.ImportBatch, state: BatchState) -> ImportPreview:
        """Assemble, write back the derived statuses and counts, and build the preview."""
        asm, items = self._assemble(session, batch, state)
        changes = []
        for it in items:
            code, field = it.error if it.error is not None else (None, None)
            if (it.status, code, field) != it.stored:
                changes.append(
                    {
                        "batch_id": batch.id,
                        "sheet_index": it.sheet,
                        "row_number": it.row,
                        "status": RowStatus(it.status),
                        "error_code": code,
                        "error_field": field,
                    }
                )
        for start in range(0, len(changes), _INSERT_CHUNK):
            session.execute(update(m.ImportRow), changes[start : start + _INSERT_CHUNK])
        batch.counts = json.dumps(asm.counts, separators=(",", ":"))
        derive_state(state, asm, items)
        batch.state = state.dump()
        reconciliation = anticipate(SqlLedgerRepository(self._factory), session, batch, state, asm)
        edits = live_counts(session, batch.id, batch.grid_version) if batch.grid_version else None
        keys = {
            count_key(it.error[0], it.error[1])
            for it in items
            if it.status == "error" and it.error is not None
        }
        keys.update(count_key(str(c), f) for c, f in state.batch_errors)
        preview = _build_preview(session, batch, state, asm, reconciliation)
        return replace(
            preview,
            settled_cash=_settled_cash(session, items, asm.matches),
            grid_status=cast('Literal["none", "available", "unavailable"]', batch.grid_status),
            grid_version=batch.grid_version,
            edits=edits,
            profile_hint=profile_hint(session, batch.profile_id, keys),
        )

    def assemble_batch(
        self, session: Session, batch: m.ImportBatch, state: BatchState
    ) -> tuple[Assembly, list[Item]]:
        """The assembly of a preview without writing anything (used by the grid service)."""
        return self._assemble(session, batch, state)

    def get_preview(self, batch_id: int, actor: Actor) -> ImportPreview:
        """The current preview of a batch (for reloads)."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            batch = self._batch(session, batch_id, BatchStatus.PREVIEW)
            return self._refresh(session, batch, BatchState.load(batch.state))

    def preview_rows(
        self, batch_id: int, actor: Actor, *, offset: int = 0, limit: int = 200
    ) -> list[PreviewRow]:
        """The categorizable rows of a preview with their proposed category, a page at a time.

        Rows come in file order; ``limit`` is at most 1 000. The texts are for the administrator
        who is importing (the UI escapes them) and are never logged.
        """
        require_admin(actor)
        if offset < 0 or not 0 < limit <= MAX_ROWS_PAGE:
            raise ImportError_("E_RANGE", "limit")
        with self._factory() as session:
            batch = self._batch(session, batch_id, BatchStatus.PREVIEW)
            # the state changes with every answer (and preview), the version with every edit
            key = (batch_id, batch.state, batch.grid_version)
            with self._rows_lock:
                cached = self._rows_cache.get(key)
                if cached is not None:
                    self._rows_cache.move_to_end(key)
            if cached is None:
                state = BatchState.load(batch.state)
                _asm, items = self._assemble(session, batch, state)
                cached = _preview_rows_of(items)
                # Cached only if it is what the user was shown (same proposals as at the last
                # preview); if the rules changed since, the next page assembles again.
                if not state.category_fp or state.category_fp == category_fingerprint(items):
                    with self._rows_lock:
                        self._rows_cache[key] = cached
                        total = sum(len(v) for v in self._rows_cache.values())
                        while self._rows_cache and total > _ROWS_CACHE_ROWS:
                            _k, dropped = self._rows_cache.popitem(last=False)
                            total -= len(dropped)
        return cached[offset : offset + limit]

    def match_rows(self, batch_id: int, actor: Actor) -> MatchPreviewRows:
        """The pairs of 6.6.3 of a preview with both sides described (proposals, ambiguous legs
        with their candidates, accepted and dismissed), for the section «Traspasos y cargos
        internos». Only the administrator who is importing; the texts are never logged."""
        require_admin(actor)
        with self._factory() as session:
            batch = self._batch(session, batch_id, BatchStatus.PREVIEW)
            asm, _items = self._assemble(session, batch, BatchState.load(batch.state))
            plan = cast("MatchPlan", asm.matches)
            return describe_rows(session, plan)

    def group_rows(self, batch_id: int, actor: Actor) -> GroupPreviewRows:
        """The securities pairs and groups of a preview with their legs described (6.8.8)."""
        require_admin(actor)
        with self._factory() as session:
            batch = self._batch(session, batch_id, BatchStatus.PREVIEW)
            asm, _items = self._assemble(session, batch, BatchState.load(batch.state))
            return describe_groups(cast("GroupPlan", asm.groups))

    def group_candidates(
        self, batch_id: int, single: MatchSideRef, actor: Actor
    ) -> tuple[GroupLegView, tuple[GroupLegView, ...]]:
        """«Componer a mano» of a preview: the single leg and its candidates (6.8.8)."""
        require_admin(actor)
        with self._factory() as session:
            batch = self._batch(session, batch_id, BatchStatus.PREVIEW)
            state = BatchState.load(batch.state)
            asm, _items = self._assemble(session, batch, state)
            return compose_options(session, state, asm, single)

    def _evict_rows(self, batch_id: int) -> None:
        """Drop the cached rows (texts of the file) of a batch that is no longer a preview."""
        with self._rows_lock:
            for key in [k for k in self._rows_cache if k[0] == batch_id]:
                del self._rows_cache[key]

    # ------------------------------------------------------------------ decisions

    def resolve(self, batch_id: int, decisions: PreviewDecisions, actor: Actor) -> ImportPreview:
        """Store the user's decisions (they add to the earlier ones) and derive the preview."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            batch = self._batch(session, batch_id, BatchStatus.PREVIEW)
            state = BatchState.load(batch.state)
            self._apply_decisions(session, batch, state, decisions)
            if decisions.accepted_transfer_pairs or decisions.revoked_transfer_pairs:
                self._apply_pairs(session, batch, state, decisions)
            if decisions.same_rows or decisions.distinct_rows or decisions.reset_rows:
                asm, _items = self._assemble(session, batch, state)
                state.possible = apply_answers(
                    state.possible,
                    asm.possible,
                    same=decisions.same_rows,
                    distinct=decisions.distinct_rows,
                    reset=decisions.reset_rows,
                )
            if _has_match_decisions(decisions):
                asm, _items = self._assemble(session, batch, state)
                apply_decisions(session, state, asm, decisions)
            if has_group_decisions(decisions):
                asm, _items = self._assemble(session, batch, state)
                apply_group_decisions(session, state, asm, decisions)
            preview = self._refresh(session, batch, state)
        log_event(_log, logging.INFO, "import.resolve", batch_id=batch_id)
        return preview

    @staticmethod
    def _apply_decisions(
        session: Session, batch: m.ImportBatch, state: BatchState, d: PreviewDecisions
    ) -> None:
        for ref, account_id in d.account_aliases.items():
            if not ref or len(ref) > 100:
                raise ImportError_("E_RANGE", "account_ref")
            if session.get(m.Account, account_id) is None:
                raise ImportError_("E_ACCOUNT_NOT_FOUND")
            state.accounts[ref] = account_id
        for key, answer in d.instrument_aliases.items():
            if not any((key.isin, key.ticker, key.other_code, key.name)):
                raise ImportError_("E_REQUIRED", "instrument")
            if isinstance(answer, NewInstrument):
                if batch.kind is BatchKind.PRICES:
                    raise ImportError_("E_PRICE_NEW_INSTRUMENT")  # prices never create instruments
                _check_new_instrument(session, answer)
                decision = InstrumentDecision(key, new=answer)
            else:
                if session.get(m.Instrument, answer) is None:
                    raise ImportError_("E_INSTRUMENT_UNKNOWN")
                decision = InstrumentDecision(key, instrument_id=answer)
            state.instruments[identity_text(key)] = decision
        for key in d.discard_instruments:
            if batch.kind is not BatchKind.PRICES:
                raise ImportError_("E_DISCARD_NOT_ALLOWED")
            state.instruments[identity_text(key)] = InstrumentDecision(key, discard=True)
        if d.acknowledge_dedupe:
            state.ack_dedupe = True
        if d.move_opening is not None:
            state.move_opening = d.move_opening
        if d.category_overrides:
            check_override_count(len(d.category_overrides))  # before touching anything
            wanted = {c for c in d.category_overrides.values() if c is not None}
            if wanted:  # one query for every distinct category (at most 500 exist)
                if len(wanted) > _MAX_CATEGORIES:  # more than can exist: no need to ask
                    raise ImportError_("E_CATEGORY_NOT_FOUND")
                found = {
                    cid: archived
                    for cid, archived in session.execute(
                        select(m.Category.id, m.Category.archived_at).where(
                            m.Category.id.in_(sorted(wanted))
                        )
                    )
                }
                if len(found) != len(wanted):
                    raise ImportError_("E_CATEGORY_NOT_FOUND")
                if any(archived is not None for archived in found.values()):
                    raise ImportError_("E_CATEGORY_ARCHIVED")
            merge_overrides(
                state, {(int(w.sheet), int(w.row)): c for w, c in d.category_overrides.items()}
            )

    def _apply_pairs(
        self,
        session: Session,
        batch: m.ImportBatch,
        state: BatchState,
        d: PreviewDecisions,
    ) -> None:
        revoked = {_pair_key(a, b) for a, b in d.revoked_transfer_pairs}
        state.pairs = [p for p in state.pairs if _pair_key(*p) not in revoked]
        asm, _items = self._assemble(session, batch, state)
        used = {side for pair in state.pairs for side in pair}
        for a, b in d.accepted_transfer_pairs:
            if a == b or a in used or b in used or (isinstance(a, int) and isinstance(b, int)):
                raise ImportError_("E_PAIR_INVALID")
            legs = pair_legs(session, a, b, asm.items)
            if legs is None:
                raise ImportError_("E_PAIR_INVALID")
            if (code := pairing_error(*legs)) is not None:
                raise ImportError_(code)
            state.pairs.append((a, b))
            used.update((a, b))

    # ------------------------------------------------------------------ discard / expire

    def discard(self, batch_id: int, actor: Actor) -> None:
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            batch = self._batch(session, batch_id, BatchStatus.PREVIEW)
            had_grid = batch.grid_status == "available"
            batch.status = BatchStatus.DISCARDED
            batch.state = "{}"
            self._evict_rows(batch_id)
            session.execute(delete(m.ImportRow).where(m.ImportRow.batch_id == batch_id))
            drop_grid(session, batch_id)
        if had_grid:
            truncate_wal(self._factory)

    def expire_previews(self, older_than: timedelta = PREVIEW_TTL) -> int:
        """Mark previews older than ``older_than`` as ``expired`` and drop their rows."""
        cutoff = (datetime.fromisoformat(utc_now_text()) - older_than).strftime(
            "%Y-%m-%dT%H:%M:%S.%f"
        )[:-3] + "Z"
        with self._factory.begin() as session:
            batches = list(
                session.scalars(
                    select(m.ImportBatch).where(
                        m.ImportBatch.status == BatchStatus.PREVIEW,
                        m.ImportBatch.created_at < cutoff,
                    )
                )
            )
            for batch in batches:
                batch.status = BatchStatus.EXPIRED
                self._evict_rows(batch.id)
                batch.state = "{}"
                session.execute(delete(m.ImportRow).where(m.ImportRow.batch_id == batch.id))
                drop_grid(session, batch.id)
        if batches:
            truncate_wal(self._factory)
        return len(batches)

    # ------------------------------------------------------------------ commit

    @staticmethod
    def _require_verified(session: Session, batch: m.ImportBatch) -> None:
        """A trial preview of an unverified profile (or one edited since) is never committed."""
        if batch.source is not BatchSource.PROFILE:
            return
        row = session.get(m.ImportProfile, batch.profile_id) if batch.profile_id else None
        if (
            row is None  # the profile was deleted since the preview
            or row.status is not ProfileStatus.VERIFIED
            or row.sha256 != batch.profile_sha256
        ):
            raise ImportError_("E_PROFILE_UNVERIFIED")

    def commit(
        self,
        batch_id: int,
        actor: Actor,
        *,
        expected_sha256: str | None = None,
        expected_grid_version: int | None = None,
    ) -> ImportResult:
        """Write the batch in one transaction. ``expected_sha256`` binds the confirmation to the
        file the user saw (SPEC 6 step 8)."""
        require_admin(actor)
        try:
            with acting_as(actor), self._factory.begin() as session:
                batch = self._batch(session, batch_id, BatchStatus.PREVIEW)
                if expected_sha256 is not None and expected_sha256 != batch.file_sha256:
                    raise ImportError_("E_FILE_HASH_MISMATCH")
                if batch.grid_version > 0 and expected_grid_version != batch.grid_version:
                    raise ImportError_("E_GRID_STALE")  # edited since the user saw it
                self._require_verified(session, batch)
                state = BatchState.load(batch.state)
                if state.opts.get("trial_no_account"):  # never written, even once verified
                    raise ImportError_("E_TRIAL_NO_ACCOUNT")
                asm, items = self._assemble(session, batch, state, strict=True)
                if any(it.account_id == TRIAL_ACCOUNT_ID for it in items):
                    raise ImportError_("E_TRIAL_NO_ACCOUNT")  # defence: the placeholder account
                if state.category_fp and state.category_fp != category_fingerprint(items):
                    raise ImportError_("E_PREVIEW_STALE")  # the rules changed since the preview
                if not asm.can_commit:
                    raise ImportError_("E_BATCH_NOT_READY", _not_ready_reason(asm))
                edits = commit_edits(session, batch, state, items)
                writer = _Writer(
                    session, batch, state, asm, self._matches, actor, edits.edited_rows
                )
                result = writer.write()
                same_rows = remember(session, batch_id, asm.possible)
                if edits.counts is not None:
                    batch.edit_counts = edits.counts.dump()
                batch.status = BatchStatus.COMMITTED
                self._evict_rows(batch_id)
                batch.committed_at = utc_now_text()
                batch.counts = json.dumps(asm.counts, separators=(",", ":"))
                # file derived texts are not kept after the commit; only what a rollback needs
                batch.state = state_text(result.moved_openings)
                session.execute(delete(m.ImportRow).where(m.ImportRow.batch_id == batch_id))
                had_grid = batch.grid_status == "available"
                drop_grid(session, batch_id)
                edit_detail = (
                    {}
                    if edits.counts is None
                    else {"edit_counts": edits.counts.model_dump(exclude={"fixed"})}
                )
                write_audit(
                    session.connection(),
                    AuditAction.IMPORT_COMMIT,
                    object_type="import_batch",
                    object_id=batch_id,
                    detail={
                        "kind": batch.kind.value,
                        "movements": result.movements,
                        "positions": result.positions,
                        "prices": result.prices,
                        "instruments": result.created_instruments,
                        "pairs": result.paired_transfers,
                        "snapshots": result.cash_snapshots,
                        "matches": result.matches_applied,
                        "groups": result.groups_applied,
                        "dismissed": result.matches_dismissed,
                        "duplicates": asm.counts["duplicate"],
                        "same_rows": same_rows,
                        "openings_moved": len(result.moved_openings),
                        **edit_detail,
                    },
                    actor=actor,
                )
                accounts = writer.cache_accounts()
        except IntegrityError:  # another batch wrote the same keys meanwhile
            raise ImportError_("E_BATCH_CONFLICT") from None

        if had_grid:
            truncate_wal(self._factory)
        self._invalidate(accounts, result.earliest_date)
        quotes = result.prices  # a plain count; named so the log rule sees no price value
        log_event(
            _log,
            logging.INFO,
            "import.commit",
            batch_id=batch_id,
            movements=result.movements,
            positions=result.positions,
            prices=quotes,
        )
        return ImportResult(
            batch_id=result.batch_id,
            status="committed",
            movements=result.movements,
            positions=result.positions,
            prices=result.prices,
            created_instruments=result.created_instruments,
            paired_transfers=result.paired_transfers,
            affected_accounts=frozenset(accounts),
            earliest_date=result.earliest_date,
            cash_snapshots=result.cash_snapshots,
            matches_applied=result.matches_applied,
            matches_dismissed=result.matches_dismissed,
            groups_applied=result.groups_applied,
            groups_dismissed=result.groups_dismissed,
        )

    # ------------------------------------------------------------------ rollback

    def rollback(self, batch_id: int, actor: Actor) -> None:
        """Delete everything the batch wrote: movements, declared positions and prices.

        Instruments created by the batch and aliases stay (other data may refer to them).
        """
        require_admin(actor)
        dates: dict[int, date] = {}
        gone: set[int] = set()  # instruments of the deleted movements
        with acting_as(actor), self._factory.begin() as session:
            batch = self._batch(session, batch_id, BatchStatus.COMMITTED)
            if is_held_by_another(session, batch_id):
                raise ImportError_("E_BATCH_CONFLICT")  # a newer batch moved this one's opening
            originated = session.scalar(
                select(func.count())
                .select_from(m.Movement)
                .join(
                    m.PositionSnapshot,
                    m.Movement.reconciliation_snapshot_id == m.PositionSnapshot.id,
                )
                .where(m.PositionSnapshot.import_batch_id == batch_id)
            )
            if originated:  # adjustments / opening written from this batch's snapshots (F4-M2)
                raise ImportError_("E_BATCH_HAS_RECONCILIATION")
            for account_id, traded, valued, instrument_id, cash_id in session.execute(
                select(
                    m.Movement.account_id,
                    m.Movement.trade_date,
                    m.Movement.value_date,
                    m.Movement.instrument_id,
                    m.Movement.cash_account_id,
                ).where(m.Movement.import_batch_id == batch_id)
            ):
                first = first_day(traded, valued)
                # The cash account too: once the movements are gone, nothing links it any more.
                for touched in (account_id, cash_id):
                    if touched is not None and (touched not in dates or first < dates[touched]):
                        dates[touched] = first
                if instrument_id is not None:
                    gone.add(instrument_id)
            # SPEC 6.6.5: the matches the batch created are undone (what is not its own is restored
            # exactly); another applied match that depends on it refuses the revert.
            match_touched: dict[int, date] = {}
            undone = self._matches.undo_for_rollback(session, batch_id, touched=match_touched)
            for touched_account, touched_day in match_touched.items():
                if touched_account not in dates or touched_day < dates[touched_account]:
                    dates[touched_account] = touched_day
            moved = _deleted(
                session.execute(delete(m.Movement).where(m.Movement.import_batch_id == batch_id))
            )
            saved = saved_of(batch.state)
            reopened = restore_openings(session, saved) if saved else 0
            batch.state = "{}"  # nothing left to restore
            snapshots = _deleted(
                session.execute(
                    delete(m.PositionSnapshot).where(m.PositionSnapshot.import_batch_id == batch_id)
                )
            )
            rolled = rollback_batch_prices(session, batch_id)
            priced = rolled.deleted
            price_days = rolled.first_day
            # The deleted rows may have replaced provider prices: ask the providers again from
            # the first deleted date at their next run (as the price CSV does).
            for ins_id, reload_day in price_days.items():
                for src in session.scalars(
                    select(m.InstrumentPriceSource).where(
                        m.InstrumentPriceSource.instrument_id == ins_id
                    )
                ):
                    if src.reload_from is None or reload_day < src.reload_from:
                        src.reload_from = reload_day
                    src.last_attempt_on = None
            accounts_by_price = _accounts_of_instruments(session, price_days)
            session.execute(
                delete(m.ImportEditTombstone).where(m.ImportEditTombstone.batch_id == batch_id)
            )
            forget_batch(session, batch_id)
            batch.status = BatchStatus.ROLLED_BACK
            self._evict_rows(batch_id)
            write_audit(
                session.connection(),
                AuditAction.IMPORT_ROLLBACK,
                object_type="import_batch",
                object_id=batch_id,
                detail={
                    "movements": moved,
                    "positions": snapshots,
                    "prices": priced,
                    "openings_restored": reopened,
                    "matches_undone": undone,
                },
                actor=actor,
            )
        for account_id, day in accounts_by_price.items():
            if account_id not in dates or day < dates[account_id]:
                dates[account_id] = day
        if dates:
            self._invalidate(set(dates), min(dates.values()), frozenset(gone))
        quotes = priced  # a plain count
        log_event(
            _log, logging.INFO, "import.rollback", batch_id=batch_id, movements=moved, prices=quotes
        )

    def _invalidate(
        self, accounts: set[int], earliest: date | None, gone: frozenset[int] = frozenset()
    ) -> None:
        if accounts and earliest is not None:
            SqlLedgerRepository(self._factory).invalidate_cache(
                frozenset(accounts), earliest, instrument_ids=gone
            )


# --------------------------------------------------------------------------- helpers


def _deleted(result: Result[Any]) -> int:
    """Rows affected by a DML statement."""
    return int(cast("CursorResult[Any]", result).rowcount)


def _has_match_decisions(d: PreviewDecisions) -> bool:
    return bool(d.accept_matches or d.dismiss_matches or d.revoke_matches or d.accept_all_matches)


def _match_decisions(plan: MatchPlan | None) -> dict[MatchKey, Literal["accept", "dismiss"]]:
    if plan is None:
        return {}
    out: dict[MatchKey, Literal["accept", "dismiss"]] = {k: "dismiss" for k in plan.dismissed}
    out.update({a.key: "accept" for a in plan.accepted})
    return out


def _pair_key(a: PairSide, b: PairSide) -> tuple[Any, Any]:
    def norm(side: PairSide) -> Any:
        return side if isinstance(side, int) else (side.sheet, side.row)

    return (norm(a), norm(b))


def _options(prof: ImportProfile) -> dict[str, Any]:
    """The profile options a batch needs after the profile row may have changed."""
    opts: dict[str, Any] = {"kind": prof.kind, "order": prof.table.order}
    if prof.transfers is not None:
        opts["pair_by"] = prof.transfers.pair_by
        opts["max_days"] = prof.transfers.max_days
        opts["tolerance"] = str(prof.transfers.amount_tolerance_pct)
    if prof.positions is not None:
        opts["complete"] = prof.positions.complete
        opts["store_prices"] = prof.positions.prices == "store"
    elif prof.kind == "positions":
        opts["complete"] = False
        opts["store_prices"] = True
    if prof.prices is not None:
        opts["on_conflict"] = prof.prices.on_conflict
    return opts


def derive_state(state: BatchState, asm: Assembly, items: Sequence[Item]) -> None:
    """What the assembly found that is kept in the state of the batch."""
    state.category_fp = category_fingerprint(items)
    earlier = [w for w in asm.warnings if w.code == "W_ROW_EDITED_EARLIER"]
    others = [w for w in asm.warnings if w.code != "W_ROW_EDITED_EARLIER" and w.ref.sheet > 0]
    state.row_warnings = [
        [w.ref.sheet, w.ref.row, w.code, w.field] for w in (*earlier, *others)[:MAX_ROW_WARNINGS]
    ]


def _not_ready_reason(asm: Assembly) -> str:
    if asm.counts.get("error", 0) or asm.broken:
        return "errors"
    if asm.unresolved_accounts:
        return "accounts"
    if asm.unresolved_instruments:
        return "instruments"
    if asm.possible.undecided:
        return "possible_duplicates"
    if asm.needs_ack:
        return "dedupe"
    if asm.opening_refused:
        return "opening"
    if asm.over_limit:
        return "snapshot_lines"
    return "empty"


_SETTLED_TYPES: Final = frozenset({MovementType.BUY, MovementType.SELL})


def _settled_cash(session: Session, items: Sequence[Item], plan: Any) -> list[SettledCash]:
    """Per account, the new buys and sells whose cash its settlement account pays and whose bank
    charge is not decided in this preview yet (6.6.3): an accepted charge is no longer counted."""
    decided = {
        a.key.first for a in (plan.accepted if plan is not None else ()) if a.key.kind == "charge"
    }
    days: dict[int, list[date]] = {}
    for it in items:
        parsed = it.parsed
        if (
            it.status == "ok"
            and it.ref not in decided
            and it.account_id is not None
            and isinstance(parsed, ParsedMovement)
            and parsed.type in _SETTLED_TYPES
        ):
            days.setdefault(it.account_id, []).append(parsed.trade_date)
    if not days:
        return []
    out: list[SettledCash] = []
    for account_id, settlement in session.execute(
        select(m.Account.id, NotNullable(m.Account.settlement_account_id))
        .where(m.Account.id.in_(sorted(days)), m.Account.settlement_account_id.is_not(None))
        .order_by(m.Account.id)
    ):
        dates = days[account_id]
        out.append(SettledCash(account_id, settlement, len(dates), min(dates), max(dates)))
    return out


def _build_preview(
    session: Session,
    batch: m.ImportBatch,
    state: BatchState,
    asm: Assembly,
    reconciliation: PreviewReconciliation | None,
) -> ImportPreview:
    errors = [
        RowIssue(it.ref, it.error[0], it.error[1], "error")
        for it in asm.items
        if it.status == "error" and it.error is not None
    ]
    errors = [
        RowIssue(_NOREF, str(code), field, "error") for code, field in state.batch_errors
    ] + errors
    warnings = [
        RowIssue(SourceRef(int(s), int(r), None), str(code), field, "warning")
        for s, r, code, field in state.warnings
    ]
    everything = errors + asm.derived_errors + warnings + asm.warnings
    issues = everything[:MAX_ISSUES]
    omitted = len(everything) - len(issues) + state.warnings_omitted
    texts: dict[str, None] = {}
    for it in asm.items:
        if it.type_text and it.error is not None and it.error[0] == "E_UNKNOWN_TYPE":
            texts.setdefault(it.type_text, None)
    mapping: list[tuple[str, MovementType | Any]] = [
        (text, "ignore" if kind == "ignore" else MovementType(kind))
        for text, kind in state.type_mapping
    ]
    totals, categorizable, uncategorized = summarize(asm.items)
    plan: MatchPlan | None = asm.matches
    groups: GroupPlan = asm.groups or GroupPlan()
    return ImportPreview(
        batch_id=batch.id,
        kind=batch.kind.value,
        counts=dict(asm.counts),
        issues=issues,
        issues_omitted=omitted,
        unknown_type_texts=list(texts),
        unresolved_accounts=list(asm.unresolved_accounts),
        unresolved_instruments=list(asm.unresolved_instruments),
        unresolved_currencies=list(asm.unresolved_currencies),
        transfer_proposals=list(asm.proposals),
        reconciliation=reconciliation,
        totals=dict(asm.totals),
        type_mapping=mapping,
        dedupe_ratio=asm.ratio,
        category_totals=totals,
        price_counts=None if asm.price_counts is None else dict(asm.price_counts),
        can_commit=asm.can_commit,
        ambiguous_transfers=list(asm.ambiguous),
        accepted_transfer_pairs=list(asm.accepted),
        needs_dedupe_ack=asm.needs_ack,
        flagged_prices=asm.flagged,
        profile_id=batch.profile_id,
        file_sha256=batch.file_sha256,
        categorizable=categorizable,
        uncategorized=uncategorized,
        openings_movable=len(asm.opening_movable),
        openings_moved=len(asm.opening_moves),
        internal_matches=[] if plan is None else list(plan.proposals),
        ambiguous_matches=[] if plan is None else list(plan.ambiguous),
        match_decisions=_match_decisions(plan),
        match_truncated=plan is not None and plan.truncated,
        decided_matches=[] if plan is None else list(plan.decided),
        group_proposals=list(groups.proposals),
        group_ambiguous=list(groups.ambiguous),
        group_accepted=[a.group for a in groups.accepted],
        group_dismissed=[g.key for g in groups.dismissed],
        groups_truncated=groups.truncated,
        transfer_legs_without_value=groups.without_value,
        possible_duplicates=possible_shown(session, asm.possible),
        possible_undecided=asm.possible.undecided,
        same_known=len(asm.possible.known),
    )


def _check_new_instrument(session: Session, new: NewInstrument) -> None:
    """Validate a ``NewInstrument`` like the ``instrument`` constraints do (field in the detail)."""
    name = clean_text(new.name, _MAX_NAME)
    if name is None or name.truncated:
        raise ImportError_("E_RANGE", "name")
    if new.isin is not None and not (ISIN_RE.fullmatch(new.isin) and isin_check_digit_ok(new.isin)):
        raise ImportError_("E_ISIN", "isin")
    if new.ticker is not None and not TICKER_RE.fullmatch(new.ticker):
        raise ImportError_("E_RANGE", "ticker")
    if new.other_code is not None and not 1 <= len(new.other_code) <= 20:
        raise ImportError_("E_RANGE", "other_code")
    if not CURRENCY_RE.fullmatch(new.currency):
        raise ImportError_("E_CURRENCY", "currency")
    if new.kind not in _KINDS:
        raise ImportError_("E_RANGE", "kind")
    if new.asset_class not in _ASSET_CLASSES:
        raise ImportError_("E_RANGE", "asset_class")
    if not (new.isin or new.ticker or new.other_code) and new.kind != "other":
        raise ImportError_("E_REQUIRED", "isin")
    if (
        new.isin is not None
        and session.execute(select(m.Instrument.id).where(m.Instrument.isin == new.isin)).first()
    ):
        raise ImportError_("E_INSTRUMENT_EXISTS", "isin")
    if (
        new.ticker is not None
        and session.execute(
            select(m.Instrument.id).where(m.Instrument.ticker == new.ticker)
        ).first()
    ):
        raise ImportError_("E_INSTRUMENT_EXISTS", "ticker")


def _accounts_of_instruments(session: Session, instruments: dict[int, date]) -> dict[int, date]:
    """Accounts that hold each instrument, with the first date its prices changed."""
    out: dict[int, date] = {}
    for ins_id, day in instruments.items():
        for account_id in session.scalars(
            select(m.Movement.account_id).where(m.Movement.instrument_id == ins_id).distinct()
        ):
            if account_id not in out or day < out[account_id]:
                out[account_id] = day
    return out


# --------------------------------------------------------------------------- the writer


@dataclass(slots=True)
class _Result:
    batch_id: int
    movements: int = 0
    positions: int = 0
    prices: int = 0
    created_instruments: int = 0
    paired_transfers: int = 0
    cash_snapshots: int = 0
    matches_applied: int = 0
    matches_dismissed: int = 0
    groups_applied: int = 0
    groups_dismissed: int = 0
    earliest_date: date | None = None
    moved_openings: list[dict[str, Any]] = field(default_factory=list)  # to restore on rollback


class _Writer:
    """Writes an assembled, ready batch inside the commit transaction."""

    def __init__(
        self,
        session: Session,
        batch: m.ImportBatch,
        state: BatchState,
        asm: Assembly,
        matches: MatchService,
        actor: Actor,
        edited_rows: frozenset[tuple[int, int]] = frozenset(),
    ) -> None:
        self.edited_rows = edited_rows
        self.s = session
        self.batch = batch
        self.state = state
        self.asm = asm
        self.matches = matches
        self.actor = actor
        self._touched: dict[int, date] = {}
        self.result = _Result(batch.id)
        self._new_ids: dict[str, int] = {}
        self._accounts: set[int] = set()
        self._price_days: dict[int, date] = {}

    def write(self) -> _Result:
        self._instruments()
        self._aliases()
        self.result.moved_openings = detach_openings(self.s, self.asm.opening_moves)
        ids = self._movements()
        self._pairs(ids)
        self._internal_matches(ids)
        self._groups(ids)
        self._positions()
        self._cash_snapshots()
        self._prices()
        return self.result

    def cache_accounts(self) -> set[int]:
        out = set(self._accounts)
        out |= set(self._touched)  # stored movements changed by the matches of 6.6
        for day in self._touched.values():
            self._note_date(day)
        if self._price_days:
            first = min(self._price_days.values())
            held = _accounts_of_instruments(self.s, self._price_days)
            out |= set(held)
            self._note_date(first)
        return out

    def _note_date(self, day: date) -> None:
        current = self.result.earliest_date
        if current is None or day < current:
            self.result.earliest_date = day

    # ------------------------------------------------------------------ instruments, aliases

    def _used_new(self) -> dict[str, InstrumentDecision]:
        wanted: dict[str, InstrumentDecision] = {}
        for it in self.asm.items:
            if it.status != "ok" or not it.new_instrument:
                continue
            row = it.parsed
            key = getattr(row, "instrument", None)
            if isinstance(key, InstrumentKey):
                ident = identity_text(key)
                decision = self.state.instruments.get(ident)
                if decision is not None and decision.new is not None:
                    wanted[ident] = decision
        return wanted

    def _instruments(self) -> None:
        for ident, decision in self._used_new().items():
            new = decision.new
            if new is None:  # pragma: no cover - filtered by _used_new
                continue
            obj = m.Instrument(
                isin=new.isin,
                ticker=new.ticker,
                other_code=new.other_code,
                name=new.name,
                kind=new.kind,
                asset_class=new.asset_class,
                currency=new.currency,
            )
            self.s.add(obj)
            try:
                self.s.flush()
            except IntegrityError:
                raise ImportError_("E_INSTRUMENT_EXISTS") from None
            self._new_ids[ident] = obj.id
            self.result.created_instruments += 1

    def _aliases(self) -> None:
        """Remember the answers as ``account_alias`` / ``instrument_alias`` of the profile."""
        pid = self.batch.profile_id
        have_acc = set(
            self.s.scalars(select(m.AccountAlias.alias).where(m.AccountAlias.profile_id == pid))
        )
        for ref, account_id in self.state.accounts.items():
            alias = normalize_text(ref)[:ALIAS_MAX]
            if alias and alias not in have_acc and self._used_ref(ref):
                self.s.add(m.AccountAlias(account_id=account_id, alias=alias, profile_id=pid))
                have_acc.add(alias)
        have_ins = set(
            self.s.scalars(
                select(m.InstrumentAlias.alias).where(m.InstrumentAlias.profile_id == pid)
            )
        )
        for ident, decision in self.state.instruments.items():
            if decision.discard:
                continue
            target = decision.instrument_id if decision.new is None else self._new_ids.get(ident)
            if target is None:
                continue
            texts = alias_texts(decision.key)
            if texts and texts[0] not in have_ins:
                self.s.add(m.InstrumentAlias(instrument_id=target, alias=texts[0], profile_id=pid))
                have_ins.add(texts[0])
        self.s.flush()

    def _used_ref(self, ref: str) -> bool:
        return any(
            getattr(it.parsed, "account_ref", None) == ref
            for it in self.asm.items
            if it.status in ("ok", "duplicate")
        )

    # ------------------------------------------------------------------ movements

    def _instrument_id(self, it: Item) -> int | None:
        if it.instrument_id is not None:
            return it.instrument_id
        key = getattr(it.parsed, "instrument", None)
        if it.new_instrument and isinstance(key, InstrumentKey):
            return self._new_ids.get(identity_text(key))
        return None

    def _movements(self) -> dict[tuple[int, int], int]:
        rows = [
            it
            for it in self.asm.items
            if it.status == "ok" and self.batch.kind.value in ("transactions", "cash")
        ]
        order = str(self.state.opts.get("order", "unknown"))
        # Inserted in the order of the file, so the ids of a batch give its row order back
        # (SPEC 6.8.4); ``seq`` is the chronological order.
        sequence = {
            it.key: seq for seq, it in enumerate(chronological(rows, order, lambda it: it.sheet))
        }
        ids: dict[tuple[int, int], int] = {}
        by_slot: dict[tuple[int, str], tuple[int, int]] = {}
        values: list[dict[str, Any]] = []
        for it in rows:
            row = it.parsed
            if row is None or isinstance(row, ParsedPosition | ParsedPrice):  # pragma: no cover
                continue
            values.append(
                {
                    "account_id": it.account_id,
                    "instrument_id": self._instrument_id(it),
                    "type": it.converted_type or row.type,  # an accepted transfer leg (6.6.3)
                    "trade_date": row.trade_date,
                    "value_date": row.value_date,
                    "seq": sequence[it.key],
                    "units": row.units if isinstance(row, ParsedMovement) else None,
                    "price": row.price if isinstance(row, ParsedMovement) else None,
                    "amount": row.amount,
                    "currency": it.currency,
                    "amount_base": row.amount_base if isinstance(row, ParsedMovement) else None,
                    "transfer_value": (
                        row.transfer_value if isinstance(row, ParsedMovement) else None
                    ),
                    "cash_account_id": None,
                    "fee": row.fee if isinstance(row, ParsedMovement) else None,
                    "tax": row.tax if isinstance(row, ParsedMovement) else None,
                    "cost_override": None,
                    "description": row.description,
                    "counterparty": row.counterparty,
                    "external_id": row.external_id,
                    "dedupe_key": it.final_key,
                    "transfer_peer_id": None,
                    "import_batch_id": self.batch.id,
                    "origin": MovementOrigin.PROFILE,
                    "split_from": row.split_from if isinstance(row, ParsedMovement) else None,
                    "split_to": row.split_to if isinstance(row, ParsedMovement) else None,
                    "category_id": None if it.category is None else it.category.category_id,
                    "category_source": (
                        None
                        if it.category is None or it.category.source is None
                        else m.CategorySource(it.category.source)
                    ),
                    "category_rule_id": None if it.category is None else it.category.rule_id,
                    "edited_row": it.key in self.edited_rows,
                }
            )
            by_slot[(int(it.account_id or 0), it.final_key or "")] = it.key
            self._accounts.add(int(it.account_id or 0))
            self._note_date(row.trade_date)
        for start in range(0, len(values), _INSERT_CHUNK):
            chunk = values[start : start + _INSERT_CHUNK]
            returned = self.s.execute(
                insert(m.Movement).returning(
                    m.Movement.id, m.Movement.account_id, NotNullable(m.Movement.dedupe_key)
                ),
                chunk,
            )
            for new_id, account_id, key in returned:
                ids[by_slot[(account_id, key)]] = new_id
        self.result.movements = len(values)
        return ids

    def _pairs(self, ids: dict[tuple[int, int], int]) -> None:
        def resolve(side: PairSide) -> int | None:
            if isinstance(side, int):
                return side
            return ids.get((side.sheet, side.row))

        for a, b in self.asm.accepted:
            first, second = resolve(a), resolve(b)
            if first is None or second is None:
                continue
            free = self.s.scalars(
                select(m.Movement.id).where(
                    m.Movement.id.in_([first, second]), m.Movement.transfer_peer_id.is_(None)
                )
            ).all()
            if len(free) != 2:
                continue
            self.s.execute(
                update(m.Movement).where(m.Movement.id == first).values(transfer_peer_id=second)
            )
            self.s.execute(
                update(m.Movement).where(m.Movement.id == second).values(transfer_peer_id=first)
            )
            self.result.paired_transfers += 1

    # ------------------------------------------------------------------ securities groups

    def _groups(self, ids: dict[tuple[int, int], int]) -> None:
        """The accepted and dismissed securities pairs and groups (SPEC 6.8.8 steps 2 to 4)."""
        plan: GroupPlan | None = self.asm.groups
        if plan is None or not (plan.accepted or plan.dismissed):
            return

        def movement_of(ref: object) -> int:
            if isinstance(ref, SourceRef):
                return ids[(ref.sheet, ref.row)]
            return int(cast("int", ref))

        def exists(ref: object) -> bool:
            return not isinstance(ref, SourceRef) or (ref.sheet, ref.row) in ids

        for accepted in plan.accepted:
            group = accepted.group
            refs = (group.key.single, *group.key.many)
            for ref in refs:
                if not isinstance(ref, SourceRef):  # a stored leg: its account is recomputed
                    leg = plan.legs[ref]
                    self._touch(leg.account_id, leg.trade_date)
            if len(group.key.many) == 1:  # a pair is written as today
                first, second = movement_of(refs[0]), movement_of(refs[1])
                for mine, other in ((first, second), (second, first)):
                    self.s.execute(
                        update(m.Movement)
                        .where(m.Movement.id == mine)
                        .values(transfer_peer_id=other)
                    )
                self.result.paired_transfers += 1
                continue
            record_group(
                self.s,
                group,
                movement_of=movement_of,
                sources=dict(zip(refs, accepted.sources, strict=True)),
                batch_id=self.batch.id,
                origin="import",
                actor=self.actor,
            )
            self.result.groups_applied += 1
        for group in plan.dismissed:
            if all(exists(r) for r in (group.key.single, *group.key.many)) and (
                record_group_dismissal(
                    self.s,
                    group,
                    movement_of=movement_of,
                    batch_id=self.batch.id,
                    origin="import",
                    actor=self.actor,
                )
            ):
                self.result.groups_dismissed += 1

    def _touch(self, account_id: int, day: date) -> None:
        if account_id not in self._touched or day < self._touched[account_id]:
            self._touched[account_id] = day

    # ------------------------------------------------------------------ internal matches

    def _file_rows(self) -> dict[SourceRef, FileRowInfo]:
        """The rows of the file that take part in a pair, as they would be without the match.
        An absorbed line keeps the slot it would have had in the chronological order."""
        order = str(self.state.opts.get("order", "unknown"))
        cash = [
            it
            for it in self.asm.items
            if (it.status == "ok" or it.absorbed) and isinstance(it.parsed, ParsedCashLine)
        ]
        out: dict[SourceRef, FileRowInfo] = {}
        written = 0
        for it in chronological(cash, order, lambda x: x.sheet):
            out[it.ref] = file_info(it, written)
            if not it.absorbed:
                written += 1
        return out

    def _internal_matches(self, ids: dict[tuple[int, int], int]) -> None:
        plan: MatchPlan | None = self.asm.matches
        if plan is None or not (plan.accepted or plan.dismissed):
            return
        written = {SourceRef(sheet, row, None): new for (sheet, row), new in ids.items()}
        rows = self._file_rows()
        for pair in plan.accepted:
            self.matches.apply_in(
                self.s, pair.key, batch_id=self.batch.id, written=written, actor=self.actor,
                file_rows=rows, touched=self._touched, expected_action=pair.action,
            )  # fmt: skip
            self.result.matches_applied += 1
        for key in plan.dismissed:
            if self.matches.dismiss_in(
                self.s, key, batch_id=self.batch.id, written=written, actor=self.actor
            ):
                self.result.matches_dismissed += 1

    # ------------------------------------------------------------------ positions

    def _positions(self) -> None:
        if self.batch.kind is not BatchKind.POSITIONS:
            return
        groups: dict[tuple[int, date], list[Item]] = {}
        for it in self.asm.items:
            row = it.parsed
            if it.status == "ok" and row is not None and hasattr(row, "as_of"):
                groups.setdefault((int(it.account_id or 0), row.as_of), []).append(it)
        complete = bool(self.state.opts.get("complete", False))
        for (account_id, as_of), members in sorted(groups.items()):
            snapshot = m.PositionSnapshot(
                account_id=account_id,
                as_of=as_of,
                complete=complete,
                import_batch_id=self.batch.id,
            )
            self.s.add(snapshot)
            self.s.flush()
            lines = []
            for it in members:
                row = it.parsed
                lines.append(
                    {
                        "snapshot_id": snapshot.id,
                        "instrument_id": self._instrument_id(it)
                        if getattr(row, "instrument", None) is not None
                        else None,
                        "units": getattr(row, "units", None),
                        "price": getattr(row, "price", None),
                        "price_date": getattr(row, "price_date", None),
                        "value": getattr(row, "value", None),
                        "cost": getattr(row, "cost", None),
                        "currency": it.currency,
                    }
                )
            self.s.execute(insert(m.DeclaredPosition), lines)
            self.result.positions += len(lines)

    def _cash_snapshots(self) -> None:
        """The last balance of a cash statement is stored as a snapshot (SPEC 5.7)."""
        if self.batch.kind is not BatchKind.CASH or not self.asm.cash_balances:
            return
        self.result.cash_snapshots = store_cash_snapshots(
            self.s,
            self.batch.id,
            [(b.account_id, b.currency, b.as_of, b.balance) for b in self.asm.cash_balances],
        )

    # ------------------------------------------------------------------ prices

    def _prices(self) -> None:
        keep = str(self.state.opts.get("on_conflict", "replace")) == "keep"
        for plan in sorted(self.asm.prices, key=lambda p: (p.instrument_id, p.on)):
            if plan.outcome == "kept":
                continue
            instrument = self.s.get(m.Instrument, plan.instrument_id)
            if instrument is None:  # pragma: no cover - checked by the assembly
                continue
            written = write_price(
                self.s,
                instrument,
                plan.on,
                plan.price,
                source=PriceSourceKind.IMPORT,
                import_batch_id=self.batch.id,
                fill_only=keep and self.batch.kind is BatchKind.PRICES,
            )
            if written.outcome in (WriteOutcome.NEW, WriteOutcome.REPLACED):
                self.result.prices += 1
                first = self._price_days.get(plan.instrument_id)
                if first is None or plan.on < first:
                    self._price_days[plan.instrument_id] = plan.on


__all__ = ["Importer", "Sandbox"]
