"""Price service: daily refresh, source resolution and confirmation, manual prices.

SPEC 7.2, 7.5 and 8.3; THREAT_MODEL PRE-D2, PRE-I3 (D-19), PRE-S1, PRE-T3, PRE-T4.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import NotNullable, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.types import Actor, InstrumentKind
from app.db import models as m
from app.db.audit import AuditAction, acting_as, write_audit
from app.db.models import FxSource, PriceSourceKind, Pricing
from app.db.repository import SqlLedgerRepository
from app.db.types import utc_now_text
from app.logging import log_event
from app.prices import settings as cfg
from app.prices.http import GuardedHttpClient
from app.prices.keys import KeyStoreError
from app.prices.registry import FX_PROVIDERS, PROVIDER_IDS, PROVIDERS
from app.prices.store import WriteOutcome, deviates, nearest_other_price, write_price
from app.prices.types import (
    ApiKey,
    FxProvider,
    FxQuote,
    InstrumentRef,
    NotAsked,
    PriceProvider,
    PriceQuote,
    ProviderAuthError,
    ProviderError,
    RefreshReport,
    SymbolCandidate,
)
from app.prices.validate import check_price, require_symbol

_log = logging.getLogger("caudal.prices")

RELOAD_BUSINESS_DAYS = 5  # corrections window (SPEC 7.5)
FAILURES_BEFORE_BACKOFF = 5
MAX_BACKOFF_DAYS = 30
JOB_WINDOW_MINUTES = 30  # the random window of the daily job (`app.prices.scheduler`)
WATCH_HISTORY_DAYS = 365
BACKFILL_SLACK_DAYS = 7  # a first movement this close to the oldest price is not a gap
FX_MARGIN_DAYS = 10
FIRST_ECB_DAY = date(1999, 1, 4)  # the source has nothing before
REFRESH_NOW_INTERVAL = timedelta(minutes=5)
CANDIDATE_TTL_SECONDS = 3600  # a confirmation must follow a recent resolve (PRE-T4)


class KeySource:
    """What the service needs from the key store (`app.prices.keys.FileProviderKeyStore`)."""

    def get(self, provider: str) -> ApiKey | None:  # pragma: no cover - protocol
        raise NotImplementedError


class ServiceError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def business_days(start: date, end: date) -> list[date]:
    out: list[date] = []
    d = start
    while d <= end:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def minus_business_days(d: date, n: int) -> date:
    while n > 0:
        d -= timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d


@dataclass
class _Run:
    today: date
    enabled: frozenset[str]
    fetched: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    fallbacks: int = 0
    flagged: int = 0
    failures: dict[str, str] = field(default_factory=dict)
    budget_exhausted: set[str] = field(default_factory=set)
    disabled_by_auth: set[str] = field(default_factory=set)
    history: bool = False  # the one-off history button: past the once-a-day rule
    manual: bool = False  # a button: it may ask again what was already asked today
    asked: int = 0  # requests for prices sent to the providers (without retries)
    # a button that asks again leaves this many requests of each provider for the daily job
    reserve: Mapping[str, int] = field(default_factory=dict)
    not_asked: dict[str, NotAsked] = field(default_factory=dict)
    changed: dict[int, date] = field(default_factory=dict)  # instrument -> earliest change

    def touch(self, instrument_id: int, on: date) -> None:
        prev = self.changed.get(instrument_id)
        if prev is None or on < prev:
            self.changed[instrument_id] = on


def instrument_ref(ins: m.Instrument) -> InstrumentRef:
    kind: InstrumentKind = ins.kind  # type: ignore[assignment]
    return InstrumentRef(
        isin=ins.isin,
        ticker=ins.ticker,
        exchange_mic=ins.exchange_mic,
        currency=ins.currency,
        kind=kind,
    )


def _waits(src: m.InstrumentPriceSource, today: date) -> bool:
    """It failed several times in a row, and the wait until the next request is not over."""
    over = src.consecutive_failures - FAILURES_BEFORE_BACKOFF
    if over < 0 or src.last_attempt_on is None:
        return False
    return (today - src.last_attempt_on).days < min(2**over, MAX_BACKOFF_DAYS)


class SqlPriceService:
    def __init__(
        self,
        factory: sessionmaker[Session],
        http: GuardedHttpClient,
        keys: KeySource | None = None,
        *,
        today: Callable[[], date] | None = None,
        providers: Sequence[type[PriceProvider]] = PROVIDERS,
        fx_providers: Sequence[type[FxProvider]] = FX_PROVIDERS,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        """`now` is the time of the household, to know whether the daily job is still to come;
        with a fixed `today` and no `now`, it is until it runs."""
        self._factory = factory
        self._http = http
        self._keys = keys
        self._today = today or cfg.local_today_factory(factory)
        self._now = now or (self._local_now if today is None else None)
        self._providers: dict[str, PriceProvider] = {p.id: p(http) for p in providers}
        self._fx: dict[str, FxProvider] = {p.id: p(http) for p in fx_providers}
        # Last "download now" press: one key for the whole portfolio (None), one per instrument.
        self._last_manual_refresh: dict[int | None, datetime] = {}
        self._lock = asyncio.Lock()
        # What the daily job has asked, and on which day. Kept apart from `last_attempt_on` so that
        # a button pressed in the morning does not cancel the download of the evening. A restart
        # forgets it: at worst, one more request each, within the daily budget.
        self._job_asked: tuple[date, set[tuple[int, str]]] = (date.min, set())
        self._job_done: date | None = None  # the last day the job got to its end
        # (instrument, provider) -> (monotonic time, {symbol: currency}) of the last resolve
        self._candidates: dict[tuple[int, str], tuple[float, dict[str, str | None]]] = {}

    # ------------------------------------------------------------------ helpers

    def _local_now(self) -> datetime:
        with self._factory() as session:
            return datetime.now(cfg.zone(session))

    def _key(self, provider_id: str) -> ApiKey | None:
        return self._keys.get(provider_id) if self._keys is not None else None

    @staticmethod
    def _usage(session: Session, provider: str, today: date) -> m.ProviderUsage:
        row = session.get(m.ProviderUsage, (provider, today))
        if row is None:
            row = m.ProviderUsage(provider=provider, on_date=today, requests=0)
            session.add(row)
            session.flush()
        return row

    def _take_budget(
        self, provider: str, budget: int, run: _Run, n: int = 1, *, keep: int = 0
    ) -> bool:
        """Reserve `n` requests of today's budget (committed before any request is sent).

        The budget is the provider's code ceiling or the lower figure the administrator set
        for a small plan (`provider_daily_budget`). With `keep`, it refuses to go into the last
        `keep` requests: they are for the daily job.
        """
        with self._factory.begin() as session:
            if provider in PROVIDER_IDS:
                budget = min(budget, cfg.daily_budget(session, provider))
            usage = self._usage(session, provider, run.today)
            if usage.requests + n > budget:
                run.budget_exhausted.add(provider)
                return False
            if usage.requests + n > budget - keep:
                run.not_asked[provider] = "kept"
                return False
            usage.requests += n
        return True

    def _charge_extra(self, provider: str, run: _Run, sent_before: int, reserved: int) -> None:
        """Charge requests sent beyond the reservation (retries), so usage is the real count."""
        extra = self._http.requests_sent - sent_before - reserved
        if extra > 0:
            with self._factory.begin() as session:
                self._usage(session, provider, run.today).requests += extra

    def _exhaust(self, provider: str, budget: int, run: _Run) -> None:
        """The provider says the plan's quota is spent: send it nothing more today."""
        run.budget_exhausted.add(provider)
        with self._factory.begin() as session:
            usage = self._usage(session, provider, run.today)
            usage.requests = max(usage.requests, budget)

    def _disable_by_auth(self, provider: str, run: _Run) -> None:
        run.disabled_by_auth.add(provider)
        run.failures[provider] = "E_PROVIDER_AUTH"
        with self._factory.begin() as session:
            cfg.disable_provider(session, provider)
            write_audit(
                session.connection(),
                AuditAction.PROVIDER_DISABLED_AUTH,
                object_type="provider",
                detail={"provider": provider},
            )
        log_event(_log, logging.WARNING, "W_PROVIDER_DISABLED_AUTH", provider=provider)

    # ------------------------------------------------------------------ eligibility

    @staticmethod
    def open_units(session: Session, until: date) -> dict[int, Decimal]:
        totals: dict[int, Decimal] = defaultdict(Decimal)
        stmt = select(NotNullable(m.Movement.instrument_id), NotNullable(m.Movement.units)).where(
            m.Movement.instrument_id.is_not(None),
            m.Movement.units.is_not(None),
            m.Movement.trade_date <= until,
        )
        for instrument_id, units in session.execute(stmt):
            totals[instrument_id] += units
        return totals

    @staticmethod
    def _first_movement(session: Session) -> dict[int, date]:
        stmt = (
            select(NotNullable(m.Movement.instrument_id), func.min(m.Movement.trade_date))
            .where(m.Movement.instrument_id.is_not(None))
            .group_by(m.Movement.instrument_id)
        )
        return {i: d for i, d in session.execute(stmt)}

    @staticmethod
    def _last_price(session: Session, instrument_id: int, until: date) -> Decimal | None:
        return session.execute(
            select(m.Price.price)
            .where(
                m.Price.instrument_id == instrument_id,
                m.Price.on_date <= until,
                m.Price.needs_review.is_(False),
            )
            .order_by(m.Price.on_date.desc())
            .limit(1)
        ).scalar_one_or_none()

    # ------------------------------------------------------------------ refresh

    async def refresh(
        self,
        until: date,
        *,
        instrument_ids: frozenset[int] | None = None,
        manual: bool = False,
        history: bool = False,
    ) -> RefreshReport:
        """One refresh; runs never overlap. `manual` (the button) also asks manual-only ones;
        `history` also the instruments no longer held (see `_plan`)."""
        async with self._lock:
            return await self._refresh(until, instrument_ids, manual=manual, history=history)

    async def _refresh(
        self,
        until: date,
        instrument_ids: frozenset[int] | None,
        *,
        manual: bool,
        history: bool = False,
    ) -> RefreshReport:
        started = datetime.now(UTC)
        today = self._today()
        until = min(until, today)
        with self._factory.begin() as session:
            if not cfg.prices_auto(session):
                return RefreshReport(
                    started_at=started, finished_at=started, skipped="W_PRICES_OFF"
                )
            enabled = cfg.enabled_providers(session)
            if not manual:
                enabled -= cfg.manual_only_providers(session)
            by_hand_only = cfg.manual_only_providers(session)
            run = _Run(today=today, enabled=enabled, history=history, manual=manual)
        job_to_come = manual and self._job_to_come(today)
        plan: list[tuple[int, list[tuple[str, str, int]], date, date]] = []
        try:
            if instrument_ids is None:  # one instrument's button leaves the rates to "all"
                await self._refresh_fx(until, run, keep=1 if job_to_come else 0)
            plan = self._plan(until, instrument_ids, history=history)
            if job_to_come and not history:
                run.reserve = self._job_reserve(until, today, enabled - by_hand_only)
            for instrument_id, sources, start, end in plan:
                await self._refresh_instrument(instrument_id, sources, start, end, run)
            if not manual and instrument_ids is None:
                self._job_done = today
        finally:
            # Also on timeout or cancellation: every committed price invalidates the cache.
            self._invalidate(run)
        report = RefreshReport(
            started_at=started,
            finished_at=datetime.now(UTC),
            fetched=dict(run.fetched),
            fallbacks=run.fallbacks,
            flagged_for_review=run.flagged,
            failures=dict(run.failures),
            budget_exhausted=frozenset(run.budget_exhausted),
            disabled_by_auth=frozenset(run.disabled_by_auth),
            instruments=len(plan),
            asked=run.asked,
            not_asked=dict(run.not_asked),
        )
        total = sum(run.fetched.values())
        log_event(
            _log,
            logging.INFO,
            "QUOTES_REFRESHED",
            fetched=total,
            fallbacks=run.fallbacks,
            flagged=run.flagged,
            failures=len(run.failures),
        )
        return report

    async def refresh_now(
        self, until: date, instrument_id: int | None = None, *, history: bool = False
    ) -> RefreshReport:
        """The "Download now" buttons: same logic, each at most once every 5 minutes (SPEC 7.5).

        Without `instrument_id` it downloads every instrument and the exchange rates (the
        portfolio button); with it, only that instrument (the button of its page): pressing
        several in a row must not spend the daily budget of the ECB. The two limits are separate,
        so downloading several funds one after another is not held back, while the daily budget of
        each provider still applies. A button asks again what was already asked today (the price
        may have come out since), except with the requests that the daily job still needs.
        """
        if instrument_id is not None:
            with self._factory.begin() as session:
                if session.get(m.Instrument, instrument_id) is None:
                    raise ServiceError("E_NOT_FOUND")
        now = datetime.now(UTC)
        last = self._last_manual_refresh.get(instrument_id)
        if last is not None and now - last < REFRESH_NOW_INTERVAL:
            raise ServiceError("E_REFRESH_TOO_SOON")
        if self._lock.locked():
            raise ServiceError("E_REFRESH_RUNNING")
        self._last_manual_refresh = {
            k: t for k, t in self._last_manual_refresh.items() if now - t < REFRESH_NOW_INTERVAL
        }
        self._last_manual_refresh[instrument_id] = now
        ids = None if instrument_id is None else frozenset({instrument_id})
        return await self.refresh(until, instrument_ids=ids, manual=True, history=history)

    def _job_to_come(self, today: date) -> bool:
        """The daily job of today has not run yet: neither here nor before a restart."""
        if self._job_done == today:
            return False
        if self._now is None:
            return True
        with self._factory() as session:
            hour, minute = cfg.daily_job_time(session)
        now = self._now()
        latest = 60 * hour + minute + JOB_WINDOW_MINUTES
        return 60 * now.hour + now.minute <= latest

    def _job_reserve(self, until: date, today: date, providers: frozenset[str]) -> dict[str, int]:
        """Requests the daily job may still need today from each provider."""
        done = self._asked_by_job(today)
        out: dict[str, int] = defaultdict(int)
        plan = self._plan(until, None)
        with self._factory.begin() as session:
            for instrument_id, sources, _start, _end in plan:
                for provider_id, _symbol, _priority in sources:
                    if (
                        provider_id in providers
                        and (instrument_id, provider_id) not in done
                        and not _waits(self._source_row(session, instrument_id, provider_id), today)
                    ):
                        out[provider_id] += 1
        return out

    def _asked_by_job(self, today: date) -> set[tuple[int, str]]:
        if self._job_asked[0] != today:
            self._job_asked = (today, set())
        return self._job_asked[1]

    def _plan(
        self, until: date, instrument_ids: frozenset[int] | None, *, history: bool = False
    ) -> list[tuple[int, list[tuple[str, str, int]], date, date]]:
        """Instruments to query, with their sources and the range to ask for.

        The stalest first (the oldest last price; never priced at all before anything), then by
        value (highest first, never revealed): with a small daily budget every instrument gets its
        turn, and each request brings the whole range since its last price, so no day is lost.
        ``history`` (the one-off button, SPEC 7.5) also asks the instruments no longer held, from
        their first to their last movement, for the past evolution."""
        with self._factory.begin() as session:
            units = self.open_units(session, until)
            first = self._first_movement(session)
            last_move = self._last_movement(session) if history else {}
            stmt = select(m.Instrument).where(
                m.Instrument.pricing == Pricing.AUTO, m.Instrument.archived_at.is_(None)
            )
            plan: list[tuple[date, Decimal, int, list[tuple[str, str, int]], date, date]] = []
            for ins in session.scalars(stmt):
                if instrument_ids is not None and ins.id not in instrument_ids:
                    continue
                held = units.get(ins.id, Decimal(0)) != 0
                end = until
                history_only = False
                if not held and not ins.watch:
                    if ins.id not in last_move:
                        continue  # PRE-I3: no request without an open position or watch
                    # Whole calendar years: the provider must not learn when it was bought or sold.
                    history_only = True
                    end = min(until, date(last_move[ins.id].year, 12, 31))
                sources = [
                    (s.provider, s.provider_symbol, s.priority)
                    for s in session.scalars(
                        select(m.InstrumentPriceSource)
                        .where(
                            m.InstrumentPriceSource.instrument_id == ins.id,
                            m.InstrumentPriceSource.confirmed_at.is_not(None),
                            m.InstrumentPriceSource.enabled.is_(True),
                        )
                        .order_by(m.InstrumentPriceSource.priority)
                    )
                    if s.provider in self._providers
                ]
                if not sources:
                    continue
                start = first.get(ins.id) or (until - timedelta(days=WATCH_HISTORY_DAYS))
                if history_only:
                    start = date(start.year, 1, 1)
                last = self._last_price(session, ins.id, until) or Decimal(0)
                value = abs(units.get(ins.id, Decimal(0)) * last)
                newest = self._newest_price_date(session, ins.id, until) or date.min
                plan.append((newest, -value, ins.id, sources, start, end))
        plan.sort(key=lambda p: (p[0], p[1], p[2]))
        return [(i, s, start, end) for _, _, i, s, start, end in plan]

    @staticmethod
    def _last_movement(session: Session) -> dict[int, date]:
        stmt = (
            select(NotNullable(m.Movement.instrument_id), func.max(m.Movement.trade_date))
            .where(m.Movement.instrument_id.is_not(None))
            .group_by(m.Movement.instrument_id)
        )
        return {i: d for i, d in session.execute(stmt)}

    @staticmethod
    def _newest_price_date(session: Session, instrument_id: int, until: date) -> date | None:
        return session.execute(
            select(func.max(m.Price.on_date)).where(
                m.Price.instrument_id == instrument_id, m.Price.on_date <= until
            )
        ).scalar_one_or_none()

    def _source_row(
        self, session: Session, instrument_id: int, provider: str
    ) -> m.InstrumentPriceSource:
        row = session.get(m.InstrumentPriceSource, (instrument_id, provider))
        if row is None:  # pragma: no cover - deleted while running
            raise ServiceError("E_SOURCE_GONE")
        return row

    def _may_request(self, instrument_id: int, provider: str, run: _Run) -> bool:
        if (
            provider not in run.enabled
            or provider in run.disabled_by_auth
            or provider in run.budget_exhausted
        ):
            return False
        with self._factory.begin() as session:
            src = self._source_row(session, instrument_id, provider)
            if not run.manual and (instrument_id, provider) in self._asked_by_job(run.today):
                return False  # the job: at most one request per instrument, provider and day
            if _waits(src, run.today):
                run.not_asked.setdefault(provider, "waiting")
                return False
        return True

    def _keep(self, instrument_id: int, provider: str, run: _Run) -> int:
        """What a button leaves for the daily job when it asks the same again on the same day."""
        with self._factory.begin() as session:
            asked = self._source_row(session, instrument_id, provider).last_attempt_on
        return run.reserve.get(provider, 0) if asked == run.today else 0

    async def _fetch_source(
        self,
        instrument_id: int,
        provider_id: str,
        symbol: str,
        start: date,
        until: date,
        run: _Run,
    ) -> list[PriceQuote] | None:
        provider = self._providers[provider_id]
        if not self._may_request(instrument_id, provider_id, run):
            return None
        try:
            key = self._key(provider_id) if provider.needs_api_key else None
        except Exception as exc:  # noqa: BLE001 - a damaged key file must not stop the run
            code = exc.code if isinstance(exc, KeyStoreError) else "E_KEYS_INVALID"
            run.failures.setdefault(provider_id, code)
            log_event(_log, logging.ERROR, code, exc_type=type(exc).__name__)
            return None
        if provider.needs_api_key and key is None:
            run.failures[provider_id] = "E_PROVIDER_NO_KEY"
            return None
        if provider.max_history_days is not None:
            start = max(start, until - timedelta(days=provider.max_history_days))
        if start > until:
            return None  # nothing to ask (a sold instrument already priced up to its end)
        keep = self._keep(instrument_id, provider_id, run)
        if not self._take_budget(provider_id, provider.daily_request_budget, run, keep=keep):
            return None
        run.asked += 1
        if not run.manual:
            self._asked_by_job(run.today).add((instrument_id, provider_id))
        sent_before = self._http.requests_sent
        with self._factory.begin() as session:
            src = self._source_row(session, instrument_id, provider_id)
            again = src.last_attempt_on == run.today and src.consecutive_failures > 0
            src.last_attempt_on = run.today
            currency = session.get(m.Instrument, instrument_id).currency  # type: ignore[union-attr]
        error: str | None = None
        quotes: list[PriceQuote] = []
        try:
            quotes = await provider.fetch(symbol, currency, start, until, key)
            for q in quotes:  # defence in depth: every provider already checks this
                if q.currency != currency:
                    raise ProviderError("E_PROVIDER_CURRENCY")
                if q.on < start or q.on > until or q.on > run.today:
                    raise ProviderError("E_PROVIDER_DATE")
                check_price(q.price)
        except ProviderAuthError:
            self._disable_by_auth(provider_id, run)
            error = "E_PROVIDER_AUTH"
        except ProviderError as exc:
            error = exc.code
        except Exception as exc:  # noqa: BLE001 - one bad response must not stop the run
            error = "E_PROVIDER_INTERNAL"
            log_event(_log, logging.ERROR, "E_PROVIDER_INTERNAL", exc_type=type(exc).__name__)
        with self._factory.begin() as session:
            src = self._source_row(session, instrument_id, provider_id)
            if error is None:
                src.consecutive_failures = 0
                src.last_error = None
                src.reload_from = None
                if quotes:
                    src.last_ok_on = max(q.on for q in quotes)
            else:
                if not again:  # one a day: insisting with a button must not stop the daily job
                    src.consecutive_failures += 1
                src.last_error = error
        self._charge_extra(provider_id, run, sent_before, 1)
        if error == "E_PROVIDER_QUOTA":
            self._exhaust(provider_id, provider.daily_request_budget, run)
        if error is not None:
            run.failures.setdefault(provider_id, error)
            log_event(_log, logging.WARNING, "W_PROVIDER_FAILED", provider=provider_id, error=error)
            return None
        return quotes

    def _write(
        self,
        instrument_id: int,
        provider_id: str,
        priority: int,
        quotes: Iterable[PriceQuote],
        run: _Run,
        *,
        only: frozenset[date] | None = None,
    ) -> int:
        written = 0
        with self._factory.begin() as session:
            ins = session.get(m.Instrument, instrument_id)
            if ins is None:  # pragma: no cover - deleted while running
                return 0
            batch = [q for q in sorted(quotes, key=lambda q: q.on) if only is None or q.on in only]
            force = False
            if batch and not self._has_prices(session, instrument_id, provider_id):
                # A new source: check its first quote against the nearest price of any other
                # source; if it is off, its whole history waits for review (SPEC 7.2, PRE-T4).
                ref = nearest_other_price(session, instrument_id, batch[0].on, provider_id)
                force = deviates(batch[0].price, ref)
            for q in batch:
                result = write_price(
                    session,
                    ins,
                    q.on,
                    q.price,
                    source=PriceSourceKind.PROVIDER,
                    provider=provider_id,
                    priority=priority,
                    fill_only=only is not None,
                    force_review=force,
                )
                if result.outcome in (WriteOutcome.NEW, WriteOutcome.REPLACED):
                    written += 1
                    run.fetched[provider_id] += 1
                    run.touch(instrument_id, q.on)
                    if result.needs_review:
                        run.flagged += 1
        return written

    @staticmethod
    def _has_prices(session: Session, instrument_id: int, provider_id: str) -> bool:
        return (
            session.execute(
                select(m.Price.on_date)
                .where(m.Price.instrument_id == instrument_id, m.Price.provider == provider_id)
                .limit(1)
            ).first()
            is not None
        )

    def _range_start(self, instrument_id: int, provider_id: str, first: date) -> date:
        with self._factory.begin() as session:
            oldest, last = session.execute(
                select(func.min(m.Price.on_date), func.max(m.Price.on_date)).where(
                    m.Price.instrument_id == instrument_id, m.Price.provider == provider_id
                )
            ).one()
            reload_from = self._source_row(session, instrument_id, provider_id).reload_from
        if last is None:
            return first  # new source: full history back to the first movement
        if oldest > first + timedelta(days=BACKFILL_SLACK_DAYS):
            # Older movements were imported after the first download: complete the history in
            # the same single request (a provider that has nothing older answers what it has).
            return first
        start = minus_business_days(last, RELOAD_BUSINESS_DAYS)
        if reload_from is not None:  # symbol changed or a CSV rollback left gaps
            start = min(start, reload_from)
        return max(first, start)

    def _missing(self, instrument_id: int, start: date, until: date) -> list[date]:
        with self._factory.begin() as session:
            have = set(
                session.scalars(
                    select(m.Price.on_date).where(
                        m.Price.instrument_id == instrument_id,
                        m.Price.on_date >= start,
                        m.Price.on_date <= until,
                    )
                )
            )
        return [d for d in business_days(start, until) if d not in have]

    async def _refresh_instrument(
        self,
        instrument_id: int,
        sources: list[tuple[str, str, int]],
        first: date,
        until: date,
        run: _Run,
    ) -> None:
        if run.manual and not any(provider in run.enabled for provider, *_ in sources):
            run.not_asked.update({provider: "disabled" for provider, *_ in sources})
        primary, fallbacks = sources[0], sources[1:]
        provider_id, symbol, priority = primary
        start = self._range_start(instrument_id, provider_id, first)
        quotes = await self._fetch_source(instrument_id, provider_id, symbol, start, until, run)
        if quotes:
            self._write(instrument_id, provider_id, priority, quotes, run)
        if not fallbacks:
            return  # no implicit fallback: nothing else learns this instrument (D-19)
        # Gaps only (D-19, PRE-D2): when the primary answered, today is not a gap yet (a fund's
        # value comes a day later), but an earlier business day is: a primary that answers with
        # late prices must not leave the instrument without them (1.1.2). Its own price replaces
        # the one of the fallback when it comes.
        end = until
        if quotes:
            end = max(minus_business_days(until, 1), *(q.on for q in quotes))
        missing = self._missing(instrument_id, start, end)
        for fb_provider, fb_symbol, fb_priority in fallbacks:
            missing = self._not_asked(instrument_id, fb_provider, missing)
            if not missing:
                continue
            fb_quotes = await self._fetch_source(
                instrument_id, fb_provider, fb_symbol, missing[0], missing[-1], run
            )
            if not fb_quotes:
                continue
            run.fallbacks += self._write(
                instrument_id, fb_provider, fb_priority, fb_quotes, run, only=frozenset(missing)
            )
            missing = self._missing(instrument_id, start, end)

    def _not_asked(self, instrument_id: int, provider_id: str, days: list[date]) -> list[date]:
        """Drop days a fallback was already asked about (a holiday stays a gap; ask once). The
        days after the newest price of all are no holiday: nobody has published them yet, and a
        fallback may be late as well (1.1.2)."""
        if not days:
            return days
        with self._factory.begin() as session:
            src = self._source_row(session, instrument_id, provider_id)
            asked, ok = src.last_attempt_on, src.last_error is None
            newest = self._newest_price_date(session, instrument_id, date.max)
        if asked is None or not ok or newest is None:
            return days
        known = min(newest, minus_business_days(asked, 2))  # late values: the last two days too
        return [d for d in days if d > known]

    # ------------------------------------------------------------------ exchange rates

    async def _refresh_fx(self, until: date, run: _Run, *, keep: int = 0) -> None:
        with self._factory.begin() as session:
            base = cfg.base_currency(session)
            currencies = {
                c
                for (c,) in session.execute(
                    select(m.Instrument.currency).where(m.Instrument.archived_at.is_(None))
                )
            }
            for column in (
                m.Account.currency,
                m.Movement.currency,
                m.Asset.currency,
                m.Loan.currency,
            ):
                currencies |= set(session.scalars(select(column).distinct()))
            currencies.add(base)
            currencies.discard("EUR")
            starts = [
                session.scalar(select(func.min(column)))
                for column in (m.Movement.trade_date, m.Asset.acquired_on, m.Loan.signed_on)
            ]
            first = min((d for d in starts if d is not None), default=None)
            stored: dict[str, tuple[date, date]] = {
                c: (low, high)
                for c, low, high in session.execute(
                    select(
                        m.FxRate.currency,
                        func.min(m.FxRate.on_date),
                        func.max(m.FxRate.on_date),
                    )
                    .where(m.FxRate.source == FxSource.ECB)
                    .group_by(m.FxRate.currency)
                )
            }
        # the earliest day a rate is needed; some days earlier, so that a weekend has one
        needed = first or (until - timedelta(days=WATCH_HISTORY_DAYS))
        needed = max(needed, FIRST_ECB_DAY)
        margin = timedelta(days=FX_MARGIN_DAYS)
        if not currencies:
            return
        for fx_id, provider in self._fx.items():
            if fx_id not in run.enabled:
                continue
            behind = [
                c
                for c in currencies
                if c not in stored or (first is not None and stored[c][0] > needed)
            ]
            # `behind`: a new currency, or an earlier movement than the stored rates
            start = (needed if behind else min(stored[c][1] for c in currencies)) - margin
            if start > until:
                continue
            if not self._take_budget(fx_id, provider.daily_request_budget, run, keep=keep):
                continue
            sent_before = self._http.requests_sent
            try:
                quotes = await provider.fetch(frozenset(currencies), start, until)
            except ProviderAuthError:
                self._charge_extra(fx_id, run, sent_before, 1)
                self._disable_by_auth(fx_id, run)
                continue
            except ProviderError as exc:
                self._charge_extra(fx_id, run, sent_before, 1)
                run.failures.setdefault(fx_id, exc.code)
                log_event(
                    _log, logging.WARNING, "W_PROVIDER_FAILED", provider=fx_id, error=exc.code
                )
                continue
            except Exception as exc:  # noqa: BLE001 - one bad response must not stop the run
                self._charge_extra(fx_id, run, sent_before, 1)
                run.failures.setdefault(fx_id, "E_PROVIDER_INTERNAL")
                log_event(_log, logging.ERROR, "E_PROVIDER_INTERNAL", exc_type=type(exc).__name__)
                continue
            self._charge_extra(fx_id, run, sent_before, 1)
            self._write_fx(fx_id, quotes, start, until, run)

    def _write_fx(
        self, fx_id: str, quotes: list[FxQuote], start: date, until: date, run: _Run
    ) -> None:
        changed_from: date | None = None
        with self._factory.begin() as session:
            for q in quotes:
                if q.on < start or q.on > until or q.on > run.today:
                    continue
                row = session.get(m.FxRate, (q.currency, q.on))
                if row is None:
                    session.add(
                        m.FxRate(
                            currency=q.currency,
                            on_date=q.on,
                            per_eur=q.per_eur,
                            source=FxSource.ECB,
                        )
                    )
                elif row.source == FxSource.ECB and row.per_eur != q.per_eur:
                    row.per_eur = q.per_eur
                else:
                    continue
                run.fetched[fx_id] += 1
                changed_from = q.on if changed_from is None else min(changed_from, q.on)
            session.flush()
        if changed_from is not None:
            run.touch(0, changed_from)  # 0 = every account (exchange rates)

    # ------------------------------------------------------------------ cache

    def _invalidate(self, run: _Run) -> None:
        if not run.changed:
            return
        repo = SqlLedgerRepository(self._factory)
        with self._factory.begin() as session:
            if 0 in run.changed:
                accounts = frozenset(session.scalars(select(m.Account.id)))
                repo_from = min(run.changed.values())
                groups = [(accounts, repo_from)]
            else:
                groups = []
                for instrument_id, on in run.changed.items():
                    accounts = frozenset(
                        session.scalars(
                            select(m.Movement.account_id)
                            .where(m.Movement.instrument_id == instrument_id)
                            .distinct()
                        )
                    )
                    groups.append((accounts, on))
        for accounts, on in groups:
            if accounts:
                repo.invalidate_cache(accounts, on)

    # ------------------------------------------------------------------ sources

    async def resolve_source(
        self, instrument_id: int, provider: str, actor: Actor
    ) -> Sequence[SymbolCandidate]:
        """Ask only this provider for candidates (D-19); sends only the ISIN or the ticker."""
        cfg.require_admin(actor)
        prov = self._providers.get(provider)
        if prov is None:
            raise ServiceError("E_PROVIDER_UNKNOWN")
        with self._factory.begin() as session:
            if provider not in cfg.enabled_providers(session):
                raise ServiceError("E_PROVIDER_DISABLED")
            ins = session.get(m.Instrument, instrument_id)
            if ins is None:
                raise ServiceError("E_NOT_FOUND")
            ref = instrument_ref(ins)
        if not prov.supports(ref):
            raise ServiceError("E_PROVIDER_UNSUPPORTED")
        code: str | None = None
        key: ApiKey | None = None
        try:
            key = self._key(provider) if prov.needs_api_key else None
        except KeyStoreError as exc:
            code = exc.code
        if code is not None:
            raise ServiceError(code)
        if prov.needs_api_key and key is None:
            raise ServiceError("E_PROVIDER_NO_KEY")
        run = _Run(today=self._today(), enabled=frozenset({provider}))
        if not self._take_budget(provider, prov.daily_request_budget, run, prov.resolve_requests):
            raise ServiceError("E_PROVIDER_BUDGET")
        sent_before = self._http.requests_sent
        error: str | None = None
        found: list[SymbolCandidate] = []
        try:
            found = list(await prov.resolve(ref, key))[:20]
        except ProviderAuthError:
            error = "E_PROVIDER_AUTH"
        except ProviderError as exc:
            error = exc.code
        except Exception as exc:  # noqa: BLE001 - always a closed code for the caller
            error = "E_PROVIDER_INTERNAL"
            log_event(_log, logging.ERROR, "E_PROVIDER_INTERNAL", exc_type=type(exc).__name__)
        self._charge_extra(provider, run, sent_before, prov.resolve_requests)
        if error == "E_PROVIDER_AUTH":
            self._disable_by_auth(provider, run)
        elif error == "E_PROVIDER_QUOTA":
            self._exhaust(provider, prov.daily_request_budget, run)
        if error is not None:
            raise ServiceError(error)
        self._candidates[(instrument_id, provider)] = (
            time.monotonic(),
            {c.provider_symbol: c.currency for c in found},
        )
        return found

    def set_source(
        self,
        instrument_id: int,
        provider: str,
        symbol: str,
        priority: int | None,
        actor: Actor,
        *,
        _confirm: bool = False,
    ) -> None:
        """Create or edit a source. A new or changed symbol is left unconfirmed (PRE-T4)."""
        cfg.require_admin(actor)
        if provider not in self._providers:
            raise ServiceError("E_PROVIDER_UNKNOWN")
        try:
            require_symbol(symbol)
        except ProviderError:
            raise ServiceError("E_SYMBOL_INVALID") from None
        if priority is not None and not 1 <= priority <= 9:
            raise ServiceError("E_PRIORITY_INVALID")
        dropped: date | None = None
        with acting_as(actor), self._factory.begin() as session:
            ins = session.get(m.Instrument, instrument_id)
            if ins is None:
                raise ServiceError("E_NOT_FOUND")
            if not self._providers[provider].supports(instrument_ref(ins)):
                raise ServiceError("E_PROVIDER_UNSUPPORTED")
            others = {
                r.priority: r.provider
                for r in session.scalars(
                    select(m.InstrumentPriceSource).where(
                        m.InstrumentPriceSource.instrument_id == instrument_id,
                        m.InstrumentPriceSource.provider != provider,
                    )
                )
            }
            if priority is None:
                priority = self._default_priority(session, ins, provider, others)
            elif priority in others:
                raise ServiceError("E_PRIORITY_TAKEN")
            row = session.get(m.InstrumentPriceSource, (instrument_id, provider))
            if row is None:
                session.add(
                    m.InstrumentPriceSource(
                        instrument_id=instrument_id,
                        provider=provider,
                        provider_symbol=symbol,
                        priority=priority,
                        enabled=True,
                        consecutive_failures=0,
                    )
                )
            else:
                if row.provider_symbol != symbol:
                    row.provider_symbol = symbol
                    row.confirmed_at = None
                    row.confirmed_by = None
                    row.last_attempt_on = None
                    row.reload_from = None
                    row.consecutive_failures = 0
                    row.last_error = None
                    # The old symbol's prices go: the new one is a new source, downloaded from
                    # the first movement and checked like one (PRE-T4).
                    old = list(
                        session.scalars(
                            select(m.Price).where(
                                m.Price.instrument_id == instrument_id,
                                m.Price.provider == provider,
                            )
                        )
                    )
                    for price_row in old:
                        session.delete(price_row)
                    if old:
                        dropped = min(p.on_date for p in old)
                row.priority = priority
            if _confirm:  # same transaction: never a created but half-confirmed source
                session.flush()
                row = self._source_row(session, instrument_id, provider)
                row.confirmed_at = utc_now_text()
                row.confirmed_by = f"{actor.kind}:{actor.id}" if actor.id else actor.kind
        if dropped is not None:
            SqlLedgerRepository(self._factory).invalidate_cache(
                self._accounts_of(instrument_id), dropped
            )

    @staticmethod
    def _default_priority(
        session: Session, ins: m.Instrument, provider: str, taken: dict[int, str]
    ) -> int:
        """The provider's place in the order for the instrument's kind (SPEC 7.2), if free."""
        order = cfg.provider_priority(session).get(ins.kind, [])
        wanted = order.index(provider) + 1 if provider in order else len(order) + 1
        for p in [wanted, *range(1, 10)]:
            if 1 <= p <= 9 and p not in taken:
                return p
        raise ServiceError("E_PRIORITY_TAKEN")

    def confirm_source(
        self, instrument_id: int, provider: str, symbol: str, priority: int | None, actor: Actor
    ) -> None:
        """The administrator confirms the match after seeing name, currency and last price.

        Only a candidate of a recent `resolve_source` for this instrument and provider can be
        confirmed, and its currency must be the instrument's; a candidate without a currency is
        accepted only from a provider that checks the currency of every quote it returns.
        """
        cfg.require_admin(actor)
        seen = self._candidates.get((instrument_id, provider))
        if seen is None or time.monotonic() - seen[0] > CANDIDATE_TTL_SECONDS:
            raise ServiceError("E_SOURCE_NOT_RESOLVED")
        if symbol not in seen[1]:
            raise ServiceError("E_SOURCE_NOT_RESOLVED")
        currency = seen[1][symbol]
        with self._factory.begin() as session:
            ins = session.get(m.Instrument, instrument_id)
            if ins is None:
                raise ServiceError("E_NOT_FOUND")
            expected = ins.currency
        if currency is None:
            if not self._providers[provider].checks_currency:
                raise ServiceError("E_SOURCE_CURRENCY")
        elif currency != expected:
            raise ServiceError("E_SOURCE_CURRENCY")
        self.set_source(instrument_id, provider, symbol, priority, actor, _confirm=True)

    def set_manual(self, instrument_id: int, on: date, price: Decimal, actor: Actor) -> None:
        cfg.require_admin(actor)
        try:
            value = check_price(price)
        except ProviderError:
            raise ServiceError("E_PRICE_INVALID") from None
        if on > self._today():
            raise ServiceError("E_DATE_FUTURE")
        with acting_as(actor), self._factory.begin() as session:
            ins = session.get(m.Instrument, instrument_id)
            if ins is None:
                raise ServiceError("E_NOT_FOUND")
            write_price(session, ins, on, value, source=PriceSourceKind.MANUAL)
        SqlLedgerRepository(self._factory).invalidate_cache(self._accounts_of(instrument_id), on)

    def accept_review(
        self, instrument_id: int, on: date, actor: Actor, *, through: date | None = None
    ) -> int:
        """Accept prices held in `needs_review` (then used for valuation).

        `through` accepts every held price from `on` to that date at once: a real jump (a split,
        a new source) usually holds a whole run of days. Returns how many were accepted.
        """
        cfg.require_admin(actor)
        last = through or on
        with acting_as(actor), self._factory.begin() as session:
            rows = list(
                session.scalars(
                    select(m.Price).where(
                        m.Price.instrument_id == instrument_id,
                        m.Price.on_date >= on,
                        m.Price.on_date <= last,
                        m.Price.needs_review.is_(True),
                    )
                )
            )
            if not rows:
                raise ServiceError("E_NOT_FOUND")
            for row in rows:
                row.needs_review = False
        SqlLedgerRepository(self._factory).invalidate_cache(self._accounts_of(instrument_id), on)
        return len(rows)

    def _accounts_of(self, instrument_id: int) -> frozenset[int]:
        with self._factory.begin() as session:
            return frozenset(
                session.scalars(
                    select(m.Movement.account_id)
                    .where(m.Movement.instrument_id == instrument_id)
                    .distinct()
                )
            )
