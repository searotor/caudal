"""Fixed-format price CSV (SPEC 7.4): `instrument;date;price;currency`, no profile.

Preview → commit (or discard) → rollback, with `import_batch` (source `price_csv`, kind
`prices`) and `import_row`. The original file is never stored, only its SHA-256. A manual price is
never overwritten; jumps > 25 % are marked `needs_review` (PRE-T5).
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.numbers import NumberError, parse_scaled
from app.core.types import Actor
from app.db import models as m
from app.db.audit import AuditAction, acting_as, write_audit
from app.db.models import BatchKind, BatchSource, BatchStatus, PriceSourceKind, RowStatus
from app.db.repository import SqlLedgerRepository
from app.db.types import utc_now_text
from app.prices.csvparse import read_rows
from app.prices.settings import local_today_factory, require_admin
from app.prices.store import (
    SplitEvents,
    WriteOutcome,
    adjust_reference,
    needs_review,
    reference_price,
    rollback_batch_prices,
    split_events,
    write_price,
)
from app.prices.types import ProviderError
from app.prices.validate import CURRENCY_RE, ISIN_RE, isin_check_digit_ok, valid_ticker

MAX_BYTES = 20 * 1024 * 1024
MAX_ROWS = 100_000
MAX_ISSUES = 500
MIN_DATE = date(1900, 1, 1)
HEADER = ["instrument", "date", "price", "currency"]
_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


class PriceCsvError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class RowIssue:
    row_number: int
    code: str
    field: str | None


@dataclass(frozen=True)
class PriceCsvPreview:
    """The subset of `ImportPreview` (SPEC 8.2) that a price file needs."""

    batch_id: int
    counts: dict[str, int]
    issues: list[RowIssue]
    price_counts: dict[str, int]  # new / replaced / kept
    flagged_for_review: int
    can_commit: bool


@dataclass(frozen=True)
class PriceCsvInstrument:
    name: str
    isin: str | None
    ticker: str | None
    currency: str
    prices: int
    first: date
    last: date


@dataclass(frozen=True)
class PriceCsvReview:
    """A stored preview, read again for the screen."""

    preview: PriceCsvPreview
    file_sha256: str
    instruments: list[PriceCsvInstrument]
    first: date | None
    last: date | None


def _actor_text(actor: Actor) -> str:
    return f"{actor.kind}:{actor.id}" if actor.id else actor.kind


def _safe_name(name: str) -> str:
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    base = "".join(c for c in unicodedata.normalize("NFKC", base) if c.isprintable())
    return base.strip()[:255] or "prices.csv"


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise PriceCsvError("E_ENCODING") from None


class PriceCsvImporter:
    def __init__(
        self, factory: sessionmaker[Session], *, today: Callable[[], date] | None = None
    ) -> None:
        self._factory = factory
        self._today = today or local_today_factory(factory)

    def preview(self, data: bytes, file_name: str, actor: Actor) -> PriceCsvPreview:
        require_admin(actor)
        if len(data) > MAX_BYTES:
            raise PriceCsvError("E_FILE_TOO_LARGE")
        text = _decode(data)
        try:
            rows = read_rows(text, delimiter=";", max_rows=MAX_ROWS, code="E_CSV_FORMAT")
        except ProviderError as exc:
            raise PriceCsvError(exc.code) from None
        if not rows or [c.strip() for c in rows[0]] != HEADER:
            raise PriceCsvError("E_CSV_HEADER")
        counts = {"ok": 0, "duplicate": 0, "skipped": 0, "ignored": 0, "error": 0}
        issues: list[RowIssue] = []
        price_counts = {"new": 0, "replaced": 0, "kept": 0}
        flagged = 0
        with acting_as(actor), self._factory.begin() as session:
            batch = m.ImportBatch(
                source=BatchSource.PRICE_CSV,
                kind=BatchKind.PRICES,
                file_sha256=hashlib.sha256(data).hexdigest(),
                file_name=_safe_name(file_name),
                file_size=len(data),
                status=BatchStatus.PREVIEW,
                counts="{}",
                created_by=_actor_text(actor),
            )
            session.add(batch)
            session.flush()
            by_isin = {
                i.isin: i for i in session.scalars(select(m.Instrument)) if i.isin is not None
            }
            by_ticker: dict[str, m.Instrument | None] = {}
            for i in session.scalars(select(m.Instrument)):
                if i.ticker is not None:  # a ticker shared by two instruments is ambiguous
                    by_ticker[i.ticker] = None if i.ticker in by_ticker else i
            today = self._today()
            seen: set[tuple[int, date]] = set()
            last_in_file: dict[int, tuple[date, Decimal]] = {}
            events: dict[int, SplitEvents] = {}
            for number, row in enumerate(rows[1:], start=2):
                status, code, fld, payload = self._check_row(row, by_isin, by_ticker, seen, today)
                counts[status] += 1
                if code is not None and len(issues) < MAX_ISSUES:
                    issues.append(RowIssue(number, code, fld))
                if payload is not None:
                    ins_id, on, price = payload

                    existing = session.execute(
                        select(m.Price).where(
                            m.Price.instrument_id == ins_id, m.Price.on_date == on
                        )
                    ).scalar_one_or_none()
                    if existing is None:
                        price_counts["new"] += 1
                    elif existing.source == PriceSourceKind.MANUAL or (
                        existing.price == price and existing.source == PriceSourceKind.CSV
                    ):
                        price_counts["kept"] += 1
                    else:
                        price_counts["replaced"] += 1
                    last = last_in_file.get(ins_id)
                    if last is None:
                        jump = needs_review(price, reference_price, session, ins_id, on)
                    else:
                        if ins_id not in events:
                            events[ins_id] = split_events(session, [ins_id])[ins_id]
                        jump = needs_review(
                            price, adjust_reference, last[1], last[0], on, events[ins_id]
                        )
                    if jump:
                        flagged += 1
                    else:
                        last_in_file[ins_id] = (on, price)
                session.add(
                    m.ImportRow(
                        batch_id=batch.id,
                        sheet_index=0,
                        row_number=number,
                        status=RowStatus(status),
                        payload=None
                        if payload is None
                        else json.dumps(
                            {
                                "instrument_id": payload[0],
                                "date": payload[1].isoformat(),
                                "price": format(payload[2], "f"),
                            }
                        ),
                        error_code=code,
                        error_field=fld,
                    )
                )
            batch.counts = json.dumps(counts, separators=(",", ":"))
            batch.state = json.dumps(
                {"price_counts": price_counts, "flagged": flagged}, separators=(",", ":")
            )
            batch_id = batch.id
        return PriceCsvPreview(
            batch_id=batch_id,
            counts=counts,
            issues=issues,
            price_counts=price_counts,
            flagged_for_review=flagged,
            can_commit=counts["ok"] > 0 and counts["error"] == 0,
        )

    def review(self, batch_id: int, actor: Actor) -> PriceCsvReview:
        """The preview of an uncommitted batch, rebuilt from its stored rows."""
        require_admin(actor)
        with self._factory() as session:
            batch = self._batch(session, batch_id, BatchStatus.PREVIEW)
            counts: dict[str, int] = json.loads(batch.counts)
            state = json.loads(batch.state or "{}")
            days: dict[int, list[date]] = {}
            for payload in session.scalars(
                select(m.ImportRow.payload).where(
                    m.ImportRow.batch_id == batch_id, m.ImportRow.status == RowStatus.OK
                )
            ):
                if payload is None:
                    continue
                row = json.loads(payload)
                days.setdefault(row["instrument_id"], []).append(date.fromisoformat(row["date"]))
            instruments = []
            for instrument_id, found in days.items():
                ins = session.get(m.Instrument, instrument_id)
                if ins is not None:
                    instruments.append(
                        PriceCsvInstrument(
                            ins.name,
                            ins.isin,
                            ins.ticker,
                            ins.currency,
                            len(found),
                            min(found),
                            max(found),
                        )
                    )
            issues = [
                RowIssue(number, code, fld)
                for number, code, fld in session.execute(
                    select(m.ImportRow.row_number, m.ImportRow.error_code, m.ImportRow.error_field)
                    .where(m.ImportRow.batch_id == batch_id, m.ImportRow.error_code.is_not(None))
                    .order_by(m.ImportRow.row_number)
                    .limit(MAX_ISSUES)
                )
                if code is not None
            ]
            sha256 = batch.file_sha256
        instruments.sort(key=lambda i: i.name.casefold())
        return PriceCsvReview(
            preview=PriceCsvPreview(
                batch_id=batch_id,
                counts=counts,
                issues=issues,
                price_counts=state.get("price_counts", {}),
                flagged_for_review=state.get("flagged", 0),
                can_commit=counts.get("ok", 0) > 0 and counts.get("error", 0) == 0,
            ),
            file_sha256=sha256,
            instruments=instruments,
            first=min((i.first for i in instruments), default=None),
            last=max((i.last for i in instruments), default=None),
        )

    @staticmethod
    def _check_row(
        row: list[str],
        by_isin: dict[str, m.Instrument],
        by_ticker: dict[str, m.Instrument | None],
        seen: set[tuple[int, date]],
        today: date,
    ) -> tuple[str, str | None, str | None, tuple[int, date, Decimal] | None]:
        if not any(c.strip() for c in row):
            return "skipped", None, None, None
        if len(row) != len(HEADER):
            return "error", "E_ROW_COLUMNS", None, None
        ident, raw_date, raw_price, currency = (c.strip() for c in row)
        ins: m.Instrument | None = None
        if ISIN_RE.fullmatch(ident) and not isin_check_digit_ok(ident):
            return "error", "E_INSTRUMENT_FORMAT", "instrument", None
        if isin_check_digit_ok(ident):
            ins = by_isin.get(ident)
        elif valid_ticker(ident):
            if ident in by_ticker and by_ticker[ident] is None:
                return "error", "E_INSTRUMENT_AMBIGUOUS", "instrument", None
            ins = by_ticker.get(ident)
        else:
            return "error", "E_INSTRUMENT_FORMAT", "instrument", None
        if ins is None:
            return "error", "E_INSTRUMENT_UNKNOWN", "instrument", None
        if _DATE_RE.fullmatch(raw_date) is None:
            return "error", "E_DATE", "date", None
        try:
            on = date.fromisoformat(raw_date)
        except ValueError:
            return "error", "E_DATE", "date", None
        if not MIN_DATE <= on <= today:  # a price cannot be later than today (SPEC 4.1)
            return "error", "E_DATE_RANGE", "date", None
        try:
            price = parse_scaled(raw_price, 8)
        except NumberError as exc:
            return "error", exc.code, "price", None
        if price <= 0:
            return "error", "E_PRICE_NOT_POSITIVE", "price", None
        if CURRENCY_RE.fullmatch(currency) is None or currency != ins.currency:
            return "error", "E_CURRENCY", "currency", None
        key = (ins.id, on)
        if key in seen:
            return "duplicate", "E_DUPLICATE", None, None
        seen.add(key)
        return "ok", None, None, (ins.id, on, price)

    def _batch(self, session: Session, batch_id: int, status: BatchStatus) -> m.ImportBatch:
        batch = session.get(m.ImportBatch, batch_id)
        if batch is None or batch.source != BatchSource.PRICE_CSV or batch.status != status:
            raise PriceCsvError("E_BATCH_STATE")
        return batch

    def commit(self, batch_id: int, actor: Actor) -> dict[str, int]:
        require_admin(actor)
        result = {"new": 0, "replaced": 0, "kept": 0, "flagged": 0}
        changed: dict[int, date] = {}
        with acting_as(actor), self._factory.begin() as session:
            batch = self._batch(session, batch_id, BatchStatus.PREVIEW)
            if json.loads(batch.counts).get("error", 0):
                raise PriceCsvError("E_BATCH_HAS_ERRORS")
            payloads = [
                json.loads(p)
                for p in session.scalars(
                    select(m.ImportRow.payload)
                    .where(m.ImportRow.batch_id == batch_id, m.ImportRow.status == RowStatus.OK)
                    .order_by(m.ImportRow.row_number)
                )
                if p is not None
            ]
            payloads.sort(key=lambda p: (p["instrument_id"], p["date"]))
            for p in payloads:
                ins = session.get(m.Instrument, p["instrument_id"])
                if ins is None:
                    raise PriceCsvError("E_INSTRUMENT_UNKNOWN")
                on = date.fromisoformat(p["date"])
                res = write_price(
                    session,
                    ins,
                    on,
                    Decimal(p["price"]),
                    source=PriceSourceKind.CSV,
                    import_batch_id=batch_id,
                )
                if res.outcome == WriteOutcome.NEW:
                    result["new"] += 1
                elif res.outcome == WriteOutcome.REPLACED:
                    result["replaced"] += 1
                else:
                    result["kept"] += 1
                result["flagged"] += int(res.needs_review)
                if res.outcome in (WriteOutcome.NEW, WriteOutcome.REPLACED):
                    prev = changed.get(ins.id)
                    changed[ins.id] = on if prev is None or on < prev else prev
            batch.status = BatchStatus.COMMITTED
            batch.committed_at = utc_now_text()
            session.execute(delete(m.ImportRow).where(m.ImportRow.batch_id == batch_id))
            write_audit(
                session.connection(),
                AuditAction.IMPORT_COMMIT,
                object_type="import_batch",
                object_id=batch_id,
                detail={k: v for k, v in result.items()},
                actor=actor,
            )
        self._invalidate(changed)
        return result

    def discard(self, batch_id: int, actor: Actor) -> None:
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            batch = self._batch(session, batch_id, BatchStatus.PREVIEW)
            batch.status = BatchStatus.DISCARDED
            session.execute(delete(m.ImportRow).where(m.ImportRow.batch_id == batch_id))

    def rollback(self, batch_id: int, actor: Actor) -> int:
        """Delete the prices of a committed batch (`price.import_batch_id`)."""
        require_admin(actor)
        changed: dict[int, date] = {}
        with acting_as(actor), self._factory.begin() as session:
            batch = self._batch(session, batch_id, BatchStatus.COMMITTED)
            rolled = rollback_batch_prices(session, batch_id)
            changed = rolled.first_day
            # The deleted rows may have replaced provider prices: ask the providers again from
            # the first deleted date at their next run.
            for ins_id, first in changed.items():
                for src in session.scalars(
                    select(m.InstrumentPriceSource).where(
                        m.InstrumentPriceSource.instrument_id == ins_id
                    )
                ):
                    if src.reload_from is None or first < src.reload_from:
                        src.reload_from = first
                    src.last_attempt_on = None
            batch.status = BatchStatus.ROLLED_BACK
            write_audit(
                session.connection(),
                AuditAction.IMPORT_ROLLBACK,
                object_type="import_batch",
                object_id=batch_id,
                detail={"deleted": rolled.deleted},
                actor=actor,
            )
        self._invalidate(changed)
        return rolled.deleted

    def _invalidate(self, changed: dict[int, date]) -> None:
        if not changed:
            return
        repo = SqlLedgerRepository(self._factory)
        groups: list[tuple[frozenset[int], date]] = []
        with self._factory() as session:  # read first: `invalidate_cache` opens its own transaction
            for instrument_id, on in changed.items():
                accounts = frozenset(
                    session.scalars(
                        select(m.Movement.account_id)
                        .where(m.Movement.instrument_id == instrument_id)
                        .distinct()
                    )
                )
                if accounts:
                    groups.append((accounts, on))
        for accounts, on in groups:
            repo.invalidate_cache(accounts, on)
