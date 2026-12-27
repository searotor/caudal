"""Portfolio Performance importer: preview, commit, discard and rollback (SPEC 6.1, 8.2).

The XML is read by the sandboxed child process (``ReaderSandbox``), flattened into tables
(``reader.py``), validated (``model.py``) and stored as ``import_row`` rows of an ``import_batch``
(source ``portfolio_performance``, status ``preview``). ``commit`` rebuilds the document from those
rows, applies the user's ``PpMapping`` and writes everything in one transaction. Logs carry codes
and counts only. The original file is never kept, only its SHA-256.

HTTP: ``POST /import/pp/upload`` arrives in phase 5; its body limit is ``MAX_UPLOAD_BYTES``.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Final, Protocol, cast

from sqlalchemy import CursorResult, NotNullable, delete, insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.core.types import Actor
from app.db import models as m
from app.db.audit import AuditAction, acting_as, write_audit
from app.db.models import (
    AccountType,
    BatchKind,
    BatchSource,
    BatchStatus,
    MovementOrigin,
    PriceSourceKind,
    RowStatus,
)
from app.db.repository import SqlLedgerRepository
from app.db.types import utc_now_text
from app.imports.matches import MatchService
from app.imports.pp.format import (
    MAX_UPLOAD_BYTES,
    MAX_XML_DEPTH,
    MAX_XML_ELEMENTS,
)
from app.imports.pp.mapping import Draft, Mapped, map_document
from app.imports.pp.model import (
    PpAccount,
    PpDocument,
    PpSecurity,
    PpTx,
    document_from_workbook,
)
from app.imports.pp.reader import (
    SHEET_ACCOUNTS,
    SHEET_META,
    SHEET_PRICES,
    SHEET_SECURITIES,
    SHEET_TRANSACTIONS,
)
from app.imports.pp.types import (
    PpAccountRef,
    PpDeliveryLine,
    PpMapping,
    PpPreview,
    PpReview,
    PpSecurityRef,
)
from app.imports.readers.sniff import sniff
from app.imports.tmpfiles import TmpFiles
from app.imports.types import (
    FileLimitExceeded,
    FileOptions,
    FileType,
    ImportError_,
    ImportResult,
    Limits,
    NewInstitution,
    NewInstrument,
    RowIssue,
    SourceRef,
    TmpFile,
    UnsupportedFile,
    Workbook,
)
from app.logging import log_event
from app.prices.settings import base_currency, local_today_factory, require_admin
from app.prices.store import WriteOutcome, rollback_batch_prices, write_price

_log = logging.getLogger("caudal.imports")
_CONFLICT_CODE = "E_NAME_CONFLICT"

HEAD_BYTES: Final = 8192
FILE_NAME: Final = "portfolio-performance.xml"  # the uploaded name is never stored
PP_LIMITS: Final = Limits(
    max_bytes=MAX_UPLOAD_BYTES,
    max_rows=MAX_XML_ELEMENTS,
    max_xml_elements=MAX_XML_ELEMENTS,
    max_xml_depth=MAX_XML_DEPTH,
)
MAX_ISSUES: Final = 500
_MIN_PRICE_DATE: Final = date(1900, 1, 1)
_PORTFOLIO_TYPES: Final = frozenset(
    {
        AccountType.BROKERAGE,
        AccountType.FUND_ACCOUNT,
        AccountType.PENSION_PLAN,
        AccountType.MANAGED_PORTFOLIO,
    }
)
_LIQUID_TYPES: Final = frozenset({AccountType.CURRENT, AccountType.SAVINGS})


class Sandbox(Protocol):
    def run(
        self, tmp_path: TmpFile, file_type: FileType, options: FileOptions, limits: Limits
    ) -> Workbook: ...


# --------------------------------------------------------------------------- row payloads


def _enc(value: object) -> Any:
    if value is None or isinstance(value, str | bool | int):
        return value
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    raise TypeError("payload value")


def _dec(value: Any) -> Decimal:
    return Decimal(str(value))


def _tx_payload(tx: PpTx) -> dict[str, Any]:
    return {
        "key": tx.key,
        "owner": tx.owner,
        "type": tx.type,
        "when": _enc(tx.when),
        "currency": tx.currency,
        "amount": _enc(tx.amount),
        "security": tx.security,
        "shares": _enc(tx.shares),
        "cross": tx.cross,
        "peer": tx.peer,
        "fee": _enc(tx.fee),
        "tax": _enc(tx.tax),
        "gross_currency": tx.gross_currency,
        "gross_amount": _enc(tx.gross_amount),
        "rate": _enc(tx.rate),
        "uuid": tx.uuid,
    }


def _tx_from_payload(number: int, p: Mapping[str, Any]) -> PpTx:
    def opt(name: str) -> Decimal | None:
        return None if p[name] is None else _dec(p[name])

    return PpTx(
        number=number,
        key=p["key"],
        owner=p["owner"],
        type=p["type"],
        when=datetime.fromisoformat(p["when"]),
        currency=p["currency"],
        amount=_dec(p["amount"]),
        security=p["security"],
        shares=_dec(p["shares"]),
        cross=p["cross"],
        peer=p["peer"],
        fee=_dec(p["fee"]),
        tax=_dec(p["tax"]),
        gross_currency=p["gross_currency"],
        gross_amount=opt("gross_amount"),
        rate=opt("rate"),
        uuid=p["uuid"],
    )


def _rows_for(doc: PpDocument, issues: Mapping[int, RowIssue]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    def put(
        sheet: int, number: int, payload: Mapping[str, Any], issue: RowIssue | None = None
    ) -> None:
        rows.append(
            {
                "sheet_index": sheet,
                "row_number": number,
                "status": RowStatus.ERROR if issue else RowStatus.OK,
                "payload": json.dumps(payload, separators=(",", ":")),
                "error_code": issue.code if issue else None,
                "error_field": issue.field if issue else None,
            }
        )

    put(
        SHEET_META,
        1,
        {"version": doc.version, "base_currency": doc.base_currency, "ignored": doc.ignored},
    )
    for n, a in enumerate(doc.accounts, 1):
        put(
            SHEET_ACCOUNTS,
            n,
            {
                "key": a.key,
                "kind": a.kind,
                "name": a.name,
                "currency": a.currency,
                "reference": a.reference,
                "retired": a.retired,
            },
        )
    for n, s in enumerate(doc.securities, 1):
        put(
            SHEET_SECURITIES,
            n,
            {
                "key": s.key,
                "name": s.name,
                "isin": s.isin,
                "ticker": s.ticker,
                "currency": s.currency,
                "retired": s.retired,
                "price_count": s.price_count,
            },
        )
    for n, (key, series) in enumerate(sorted(doc.prices.items()), 1):
        put(
            SHEET_PRICES,
            n,
            {"security": key, "prices": [[d.isoformat(), format(p, "f")] for d, p in series]},
        )
    for tx in doc.txs:
        put(SHEET_TRANSACTIONS, tx.number, _tx_payload(tx), issues.get(tx.number))
    return rows


def _document_from_rows(rows: Sequence[Any]) -> PpDocument:
    meta: dict[str, Any] = {}
    accounts: list[PpAccount] = []
    securities: list[PpSecurity] = []
    prices: dict[str, list[tuple[date, Decimal]]] = {}
    txs: list[PpTx] = []
    for sheet, number, payload in rows:
        p = json.loads(payload)
        if sheet == SHEET_META:
            meta = p
        elif sheet == SHEET_ACCOUNTS:
            accounts.append(
                PpAccount(
                    p["key"], p["kind"], p["name"], p["currency"], p["reference"], p["retired"]
                )
            )
        elif sheet == SHEET_SECURITIES:
            securities.append(
                PpSecurity(
                    p["key"],
                    p["name"],
                    p["isin"],
                    p["ticker"],
                    p["currency"],
                    p["retired"],
                    p["price_count"],
                )
            )
        elif sheet == SHEET_PRICES:
            prices[p["security"]] = [(date.fromisoformat(d), _dec(v)) for d, v in p["prices"]]
        elif sheet == SHEET_TRANSACTIONS:
            txs.append(_tx_from_payload(number, p))
    return PpDocument(
        meta["version"], meta["base_currency"], meta["ignored"], accounts, securities, prices, txs
    )


def _actor_text(actor: Actor) -> str:
    return f"{actor.kind}:{actor.id}" if actor.id else actor.kind


def _display_name(name: str, fallback: str) -> str:
    return name or fallback


def _is_isin(text: str | None) -> bool:
    return text is not None and len(text) == 12 and text.isalnum() and text.upper() == text


def _is_ticker(text: str | None) -> bool:
    if text is None or not 1 <= len(text) <= 20:
        return False
    return all(c.isascii() and (c.isalnum() or c in ".^=-") and c.upper() == c for c in text)


def _refs(doc: PpDocument) -> tuple[list[PpAccountRef], list[PpSecurityRef]]:
    accounts = [
        PpAccountRef(
            a.key,
            a.kind,
            _display_name(a.name, a.key.replace(":", " ").title()),
            a.currency,
            a.reference,
        )
        for a in doc.accounts
    ]
    securities = [
        PpSecurityRef(
            s.key,
            _display_name(s.name, s.isin or s.ticker or s.key.replace(":", " ").title()),
            s.isin if _is_isin(s.isin) else None,
            s.ticker if _is_ticker(s.ticker) else None,
            s.currency,
            len(doc.prices.get(s.key, ())),
        )
        for s in doc.securities
    ]
    return accounts, securities


@dataclass(frozen=True)
class _Plan:
    doc: PpDocument
    mapped: Mapped


# --------------------------------------------------------------------------- importer


class PortfolioPerformanceImporter:
    def __init__(
        self,
        factory: sessionmaker[Session],
        tmp: TmpFiles,
        sandbox: Sandbox,
        *,
        today: Callable[[], date] | None = None,
        limits: Limits = PP_LIMITS,
    ) -> None:
        self._factory = factory
        self._tmp = tmp
        self._sandbox = sandbox
        self._today = today or local_today_factory(factory)
        self._limits = limits

    # ------------------------------------------------------------------ preview

    def preview(self, tmp: TmpFile, actor: Actor) -> PpPreview:
        """Read ``tmp`` and store the preview. Always deletes the temporary file."""
        try:
            require_admin(actor)
            return self._preview(tmp, actor)
        except ImportError_ as exc:
            log_event(_log, logging.WARNING, "import.pp_preview_failed", error=exc.code)
            raise
        finally:
            self._tmp.delete(tmp)

    def _preview(self, tmp: TmpFile, actor: Actor) -> PpPreview:
        if tmp.size > self._limits.max_bytes:
            raise FileLimitExceeded("E_FILE_LIMIT", "bytes")
        with self._tmp.path(tmp).open("rb") as handle:
            head = handle.read(HEAD_BYTES)
        if head.startswith(b"PORTFOLIO"):
            raise UnsupportedFile("E_PP_FORMAT", "encrypted")
        try:
            detected = sniff(head)
        except UnsupportedFile:
            raise UnsupportedFile("E_PP_FORMAT", "not_pp") from None
        if detected is not FileType.PP_XML:
            raise UnsupportedFile("E_PP_FORMAT", "not_pp")
        workbook = self._sandbox.run(tmp, FileType.PP_XML, FileOptions(), self._limits)
        doc = document_from_workbook(workbook)
        mapped = map_document(doc)
        issues = self._issues(mapped)
        by_number = {i.ref.row: i for i in issues if i.ref.sheet == SHEET_TRANSACTIONS}
        rows = _rows_for(doc, by_number)
        accounts, securities = _refs(doc)
        counts = dict(mapped.counts)
        counts["error"] = len(issues)
        with acting_as(actor), self._factory.begin() as session:
            batch = m.ImportBatch(
                source=BatchSource.PORTFOLIO_PERFORMANCE,
                kind=BatchKind.PORTFOLIO,
                file_sha256=tmp.sha256,
                file_name=FILE_NAME,
                file_size=tmp.size,
                status=BatchStatus.PREVIEW,
                counts=json.dumps(counts, separators=(",", ":")),
                created_by=_actor_text(actor),
            )
            session.add(batch)
            session.flush()
            batch_id = batch.id
            for start in range(0, len(rows), 5000):
                chunk = rows[start : start + 5000]
                session.execute(insert(m.ImportRow), [{**r, "batch_id": batch_id} for r in chunk])
        log_event(
            _log,
            logging.INFO,
            "import.pp_preview",
            batch_id=batch_id,
            version=doc.version,
            movements=len(mapped.drafts),
            errors=len(issues),
        )
        return PpPreview(
            batch_id=batch_id,
            format_version=doc.version,
            accounts=accounts,
            securities=securities,
            counts=counts,
            deliveries=[SourceRef(SHEET_TRANSACTIONS, n) for n in mapped.deliveries],
            issues=issues[:MAX_ISSUES],
            can_commit=not issues,
        )

    @staticmethod
    def _issues(mapped: Mapped) -> list[RowIssue]:
        first: dict[SourceRef, RowIssue] = {}
        for issue in mapped.issues:  # one issue per row is enough for the stored row status
            first.setdefault(issue.ref, issue)
        return sorted(first.values(), key=lambda i: (i.ref.sheet, i.ref.row))

    def review(self, batch_id: int, actor: Actor) -> PpReview:
        """The preview of an uncommitted batch, rebuilt from its stored rows."""
        require_admin(actor)
        with self._factory() as session:
            batch = self._batch(session, batch_id, BatchStatus.PREVIEW)
            counts: dict[str, int] = json.loads(batch.counts)
            sha256 = batch.file_sha256
            doc = _document_from_rows(self._stored_rows(session, batch_id))
        mapped = map_document(doc)
        issues = self._issues(mapped)
        accounts, securities = _refs(doc)
        names = {s.pp_key: s.name for s in securities}
        by_number = {tx.number: tx for tx in doc.txs}
        lines = []
        for number in mapped.deliveries:
            tx = by_number[number]
            lines.append(
                PpDeliveryLine(
                    ref=SourceRef(SHEET_TRANSACTIONS, number),
                    inbound=tx.type == "DELIVERY_INBOUND",
                    day=tx.when.date(),
                    security_name=names.get(tx.security or "", ""),
                    units=tx.shares,
                )
            )
        return PpReview(
            preview=PpPreview(
                batch_id=batch_id,
                format_version=doc.version,
                accounts=accounts,
                securities=securities,
                counts=counts,
                deliveries=[line.ref for line in lines],
                issues=issues[:MAX_ISSUES],
                can_commit=not issues,
            ),
            file_sha256=sha256,
            used_securities=sorted({d.instrument_key for d in mapped.drafts if d.instrument_key}),
            delivery_lines=lines,
        )

    @staticmethod
    def _stored_rows(session: Session, batch_id: int) -> list[tuple[int, int, str]]:
        return [
            (sheet, number, payload or "")
            for sheet, number, payload in session.execute(
                select(m.ImportRow.sheet_index, m.ImportRow.row_number, m.ImportRow.payload)
                .where(m.ImportRow.batch_id == batch_id)
                .order_by(m.ImportRow.sheet_index, m.ImportRow.row_number)
            )
        ]

    # ------------------------------------------------------------------ commit

    @staticmethod
    def _batch(session: Session, batch_id: int, status: BatchStatus) -> m.ImportBatch:
        batch = session.get(m.ImportBatch, batch_id)
        if batch is None or batch.source is not BatchSource.PORTFOLIO_PERFORMANCE:
            raise ImportError_("E_BATCH_NOT_FOUND")
        if batch.status is not status:
            raise ImportError_("E_BATCH_STATE")
        return batch

    def commit(
        self,
        batch_id: int,
        mapping: PpMapping,
        actor: Actor,
        *,
        expected_sha256: str | None = None,
    ) -> ImportResult:
        """Write the batch in one transaction. ``expected_sha256`` binds the confirmation to the
        file the user saw (SPEC 6 step 8)."""
        require_admin(actor)
        try:
            return self._commit(batch_id, mapping, actor, expected_sha256)
        except ImportError_ as exc:
            log_event(_log, logging.WARNING, "import.pp_commit_failed", error=exc.code)
            raise
        except IntegrityError:
            code = _CONFLICT_CODE
            log_event(_log, logging.WARNING, "import.pp_commit_failed", error=code)
            raise ImportError_(code) from None

    def _commit(
        self, batch_id: int, mapping: PpMapping, actor: Actor, expected_sha256: str | None
    ) -> ImportResult:
        with acting_as(actor), self._factory.begin() as session:
            batch = self._batch(session, batch_id, BatchStatus.PREVIEW)
            if expected_sha256 is not None and expected_sha256 != batch.file_sha256:
                raise ImportError_("E_FILE_HASH_MISMATCH")
            stored = self._stored_rows(session, batch_id)
            if any(
                status is RowStatus.ERROR
                for (status,) in session.execute(
                    select(m.ImportRow.status).where(m.ImportRow.batch_id == batch_id)
                )
            ):
                raise ImportError_("E_BATCH_HAS_ERRORS")
            doc = _document_from_rows(stored)
            plan = self._plan(doc, mapping)
            writer = _Writer(
                session, batch, doc, plan.mapped, mapping, base_currency(session), self._today()
            )
            result = writer.write()
            # What the batch created, so that a rollback can remove it if it stays empty.
            batch.state = json.dumps(
                {
                    "accounts": sorted(writer.account_ids.values()),
                    "institutions": sorted(writer.created_institutions),
                },
                separators=(",", ":"),
            )
            batch.status = BatchStatus.COMMITTED
            batch.committed_at = utc_now_text()
            session.execute(delete(m.ImportRow).where(m.ImportRow.batch_id == batch_id))
            write_audit(
                session.connection(),
                AuditAction.IMPORT_COMMIT,
                object_type="import_batch",
                object_id=batch_id,
                detail={
                    "kind": "portfolio",
                    "movements": result.movements,
                    "prices": result.prices,
                    "instruments": result.created_instruments,
                    "pairs": result.paired_transfers,
                },
                actor=actor,
            )
            accounts = result.affected_accounts
            earliest = result.earliest_date
            # New prices change the value of every account that holds the instrument, from the
            # first new price on, not only the accounts of the file's movements.
            price_instruments = frozenset(writer.price_days)
            if writer.price_days:
                first_price = min(writer.price_days.values())
                earliest = first_price if earliest is None else min(earliest, first_price)
        if (accounts or price_instruments) and earliest is not None:
            SqlLedgerRepository(self._factory).invalidate_cache(
                accounts, earliest, instrument_ids=price_instruments
            )
        n_quotes = result.prices  # a plain count
        log_event(
            _log,
            logging.INFO,
            "import.pp_commit",
            batch_id=batch_id,
            movements=result.movements,
            quotes=n_quotes,
        )
        return result

    @staticmethod
    def _plan(doc: PpDocument, mapping: PpMapping) -> _Plan:
        first = map_document(doc)
        for ref in first.deliveries:
            if SourceRef(SHEET_TRANSACTIONS, ref) not in mapping.deliveries:
                raise ImportError_("E_PP_DELIVERY_UNDECIDED", f"tx{ref}")
        choices = {
            ref.row: choice
            for ref, choice in mapping.deliveries.items()
            if ref.sheet == SHEET_TRANSACTIONS
        }
        mapped = map_document(doc, choices)
        if mapped.issues:
            raise ImportError_("E_BATCH_HAS_ERRORS")
        for account in doc.accounts:
            chosen = mapping.accounts.get(account.key)
            if chosen is None:
                raise ImportError_("E_MAPPING_ACCOUNT", account.key)
            try:
                kind = AccountType(chosen.account_type)
            except ValueError:
                raise ImportError_("E_MAPPING_ACCOUNT_TYPE", account.key) from None
            if (account.kind == "portfolio") != (kind in _PORTFOLIO_TYPES) or (
                account.kind == "cash" and kind in _PORTFOLIO_TYPES
            ):
                raise ImportError_("E_MAPPING_ACCOUNT_TYPE", account.key)
            if chosen.holders and sum(chosen.holders.values(), Decimal(0)) != Decimal(100):
                raise ImportError_("E_MAPPING_HOLDERS", account.key)
        used = {d.instrument_key for d in mapped.drafts if d.instrument_key is not None}
        for key in sorted(used):
            if key not in mapping.securities:
                raise ImportError_("E_MAPPING_SECURITY", key)
        return _Plan(doc, mapped)

    # ------------------------------------------------------------------ discard and rollback

    def discard(self, batch_id: int, actor: Actor) -> None:
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            batch = self._batch(session, batch_id, BatchStatus.PREVIEW)
            batch.status = BatchStatus.DISCARDED
            session.execute(delete(m.ImportRow).where(m.ImportRow.batch_id == batch_id))

    def rollback(self, batch_id: int, actor: Actor) -> None:
        """Delete the movements and prices of a committed batch, restoring the prices it replaced.

        Instruments stay. The accounts and institutions the batch created are removed if nothing
        else refers to them, so the same file can be imported again.
        """
        require_admin(actor)
        first: dict[int, date] = {}
        gone: set[int] = set()  # instruments of the deleted movements
        with acting_as(actor), self._factory.begin() as session:
            batch = self._batch(session, batch_id, BatchStatus.COMMITTED)
            for account_id, day, instrument_id in session.execute(
                select(
                    m.Movement.account_id, m.Movement.trade_date, m.Movement.instrument_id
                ).where(m.Movement.import_batch_id == batch_id)
            ):
                if account_id not in first or day < first[account_id]:
                    first[account_id] = day
                if instrument_id is not None:
                    gone.add(instrument_id)
            cash_boxes = session.execute(
                select(NotNullable(m.Movement.cash_account_id), m.Movement.trade_date).where(
                    m.Movement.import_batch_id == batch_id,
                    m.Movement.cash_account_id.is_not(None),
                )
            )
            for account_id, day in cash_boxes:
                if account_id not in first or day < first[account_id]:
                    first[account_id] = day
            # SPEC 6.6.5: an applied match that depends on these movements refuses the revert
            MatchService(self._factory).undo_for_rollback(session, batch_id)
            moved = _deleted(
                session.execute(delete(m.Movement).where(m.Movement.import_batch_id == batch_id))
            )
            rolled = rollback_batch_prices(session, batch_id)
            priced = rolled.deleted
            gone.update(rolled.first_day)  # deleted prices: like new ones, every holder
            dates = list(first.values()) + list(rolled.first_day.values())
            removed_accounts, removed_institutions = _remove_created(session, batch)
            batch.status = BatchStatus.ROLLED_BACK
            write_audit(
                session.connection(),
                AuditAction.IMPORT_ROLLBACK,
                object_type="import_batch",
                object_id=batch_id,
                detail={
                    "movements": moved,
                    "prices": priced,
                    "accounts": removed_accounts,
                    "institutions": removed_institutions,
                },
                actor=actor,
            )
        if dates:
            SqlLedgerRepository(self._factory).invalidate_cache(
                frozenset(first), min(dates), instrument_ids=frozenset(gone)
            )
        n_quotes = priced  # a plain count
        log_event(
            _log,
            logging.INFO,
            "import.pp_rollback",
            batch_id=batch_id,
            movements=moved,
            quotes=n_quotes,
        )


def _deleted(result: Any) -> int:
    return int(cast("CursorResult[Any]", result).rowcount)


def _remove_created(session: Session, batch: m.ImportBatch) -> tuple[int, int]:
    """Delete the accounts and institutions the batch created that are still empty."""
    try:
        state = json.loads(batch.state)
        wanted_accounts = [int(x) for x in state.get("accounts", [])]
        wanted_institutions = [int(x) for x in state.get("institutions", [])]
    except (ValueError, TypeError, AttributeError):
        return 0, 0
    removed_accounts = 0
    pending = set(wanted_accounts)
    progress = True
    while pending and progress:  # a portfolio refers to its cash account: it goes first
        progress = False
        for account_id in sorted(pending):
            if _account_in_use(session, account_id):
                continue
            session.execute(delete(m.Account).where(m.Account.id == account_id))
            pending.discard(account_id)
            removed_accounts += 1
            progress = True
    removed_institutions = 0
    for institution_id in wanted_institutions:
        if (
            session.scalar(
                select(m.Account.id).where(m.Account.institution_id == institution_id).limit(1)
            )
            is None
        ):
            session.execute(delete(m.Institution).where(m.Institution.id == institution_id))
            removed_institutions += 1
    return removed_accounts, removed_institutions


def _account_in_use(session: Session, account_id: int) -> bool:
    """Movements, declared positions, other accounts or batches that still point at it."""
    checks = (
        select(m.Movement.id).where(
            (m.Movement.account_id == account_id) | (m.Movement.cash_account_id == account_id)
        ),
        select(m.PositionSnapshot.id).where(m.PositionSnapshot.account_id == account_id),
        select(m.Account.id).where(m.Account.settlement_account_id == account_id),
        select(m.ImportBatch.id).where(m.ImportBatch.account_id == account_id),
    )
    return any(session.scalar(q.limit(1)) is not None for q in checks)


# --------------------------------------------------------------------------- writer


class _Writer:
    def __init__(
        self,
        session: Session,
        batch: m.ImportBatch,
        doc: PpDocument,
        mapped: Mapped,
        mapping: PpMapping,
        base: str,
        today: date,
    ) -> None:
        self.today = today
        self.s = session
        self.batch = batch
        self.doc = doc
        self.mapped = mapped
        self.mapping = mapping
        self.base = base
        self.account_ids: dict[str, int] = {}
        self.instrument_ids: dict[str, int] = {}
        self.instrument_currency: dict[str, str] = {}
        self.created_instruments = 0
        self.created_institutions: list[int] = []
        self.price_days: dict[int, date] = {}  # instrument -> earliest price written

    def write(self) -> ImportResult:
        self._accounts()
        self._instruments()
        prices = self._prices()
        moved, pairs, earliest, affected = self._movements()
        return ImportResult(
            batch_id=self.batch.id,
            status="committed",
            movements=moved,
            positions=0,
            prices=prices,
            created_instruments=self.created_instruments,
            paired_transfers=pairs,
            affected_accounts=affected,
            earliest_date=earliest,
        )

    # -- accounts
    def _institution(self, ref: int | NewInstitution, cache: dict[str, int]) -> int:
        if isinstance(ref, int):
            if self.s.get(m.Institution, ref) is None:
                raise ImportError_("E_MAPPING_INSTITUTION")
            return ref
        key = ref.name.strip().lower()
        if key in cache:
            return cache[key]
        existing = self.s.scalar(
            select(m.Institution.id).where(m.Institution.name == ref.name.strip())
        )
        if existing is None:
            row = m.Institution(name=ref.name.strip(), country=ref.country)
            self.s.add(row)
            self.s.flush()
            existing = row.id
            self.created_institutions.append(row.id)
        cache[key] = existing
        return int(existing)

    def _accounts(self) -> None:
        cache: dict[str, int] = {}
        ordered = sorted(self.doc.accounts, key=lambda a: a.kind != "cash")
        for account in ordered:
            chosen = self.mapping.accounts[account.key]
            institution_id = self._institution(chosen.institution_id, cache)
            kind = AccountType(chosen.account_type)
            name = _display_name(account.name, account.key.replace(":", " ").title())
            clash = self.s.scalar(
                select(m.Account.id).where(
                    m.Account.institution_id == institution_id, m.Account.name == name
                )
            )
            if clash is not None:
                raise ImportError_("E_NAME_CONFLICT")
            settlement = (
                self.account_ids[account.reference]
                if account.kind == "portfolio" and account.reference is not None
                else None
            )
            row = m.Account(
                institution_id=institution_id,
                name=name,
                type=kind,
                currency=account.currency,
                cash_tracking=account.kind == "cash",
                settlement_account_id=settlement,
                counts_as_liquidity=kind in _LIQUID_TYPES,
            )
            self.s.add(row)
            self.s.flush()
            self.account_ids[account.key] = row.id
            for holder_id, pct in chosen.holders.items():
                self.s.add(m.AccountHolder(account_id=row.id, holder_id=holder_id, share_pct=pct))

    # -- instruments
    def _instruments(self) -> None:
        used = {d.instrument_key for d in self.mapped.drafts if d.instrument_key is not None}
        wanted = used | {k for k in self.doc.prices if k in self.mapping.securities}
        by_key = {s.key: s for s in self.doc.securities}
        for key in sorted(wanted):
            target = self.mapping.securities[key]
            security = by_key[key]
            if isinstance(target, NewInstrument):
                self.instrument_ids[key] = self._create_instrument(target)
                self.instrument_currency[key] = target.currency
            else:
                row = self.s.get(m.Instrument, target)
                if row is None:
                    raise ImportError_("E_MAPPING_SECURITY", key)
                self.instrument_ids[key] = row.id
                self.instrument_currency[key] = row.currency
            if self.instrument_currency[key] != security.currency:
                raise ImportError_("E_INSTRUMENT_CURRENCY", key)

    def _create_instrument(self, new: NewInstrument) -> int:
        if (
            new.isin is not None
            and self.s.scalar(select(m.Instrument.id).where(m.Instrument.isin == new.isin))
            is not None
        ):
            raise ImportError_("E_INSTRUMENT_EXISTS")
        row = m.Instrument(
            isin=new.isin,
            ticker=new.ticker,
            other_code=new.other_code,
            name=new.name,
            kind=new.kind,
            asset_class=new.asset_class,
            currency=new.currency,
        )
        self.s.add(row)
        self.s.flush()
        self.created_instruments += 1
        return row.id

    # -- prices
    def _prices(self) -> int:
        """Same rules as the profiles: `import` replaces `provider`, `manual` is kept, and a jump
        of more than 25 % (rescaled by the splits) is stored for review (`write_price`)."""
        total = 0
        for key, series in sorted(self.doc.prices.items()):
            instrument_id = self.instrument_ids.get(key)
            if instrument_id is None:
                continue
            instrument = self.s.get(m.Instrument, instrument_id)
            if instrument is None:  # pragma: no cover - created or checked just before
                continue
            for day, price in sorted(series):
                if not (price > 0 and _MIN_PRICE_DATE <= day <= self.today):
                    continue
                written = write_price(
                    self.s,
                    instrument,
                    day,
                    price,
                    source=PriceSourceKind.IMPORT,
                    import_batch_id=self.batch.id,
                )
                if written.outcome in (WriteOutcome.NEW, WriteOutcome.REPLACED):
                    total += 1
                    prev = self.price_days.get(instrument_id)
                    if prev is None or day < prev:
                        self.price_days[instrument_id] = day
        return total

    # -- movements
    def _movements(self) -> tuple[int, int, date | None, frozenset[int]]:
        created: list[m.Movement] = []
        earliest: date | None = None
        affected: set[int] = set()
        for draft in self.mapped.drafts:
            account_id = self.account_ids[draft.account_key]
            cash_id = self.account_ids[draft.cash_account_key] if draft.cash_account_key else None
            row = m.Movement(
                account_id=account_id,
                instrument_id=self.instrument_ids.get(draft.instrument_key)
                if draft.instrument_key
                else None,
                type=draft.type,
                trade_date=draft.day,
                seq=draft.seq,
                units=draft.units,
                price=draft.price,
                amount=draft.amount,
                currency=draft.currency,
                amount_base=self._amount_base(draft),
                cash_account_id=cash_id,
                fee=draft.fee,
                tax=draft.tax,
                cost_override=draft.cost_override,
                description=draft.description,
                dedupe_key=self._dedupe(draft),
                import_batch_id=self.batch.id,
                origin=MovementOrigin.PORTFOLIO_PERFORMANCE,
            )
            created.append(row)
            self.s.add(row)
            affected.update(x for x in (account_id, cash_id) if x is not None)
            if earliest is None or draft.day < earliest:
                earliest = draft.day
        self.s.flush()
        pairs = 0
        for index, draft in enumerate(self.mapped.drafts):
            if draft.peer is not None and index < draft.peer:
                created[index].transfer_peer_id = created[draft.peer].id
                created[draft.peer].transfer_peer_id = created[index].id
                pairs += 1
        self.s.flush()
        return len(created), pairs, earliest, frozenset(affected)

    def _amount_base(self, draft: Draft) -> Decimal | None:
        return draft.amount if draft.currency == self.base and draft.amount != 0 else None

    @staticmethod
    def _dedupe(draft: Draft) -> str | None:
        if draft.tx.uuid is None:
            return None
        return hashlib.sha256(f"pp:{draft.tx.uuid}:{draft.type.value}".encode()).hexdigest()
