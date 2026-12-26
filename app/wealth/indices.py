"""House price index series: official downloads and own series (SPEC 5.13.1, 7.6).

What leaves the machine is one constant request for a whole table (`app/prices/indices`); the
search text of the administrator is only used to filter that table here. A series is stored only
after an administrator confirms it, and a downloaded point that jumps more than
`INDEX_REVIEW_JUMP` waits for review and is not used.
"""

from __future__ import annotations

import asyncio
import builtins
import csv
import io
import logging
import re
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core import csvlimit as _csvlimit  # noqa: F401 - sets the csv limit
from app.core.calc.assets import (
    INDEX_REFRESH_DAYS,
    INDEX_REVIEW_JUMP,
    INDEX_SERIES_MAX,
    series_cagr,
)
from app.core.calc.cashflow import add_months
from app.core.numbers import NumberError, parse_scaled
from app.core.roles import require_admin, require_viewer
from app.core.textcheck import PlainText
from app.core.types import SYSTEM_ACTOR, Actor
from app.db import models as m
from app.db.audit import AuditAction, acting_as, write_audit
from app.db.clock import local_today_factory
from app.forecast.present import money
from app.logging import log_event
from app.prices import settings as cfg
from app.prices.http import GuardedHttpClient
from app.prices.indices import INDEX_POINTS_MAX, MIN_DATE, IndexProvider, IndexSeriesData
from app.prices.indices.registry import INDEX_PROVIDERS
from app.prices.types import ProviderAuthError, ProviderError
from app.wealth.errors import IndexCsvError, WealthError

_log = logging.getLogger("caudal.wealth.indices")

MANUAL_REFRESH_INTERVAL: Final = timedelta(minutes=5)
SEARCH_RESULTS_MAX: Final = 50
POINTS_PAGE: Final = 200
CSV_MAX_BYTES: Final = 1024 * 1024
CSV_MAX_ROWS: Final = 10_000
CSV_MAX_FIELD: Final = 200
CSV_MAX_ERRORS: Final = 20
TABLE_CACHE_TTL: Final = timedelta(minutes=15)

OfficialSource = Literal["ine", "eurostat", "fhfa"]
_MANUAL_CODE: Final = re.compile(r"[a-z0-9_-]{1,40}")
_DATE: Final = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_QUARTER_MONTHS: Final = (1, 4, 7, 10)


class ManualSeriesInput(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, str_strip_whitespace=True)

    name: PlainText = Field(min_length=1, max_length=200)
    code: PlainText = Field(min_length=1, max_length=40)
    frequency: Literal["monthly", "quarterly"]


@dataclass
class IndexCsvResult:
    rows: int
    written: int
    kept: int  # rows not written because a `manual` point has that date


@dataclass
class IndexRefreshReport:
    # provider id -> {"series": n, "points": n, "review": n}
    sources: dict[str, dict[str, int]] = field(default_factory=dict)
    failures: dict[str, str] = field(default_factory=dict)  # provider id -> code
    skipped: str | None = None  # closed code when nothing could be asked at all


def _clean_name(text: str) -> str:
    text = "".join(c for c in text if unicodedata.category(c)[0] != "C")
    return " ".join(text.split())[:200]


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def _jumps(previous: Decimal, value: Decimal) -> bool:
    return abs(value - previous) > INDEX_REVIEW_JUMP * previous


