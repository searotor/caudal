"""Daily job (SPEC 7.5): exchange rates → prices → cache invalidation.

APScheduler runs it at `daily_job_time` in the configured zone, with a random window and a total
time limit, outside the request thread. Missing network never stops the application: failures
are recorded in the `RefreshReport`. MQTT publication and purges join this job in later phases.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy.orm import Session, sessionmaker

from app.logging import log_event
from app.prices import settings as cfg
from app.prices.service import SqlPriceService
from app.prices.types import RefreshReport

_log = logging.getLogger("caudal.prices.job")

JITTER_SECONDS = 1800  # random window of up to 30 minutes
MAX_JOB_SECONDS = 1800.0
JOB_ID = "caudal-daily"


class DailyJob:
    def __init__(
        self,
        factory: sessionmaker[Session],
        service: SqlPriceService,
        *,
        max_seconds: float = MAX_JOB_SECONDS,
        today: Callable[[ZoneInfo], datetime] | None = None,
    ) -> None:
        self._factory = factory
        self._service = service
        self._max_seconds = max_seconds
        self._now = today or (lambda tz: datetime.now(tz))
        self._lock = asyncio.Lock()
        self.last_report: RefreshReport | None = None

    def zone(self) -> ZoneInfo:
        with self._factory() as session:
            return cfg.zone(session)

    async def run(self) -> RefreshReport | None:
        """One run; never raises. Concurrent runs are skipped (idempotent anyway)."""
        if self._lock.locked():
            return None
        async with self._lock:
            try:
                until = self._now(self.zone()).date()
                report = await asyncio.wait_for(
                    self._service.refresh(until), timeout=self._max_seconds
                )
            except TimeoutError:
                log_event(_log, logging.WARNING, "W_DAILY_JOB_TIMEOUT")
                return None
            except Exception as exc:  # noqa: BLE001 - the job must never kill the scheduler
                log_event(_log, logging.ERROR, "E_DAILY_JOB", exc_type=type(exc).__name__)
                return None
            self.last_report = report
            return report

    def schedule(self, scheduler: AsyncIOScheduler) -> None:
        with self._factory.begin() as session:
            hour, minute = cfg.daily_job_time(session)
        trigger = CronTrigger(hour=hour, minute=minute, timezone=self.zone(), jitter=JITTER_SECONDS)
        scheduler.add_job(
            self.run,
            trigger,
            id=JOB_ID,
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=3600,
        )
        log_event(_log, logging.INFO, "DAILY_JOB_SCHEDULED", hour=hour, minute=minute)


def start_scheduler(job: DailyJob) -> AsyncIOScheduler:
    """Start the scheduler in the running event loop. Works offline: nothing runs at start."""
    scheduler = AsyncIOScheduler(timezone=UTC)
    job.schedule(scheduler)
    scheduler.start()
    return scheduler
