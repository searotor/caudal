"""Background jobs on APScheduler (SPEC 7.5, 9, criterion 9-8c).

* ``daily``: exchange rates and prices (the existing ``DailyJob``), then maintenance (expired
  previews, expired sessions, audit retention), the ``daily_account_value`` cache up to today
  (SPEC 5.9) and the change hooks (summary, MQTT).
* ``BulkJobs``: the category bulk application as one job at a time with a time limit; the UI
  polls ``GET /categories/rules/apply/status/{job_id}``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Final

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy import delete
from sqlalchemy.orm import Session, sessionmaker

from app.api.errors import ApiError
from app.auth.sessions import SessionStore
from app.cashflow.categories import BulkOptions, BulkPreview, Categories
from app.cashflow.errors import CashflowDomainError
from app.core.types import SYSTEM_ACTOR, Actor
from app.db import models as m
from app.imports.service import Importer
from app.logging import log_event
from app.prices import settings as cfg
from app.prices.scheduler import JITTER_SECONDS, DailyJob
from app.wealth.indices import IndicesService

_log = logging.getLogger("caudal.jobs")
BULK_MAX_SECONDS: Final = 90.0  # above the service's own 60 s budget
KEEP_JOBS: Final = 20
DAILY_ID: Final = "caudal-daily-maintenance"


@dataclass
class JobStatus:
    job_id: str
    state: str  # queued | running | done | failed
    created_at: datetime
    scanned: int | None = None
    changed: int | None = None
    code: str | None = None  # closed error code when failed
    extra: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "state": self.state,
            "scanned": self.scanned,
            "changed": self.changed,
            "error": self.code,
        }


class BulkJobs:
    """The category bulk application as a background job (one at a time)."""

    def __init__(
        self,
        scheduler: AsyncIOScheduler,
        categories: Categories,
        on_change: Callable[[], None],
    ) -> None:
        self._scheduler = scheduler
        self._categories = categories
        self._on_change = on_change
        self._jobs: OrderedDict[str, JobStatus] = OrderedDict()

    def _busy(self) -> bool:
        return any(j.state in {"queued", "running"} for j in self._jobs.values())

    def submit(self, options: BulkOptions, fingerprint: str, actor: Actor) -> JobStatus:
        if self._busy():
            raise ApiError(409, "E_BULK_BUSY")
        job_id = secrets.token_hex(8)
        status = JobStatus(job_id, "queued", datetime.now(UTC))
        self._jobs[job_id] = status
        while len(self._jobs) > KEEP_JOBS:
            self._jobs.popitem(last=False)
        preview = BulkPreview(options, 0, 0, {}, fingerprint)
        self._scheduler.add_job(
            self._run,
            "date",
            run_date=datetime.now(UTC),
            args=[job_id, preview, actor],
            id=f"bulk-{job_id}",
            max_instances=1,
            misfire_grace_time=300,
        )
        return status

    def status(self, job_id: str) -> JobStatus | None:
        return self._jobs.get(job_id)

    async def _run(self, job_id: str, preview: BulkPreview, actor: Actor) -> None:
        status = self._jobs.get(job_id)
        if status is None:
            return
        status.state = "running"
        try:
            result = await asyncio.wait_for(
                asyncio.to_thread(self._categories.bulk_confirm, preview, actor),
                timeout=BULK_MAX_SECONDS,
            )
        except CashflowDomainError as exc:
            status.state, status.code = "failed", exc.code
        except TimeoutError:
            status.state, status.code = "failed", "E_BULK_TIMEOUT"
        except PermissionError:
            status.state, status.code = "failed", "E_FORBIDDEN"
        except Exception as exc:  # noqa: BLE001 - a job never kills the scheduler
            status.state, status.code = "failed", "E_INTERNAL"
            log_event(_log, logging.ERROR, "E_BULK_JOB", exc_type=type(exc).__name__)
        else:
            status.state = "done"
            status.scanned, status.changed = result.scanned, result.changed
            self._on_change()


class Maintenance:
    """The daily job: prices, then housekeeping, then the change hooks."""

    def __init__(
        self,
        factory: sessionmaker[Session],
        daily: DailyJob,
        importer: Importer,
        sessions: SessionStore | None,
        on_change: Callable[[], None],
        refresh_cache: Callable[[], int] | None = None,
        indices: IndicesService | None = None,
        expire_copies: Callable[[], None] | None = None,
        save_months: Callable[[], int] | None = None,
        follow_bills: Callable[[], int] | None = None,
    ) -> None:
        self._factory = factory
        self._daily = daily
        self._importer = importer
        self._sessions = sessions
        self._on_change = on_change
        self._refresh_cache = refresh_cache
        self._indices = indices
        self._expire_copies = expire_copies
        self._save_months = save_months
        self._follow_bills = follow_bills

    async def run(self) -> None:
        await self._daily.run()
        await self._refresh_indices()
        await asyncio.to_thread(self._housekeeping)
        await asyncio.to_thread(self._keep_months)  # it writes: before the values are stored
        await asyncio.to_thread(self._fill_cache)
        self._on_change()

    async def _refresh_indices(self) -> None:
        """Price indices of the enabled sources, at most weekly (SPEC 7.6)."""
        if self._indices is None:
            return
        try:
            await self._indices.refresh(SYSTEM_ACTOR, force=False)
        except Exception as exc:  # noqa: BLE001 - a source never stops the daily job
            log_event(_log, logging.ERROR, "E_INDEX_JOB", exc_type=type(exc).__name__)

    def _keep_months(self) -> None:
        """The new texts of the bills the user joined (SPEC 16.3.15) and the plan of the finished
        months of the budget (SPEC 16.3.5)."""
        for job in (self._follow_bills, self._save_months):
            if job is None:
                continue
            try:
                job()
            except Exception as exc:  # noqa: BLE001 - the next run does what is missing
                log_event(_log, logging.ERROR, "E_BUDGET_JOB", exc_type=type(exc).__name__)

    def _fill_cache(self) -> None:
        if self._refresh_cache is None:
            return
        try:
            self._refresh_cache()
        except Exception as exc:  # noqa: BLE001 - the cache is refilled lazily on the next read
            log_event(_log, logging.ERROR, "CACHE_REFRESH_FAILED", exc_type=type(exc).__name__)

    def _housekeeping(self) -> None:
        if self._expire_copies is not None:
            self._expire_copies()  # logs and never raises
        try:
            self._importer.expire_previews()
            if self._sessions is not None:
                self._sessions.purge_expired()
            with self._factory.begin() as session:
                days = _audit_retention_days(session)
                cutoff = (datetime.now(UTC) - timedelta(days=days)).strftime(
                    "%Y-%m-%dT%H:%M:%S.%f"
                )[:-3] + "Z"
                session.execute(delete(m.AuditLog).where(m.AuditLog.at < cutoff))
        except Exception as exc:  # noqa: BLE001 - housekeeping never stops the daily job
            log_event(_log, logging.ERROR, "E_HOUSEKEEPING", exc_type=type(exc).__name__)

    def schedule(self, scheduler: AsyncIOScheduler) -> None:
        with self._factory.begin() as session:
            hour, minute = cfg.daily_job_time(session)
        trigger = CronTrigger(
            hour=hour, minute=minute, timezone=self._daily.zone(), jitter=JITTER_SECONDS
        )
        scheduler.add_job(
            self.run,
            trigger,
            id=DAILY_ID,
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=3600,
        )
        log_event(_log, logging.INFO, "DAILY_MAINTENANCE_SCHEDULED", hour=hour, minute=minute)


def _audit_retention_days(session: Session) -> int:
    row = session.get(m.Setting, "audit_retention_days")
    value = None if row is None else json.loads(row.value)
    return value if isinstance(value, int) and 30 <= value <= 3650 else 730