def merge_download(
    session: Session, series_id: int, points: Sequence[tuple[date, Decimal]]
) -> tuple[int, int]:
    """Write downloaded points: `manual` and `csv` points stay; a downloaded point is replaced
    (statistics are revised). A new or revised point that jumps more than `INDEX_REVIEW_JUMP`
    from the last point in use waits for review. -> (points written, of them in review)."""
    stored = {
        p.on_date: p
        for p in session.scalars(select(m.ValueIndex).where(m.ValueIndex.series_id == series_id))
    }
    incoming = dict(points)
    merged = sorted(set(stored) | set(incoming))
    if len(merged) > INDEX_POINTS_MAX:
        raise WealthError("E_INDEX_POINTS_LIMIT")
    written = review = 0
    previous: Decimal | None = None  # last point in use
    for on in merged:
        row, value = stored.get(on), incoming.get(on)
        if (
            value is not None
            and (row is None or row.origin is m.IndexOrigin.DOWNLOAD)
            and (row is None or row.value != value)
        ):
            flagged = previous is not None and _jumps(previous, value)
            if row is None:
                row = m.ValueIndex(
                    series_id=series_id, on_date=on, value=value, origin=m.IndexOrigin.DOWNLOAD
                )
                session.add(row)
                stored[on] = row
            row.value, row.needs_review = value, flagged
            row.fetched_at = _utc_text()
            written += 1
            review += flagged
        if row is not None and not row.needs_review:
            previous = row.value
    return written, review


def _utc_text() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


