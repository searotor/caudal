"""Daily job (SPEC 7.5; criterion 5: works offline)."""

from __future__ import annotations

import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy.orm import Session, sessionmaker

from app.core.types import SYSTEM_ACTOR
from app.db import models as m
from app.prices import settings as cfg
from app.prices.scheduler import JOB_ID, DailyJob, start_scheduler
from app.prices.service import SqlPriceService
from tests.prices.fakes import FakeMarket


def offline_service(factory: sessionmaker[Session]) -> tuple[SqlPriceService, FakeMarket]:
    mk = FakeMarket()

    def offline(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline", request=req)

    mk.override = offline
    return SqlPriceService(factory, mk.client(retries=0)), mk


def test_job_runs_offline_without_raising(factory: sessionmaker[Session]) -> None:
    with factory.begin() as s:
        s.add(m.Setting(key="base_currency", value='"USD"'))  # forces an ECB request
    svc, mk = offline_service(factory)
    job = DailyJob(factory, svc)
    report = asyncio.run(job.run())
    assert report is not None
    assert report.failures == {"ecb": "E_PROVIDER_NETWORK"}
    assert mk.requests


def test_scheduler_starts_offline_at_the_configured_time(factory: sessionmaker[Session]) -> None:
    with factory.begin() as s:
        s.add(m.Setting(key="daily_job_time", value='"07:15"'))
        s.add(m.Setting(key="timezone", value='"Europe/Madrid"'))
        cfg.enable_provider(s, "ecb", SYSTEM_ACTOR)
    svc, mk = offline_service(factory)
    job = DailyJob(factory, svc)

    async def main() -> None:
        scheduler = start_scheduler(job)
        try:
            trigger = scheduler.get_job(JOB_ID).trigger
            fields = {f.name: str(f) for f in trigger.fields}
            assert fields["hour"] == "7"
            assert fields["minute"] == "15"
            assert str(trigger.timezone) == "Europe/Madrid"
            assert trigger.jitter == 1800
        finally:
            scheduler.shutdown(wait=False)

    asyncio.run(main())
    assert mk.requests == []  # nothing runs at start


def test_job_uses_the_local_date(factory: sessionmaker[Session]) -> None:
    svc, _ = offline_service(factory)
    seen: list[ZoneInfo] = []

    def now(tz: ZoneInfo) -> datetime:
        seen.append(tz)
        return datetime(2025, 12, 31, 23, 0, tzinfo=tz)

    asyncio.run(DailyJob(factory, svc, today=now).run())
    assert seen
    assert str(seen[0]) == "UTC"