class IndicesService:
    def __init__(
        self,
        factory: sessionmaker[Session],
        http: GuardedHttpClient,
        *,
        today: Callable[[], date] | None = None,
        providers: Sequence[type[IndexProvider]] = INDEX_PROVIDERS,
    ) -> None:
        self._factory = factory
        self._http = http
        self._today = today or local_today_factory(factory)
        self._providers = {p.source: p for p in providers}
        self._lock = asyncio.Lock()
        self._last_manual: datetime | None = None
        # The last table downloaded, so that "search, then confirm" costs one request.
        self._table: tuple[str, datetime, Sequence[IndexSeriesData]] | None = None

    # ------------------------------------------------------------------ reads

    def sources(self, actor: Actor) -> builtins.list[dict[str, Any]]:
        require_viewer(actor)
        with self._factory() as session:
            enabled = cfg.enabled_providers(session)
            auto = cfg.prices_auto(session)
            out = []
            for source, provider in self._providers.items():
                last = session.scalar(
                    select(func.max(m.ProviderUsage.on_date)).where(
                        m.ProviderUsage.provider == provider.id, m.ProviderUsage.requests > 0
                    )
                )
                out.append(
                    {
                        "source": source,
                        "provider": provider.id,
                        "enabled": provider.id in enabled,
                        "auto": auto,
                        "last_request_on": last,
                    }
                )
        return out

    def list(self, actor: Actor) -> builtins.list[dict[str, Any]]:
        require_viewer(actor)
        with self._factory() as session:
            rows = list(session.scalars(select(m.ValueSeries).order_by(m.ValueSeries.id)))
            return [self._view(session, row) for row in rows]

    def detail(self, actor: Actor, series_id: int, page: int = 1) -> dict[str, Any]:
        require_viewer(actor)
        with self._factory() as session:
            row = self._series(session, series_id)
            total = session.scalar(
                select(func.count())
                .select_from(m.ValueIndex)
                .where(m.ValueIndex.series_id == series_id)
            )
            stmt = select(m.ValueIndex).where(m.ValueIndex.series_id == series_id)
            points = session.scalars(
                stmt.order_by(m.ValueIndex.on_date.desc())
                .limit(POINTS_PAGE)
                .offset((max(page, 1) - 1) * POINTS_PAGE)
            )
            review = session.scalars(
                stmt.where(m.ValueIndex.needs_review.is_(True)).order_by(m.ValueIndex.on_date)
            )
            return {
                **self._view(session, row),
                "points": [self._point(p) for p in points],
                "review": [self._point(p) for p in review],
                "page": max(page, 1),
                "page_size": POINTS_PAGE,
                "total": total or 0,
            }

    @staticmethod
    def _point(p: m.ValueIndex) -> dict[str, Any]:
        return {
            "date": p.on_date,
            "value": format(p.value, "f"),
            "origin": p.origin.value,
            "needs_review": p.needs_review,
        }

    @staticmethod
    def _series(session: Session, series_id: int) -> m.ValueSeries:
        row = session.get(m.ValueSeries, series_id)
        if row is None:
            raise WealthError("E_SERIES_NOT_FOUND")
        return row

    def _view(self, session: Session, row: m.ValueSeries) -> dict[str, Any]:
        points = [
            (d, v)
            for d, v in session.execute(
                select(m.ValueIndex.on_date, m.ValueIndex.value)
                .where(m.ValueIndex.series_id == row.id, m.ValueIndex.needs_review.is_(False))
                .order_by(m.ValueIndex.on_date)
            )
        ]
        review = session.scalar(
            select(func.count())
            .select_from(m.ValueIndex)
            .where(m.ValueIndex.series_id == row.id, m.ValueIndex.needs_review.is_(True))
        )
        assets = session.execute(
            select(m.Asset.id, m.Asset.name).where(m.Asset.series_id == row.id).order_by(m.Asset.id)
        )
        last = points[-1] if points else None
        return {
            "id": row.id,
            "source": row.source.value,
            "code": row.code,
            "name": row.name,
            "frequency": row.frequency.value,
            "active": row.active,
            "confirmed_at": row.confirmed_at,
            "last_ok_on": row.last_ok_on,
            "last_error": row.last_error,
            "last_point": None
            if last is None
            else {"date": last[0], "value": format(last[1], "f")},
            "cagr_5": money(series_cagr(points, 5)),  # already in %
            "cagr_10": money(series_cagr(points, 10)),
            "review_count": review or 0,
            "in_review": bool(review),
            "last_point_on": None if last is None else last[0],
            "last_value": None if last is None else format(last[1], "f"),
            "assets": [{"id": i, "name": n} for i, n in assets],
        }

    # ------------------------------------------------------------------ official series

    def _take_budget(self, provider: type[IndexProvider]) -> None:
        today = self._today()
        with self._factory.begin() as session:
            usage = session.get(m.ProviderUsage, (provider.id, today))
            if usage is None:
                usage = m.ProviderUsage(provider=provider.id, on_date=today, requests=0)
                session.add(usage)
                session.flush()
            if usage.requests + 1 > provider.daily_request_budget:
                raise WealthError("E_PROVIDER_QUOTA")
            usage.requests += 1

    async def _fetch(self, provider: type[IndexProvider]) -> Sequence[IndexSeriesData]:
        """One request within the budget; a 401/403 switches the source off. The database work
        runs in a thread, like the parsing inside the provider."""
        await asyncio.to_thread(self._take_budget, provider)
        before = self._http.requests_sent
        try:
            table = await provider().fetch_table(self._http)
        except ProviderAuthError:
            await asyncio.to_thread(self._disable, provider)
            raise
        finally:
            extra = self._http.requests_sent - before - 1  # retries count too
            if extra > 0:
                await asyncio.to_thread(self._add_usage, provider, extra)
        self._table = (provider.id, datetime.now(UTC), table)
        return table

    def _add_usage(self, provider: type[IndexProvider], extra: int) -> None:
        with self._factory.begin() as session:
            usage = session.get(m.ProviderUsage, (provider.id, self._today()))
            if usage is not None:
                usage.requests += extra

    async def _table_of(self, provider: type[IndexProvider]) -> Sequence[IndexSeriesData]:
        """The table just downloaded if it is recent enough, else a new request."""
        async with self._lock:
            cached = self._table
            if (
                cached is not None
                and cached[0] == provider.id
                and datetime.now(UTC) - cached[1] < TABLE_CACHE_TTL
            ):
                return cached[2]
            return await self._fetch(provider)

    def _disable(self, provider: type[IndexProvider]) -> None:
        with self._factory.begin() as session:
            cfg.disable_provider(session, provider.id)
            write_audit(
                session.connection(),
                AuditAction.PROVIDER_DISABLED_AUTH,
                object_type="provider",
                detail={"provider": provider.id},
                actor=SYSTEM_ACTOR,
            )
        log_event(_log, logging.WARNING, "W_PROVIDER_DISABLED_AUTH", provider=provider.id)

    def _allowed(self, source: str) -> type[IndexProvider]:
        provider = self._providers.get(source)
        if provider is None:
            raise WealthError("E_PROVIDER_UNKNOWN")
        with self._factory() as session:
            if provider.id not in cfg.enabled_providers(session) or not cfg.prices_auto(session):
                raise WealthError("E_PROVIDER_DISABLED")
        return provider

    async def search(self, source: str, text: str, actor: Actor) -> Sequence[dict[str, Any]]:
        """Candidates of the source whose name or code contains `text`, which never leaves."""
        require_admin(actor)
        needle = _fold(text.strip())
        if not 1 <= len(text) <= 60 or not needle:
            raise WealthError("E_VALIDATION", field="q")
        provider = await asyncio.to_thread(self._allowed, source)
        table = await self._table_of(provider)
        return await asyncio.to_thread(self._matches, source, needle, table)

    def _matches(
        self, source: str, needle: str, table: Sequence[IndexSeriesData]
    ) -> Sequence[dict[str, Any]]:
        with self._factory() as session:
            confirmed = set(
                session.scalars(
                    select(m.ValueSeries.code).where(m.ValueSeries.source == m.IndexSource(source))
                )
            )
        out: builtins.list[dict[str, Any]] = []
        for series in table:
            if needle not in _fold(series.name) and needle not in _fold(series.code):
                continue
            last = series.points[-1] if series.points else None
            out.append(
                {
                    "code": series.code,
                    "name": series.name,
                    "frequency": series.frequency,
                    "last_date": None if last is None else last[0],
                    "last_value": None if last is None else format(last[1], "f"),
                    "confirmed": series.code in confirmed,
                }
            )
            if len(out) >= SEARCH_RESULTS_MAX:
                break
        return out

    async def confirm(self, source: str, code: str, actor: Actor) -> int:
        require_admin(actor)
        provider = await asyncio.to_thread(self._allowed, source)
        if len(code) > 60 or re.fullmatch(provider.code_pattern, code) is None:
            raise WealthError("E_SERIES_CODE", field="code")
        table = await self._table_of(provider)
        return await asyncio.to_thread(self._store_new, source, code, table, actor)

    def _store_new(
        self, source: str, code: str, table: Sequence[IndexSeriesData], actor: Actor
    ) -> int:
        series = next((s for s in table if s.code == code), None)
        if series is None:
            raise WealthError("E_SERIES_NOT_FOUND")
        with acting_as(actor), self._factory.begin() as session:
            existing = session.scalar(
                select(m.ValueSeries.id).where(
                    m.ValueSeries.source == m.IndexSource(source), m.ValueSeries.code == code
                )
            )
            if existing is not None:
                raise WealthError("E_DUPLICATE")
            self._check_series_limit(session)
            row = m.ValueSeries(
                source=m.IndexSource(source),
                code=code,
                name=series.name,
                frequency=m.IndexFrequency(series.frequency),
                confirmed_by=f"{actor.kind}:{actor.id or ''}",
                last_ok_on=self._today(),
            )
            session.add(row)
            session.flush()
            written, review = merge_download(session, row.id, series.points)
            write_audit(
                session.connection(),
                AuditAction.INDEX_CONFIRM,
                object_type="value_series",
                object_id=row.id,
                detail={"points": written, "review": review},
                actor=actor,
            )
            return row.id

    @staticmethod
    def _check_series_limit(session: Session) -> None:
        total = session.scalar(select(func.count()).select_from(m.ValueSeries))
        if (total or 0) >= INDEX_SERIES_MAX:
            raise WealthError("E_SERIES_LIMIT")

    # ------------------------------------------------------------------ refresh

    def _due(self, force: bool) -> Sequence[tuple[type[IndexProvider], int]]:
        """Sources to ask now: enabled, with some active series and (unless forced) not asked
        in the last `INDEX_REFRESH_DAYS`."""
        today = self._today()
        out = []
        with self._factory() as session:
            if not cfg.prices_auto(session):
                return []
            enabled = cfg.enabled_providers(session)
            manual_only = cfg.manual_only_providers(session)
            for source, provider in self._providers.items():
                if provider.id not in enabled or (not force and provider.id in manual_only):
                    continue
                series = session.scalar(
                    select(func.count())
                    .select_from(m.ValueSeries)
                    .where(
                        m.ValueSeries.source == m.IndexSource(source),
                        m.ValueSeries.active.is_(True),
                    )
                )
                if not series:
                    continue
                last = session.scalar(
                    select(func.max(m.ProviderUsage.on_date)).where(
                        m.ProviderUsage.provider == provider.id, m.ProviderUsage.requests > 0
                    )
                )
                if not force and last is not None and (today - last).days < INDEX_REFRESH_DAYS:
                    continue
                out.append((provider, series))
        return out

    async def refresh(self, actor: Actor, *, force: bool) -> IndexRefreshReport:
        require_admin(actor)
        report = IndexRefreshReport()
        if force:
            now = datetime.now(UTC)
            if self._last_manual is not None and now - self._last_manual < MANUAL_REFRESH_INTERVAL:
                raise WealthError("E_REFRESH_TOO_SOON")
            self._last_manual = now
        due = await asyncio.to_thread(self._due, force)
        for provider, _count in due:
            try:
                async with self._lock:
                    table = await self._fetch(provider)
            except (ProviderError, WealthError) as exc:
                report.failures[provider.id] = exc.code
                await asyncio.to_thread(self._record_failure, provider.source, exc.code)
                log_event(_log, logging.WARNING, "W_INDEX_REFRESH", provider=provider.id)
                continue
            report.sources[provider.id] = await asyncio.to_thread(
                self._store, provider, table, actor
            )
        return report

    def _record_failure(self, source: str, code: str) -> None:
        with self._factory.begin() as session:
            for row in session.scalars(
                select(m.ValueSeries).where(
                    m.ValueSeries.source == m.IndexSource(source), m.ValueSeries.active.is_(True)
                )
            ):
                row.last_error = code

    def _store(
        self, provider: type[IndexProvider], table: Sequence[IndexSeriesData], actor: Actor
    ) -> dict[str, int]:
        by_code = {s.code: s for s in table}
        totals = {"series": 0, "points": 0, "review": 0}
        with acting_as(actor), self._factory.begin() as session:
            rows = session.scalars(
                select(m.ValueSeries).where(
                    m.ValueSeries.source == m.IndexSource(provider.source),
                    m.ValueSeries.active.is_(True),
                )
            )
            for row in list(rows):
                series = by_code.get(row.code)
                if series is None:
                    row.last_error = "E_INDEX_SERIES_GONE"
                    continue
                try:
                    written, review = merge_download(session, row.id, series.points)
                except WealthError as exc:
                    row.last_error = exc.code
                    continue
                row.last_ok_on, row.last_error = self._today(), None
                totals["series"] += 1
                totals["points"] += written
                totals["review"] += review
            write_audit(
                session.connection(),
                AuditAction.INDEX_REFRESH,
                object_type="provider",
                detail={"provider": provider.id, **totals},
                actor=actor,
            )
        return totals

    # ------------------------------------------------------------------ own series and points

    def create_manual(self, data: ManualSeriesInput, actor: Actor) -> int:
        require_admin(actor)
        if _MANUAL_CODE.fullmatch(data.code) is None:
            raise WealthError("E_SERIES_CODE", field="code")
        name = _clean_name(data.name)
        if not name:
            raise WealthError("E_VALIDATION", field="name")
        with acting_as(actor), self._factory.begin() as session:
            self._check_series_limit(session)
            if session.scalar(
                select(m.ValueSeries.id).where(
                    m.ValueSeries.source == m.IndexSource.MANUAL, m.ValueSeries.code == data.code
                )
            ):
                raise WealthError("E_DUPLICATE")
            row = m.ValueSeries(
                source=m.IndexSource.MANUAL,
                code=data.code,
                name=name,
                frequency=m.IndexFrequency(data.frequency),
                confirmed_by=f"{actor.kind}:{actor.id or ''}",
            )
            session.add(row)
            session.flush()
            return row.id

    def update(self, series_id: int, name: str | None, active: bool | None, actor: Actor) -> None:
        """The name of an own series and whether a series is still downloaded."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            row = self._series(session, series_id)
            if name is not None:
                if row.source is not m.IndexSource.MANUAL or not _clean_name(name):
                    raise WealthError("E_VALIDATION", field="name")
                row.name = _clean_name(name)
            if active is not None:
                row.active = active

    def delete(self, series_id: int, actor: Actor) -> None:
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            row = self._series(session, series_id)
            if session.scalar(select(m.Asset.id).where(m.Asset.series_id == series_id).limit(1)):
                raise WealthError("E_SERIES_IN_USE")
            session.delete(row)

    def _check_date(self, frequency: m.IndexFrequency, on: date) -> None:
        latest = add_months(self._today(), 12)
        if (
            on.day != 1
            or not MIN_DATE <= on <= latest
            or (frequency is m.IndexFrequency.QUARTERLY and on.month not in _QUARTER_MONTHS)
        ):
            raise WealthError("E_INDEX_DATE", field="date")

    @staticmethod
    def _check_points_limit(session: Session, series_id: int, adding: int) -> None:
        total = session.scalar(
            select(func.count())
            .select_from(m.ValueIndex)
            .where(m.ValueIndex.series_id == series_id)
        )
        if (total or 0) + adding > INDEX_POINTS_MAX:
            raise WealthError("E_INDEX_POINTS_LIMIT")

    def set_point(self, series_id: int, on: date, value: Decimal | str, actor: Actor) -> None:
        require_admin(actor)
        try:
            number = parse_scaled(value if isinstance(value, str) else format(value, "f"), 6)
        except NumberError as exc:
            raise WealthError(exc.code, field="value") from None
        if number <= 0:
            raise WealthError("E_VALIDATION", field="value")
        with acting_as(actor), self._factory.begin() as session:
            row = self._series(session, series_id)
            self._check_date(row.frequency, on)
            point = session.get(m.ValueIndex, (series_id, on))
            if point is None:
                self._check_points_limit(session, series_id, 1)
                point = m.ValueIndex(series_id=series_id, on_date=on, value=number)
                session.add(point)
            point.value, point.origin = number, m.IndexOrigin.MANUAL
            point.needs_review, point.fetched_at = False, _utc_text()
            self._audit_point(session, AuditAction.INDEX_POINT_SET, series_id, on, actor)

    def delete_point(self, series_id: int, on: date, actor: Actor) -> None:
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            self._series(session, series_id)
            point = session.get(m.ValueIndex, (series_id, on))
            if point is None:
                raise WealthError("E_INDEX_POINT_NOT_FOUND")
            session.delete(point)
            self._audit_point(session, AuditAction.INDEX_POINT_DELETE, series_id, on, actor)

    def review_point(self, series_id: int, on: date, accept: bool, actor: Actor) -> None:
        """Accept a point in review (and the later ones it explains) or discard it."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            self._series(session, series_id)
            point = session.get(m.ValueIndex, (series_id, on))
            if point is None or not point.needs_review:
                raise WealthError("E_INDEX_POINT_NOT_FOUND")
            if accept:
                point.needs_review = False
                previous = point.value
                later = session.scalars(
                    select(m.ValueIndex)
                    .where(m.ValueIndex.series_id == series_id, m.ValueIndex.on_date > on)
                    .order_by(m.ValueIndex.on_date)
                )
                for row in later:
                    if row.needs_review:
                        if _jumps(previous, row.value):
                            break
                        row.needs_review = False
                    previous = row.value
            else:
                session.delete(point)
            self._audit_point(
                session,
                AuditAction.INDEX_POINT_REVIEW,
                series_id,
                on,
                actor,
                extra={"accept": accept},
            )

    @staticmethod
    def _audit_point(
        session: Session,
        action: AuditAction,
        series_id: int,
        on: date,
        actor: Actor,
        *,
        extra: Mapping[str, Any] | None = None,
    ) -> None:
        write_audit(
            session.connection(),
            action,
            object_type="value_series",
            object_id=series_id,
            detail={"date": int(on.strftime("%Y%m%d")), **(extra or {})},
            actor=actor,
        )

    # ------------------------------------------------------------------ CSV of own series

    def import_csv(self, data: bytes, actor: Actor) -> IndexCsvResult:
        """`series;date;value` rows of own series, all or nothing (SPEC 7.6)."""
        require_admin(actor)
        if len(data) > CSV_MAX_BYTES:
            raise WealthError("E_FILE_TOO_LARGE")
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise IndexCsvError([(1, "E_ENCODING")]) from None
        if "\x00" in text:
            raise IndexCsvError([(1, "E_ENCODING")])
        try:
            rows: builtins.list[builtins.list[str]] = []
            for row in csv.reader(io.StringIO(text, newline=""), delimiter=";", strict=True):
                if any(len(v) > CSV_MAX_FIELD for v in row):
                    raise csv.Error("field too long")
                if len(rows) > CSV_MAX_ROWS:
                    raise WealthError("E_FILE_LIMIT")
                rows.append(row)
        except csv.Error:
            raise IndexCsvError([(1, "E_CSV")]) from None
        if not rows or rows[0] != ["series", "date", "value"]:
            raise IndexCsvError([(1, "E_CSV_HEADER")])
        with acting_as(actor), self._factory.begin() as session:
            series = {
                s.code: s
                for s in session.scalars(
                    select(m.ValueSeries).where(m.ValueSeries.source == m.IndexSource.MANUAL)
                )
            }
            errors: list[tuple[int, str]] = []
            points: dict[tuple[int, date], Decimal] = {}
            for number, row in enumerate(rows[1:], start=2):
                if not row:
                    continue
                code = self._csv_row(row, series, points)
                if code is not None:
                    errors.append((number, code))
                    if len(errors) >= CSV_MAX_ERRORS:
                        break
            if errors:
                raise IndexCsvError(errors)
            written = kept = 0
            stored: dict[int, dict[date, m.ValueIndex]] = {}
            for sid in {sid for sid, _ in points}:
                stored[sid] = {
                    p.on_date: p
                    for p in session.scalars(
                        select(m.ValueIndex).where(m.ValueIndex.series_id == sid)
                    )
                }
                new = sum(1 for s, on in points if s == sid and on not in stored[sid])
                if len(stored[sid]) + new > INDEX_POINTS_MAX:
                    raise WealthError("E_INDEX_POINTS_LIMIT")
            for (sid, on), value in points.items():
                point = stored[sid].get(on)
                if point is not None and point.origin is m.IndexOrigin.MANUAL:
                    kept += 1
                    continue
                if point is None:
                    point = m.ValueIndex(series_id=sid, on_date=on, value=value)
                    session.add(point)
                point.value, point.origin = value, m.IndexOrigin.CSV
                point.needs_review, point.fetched_at = False, _utc_text()
                written += 1
            result = IndexCsvResult(rows=len(points), written=written, kept=kept)
            write_audit(
                session.connection(),
                AuditAction.INDEX_CSV_IMPORT,
                object_type="value_series",
                detail={"rows": result.rows, "written": written, "kept": kept},
                actor=actor,
            )
        return result

    def _csv_row(
        self,
        row: Sequence[str],
        series: Mapping[str, m.ValueSeries],
        points: dict[tuple[int, date], Decimal],
    ) -> str | None:
        """Validate one row into `points`; the error code, or None."""
        if len(row) != 3:
            return "E_CSV_COLUMNS"
        code, day, raw = row
        found = series.get(code)
        if found is None:
            return "E_SERIES_NOT_FOUND"
        if _DATE.fullmatch(day) is None:
            return "E_INDEX_DATE"
        try:
            on = date.fromisoformat(day)
            self._check_date(found.frequency, on)
        except (ValueError, WealthError):
            return "E_INDEX_DATE"
        try:
            value = parse_scaled(raw, 6)
        except NumberError as exc:
            return exc.code
        if value <= 0:
            return "E_VALUE"
        if (found.id, on) in points:
            return "E_DUPLICATE"
        points[found.id, on] = value
        return None
