"""House price index sources (SPEC 7.6): constant requests, local filtering, hostile responses,
confirmation, review and refresh. Every response is invented; nothing touches the network."""

from __future__ import annotations

import asyncio
import importlib.util
import json
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.api.jobs import Maintenance
from app.core.types import SYSTEM_ACTOR
from app.db import models as m
from app.db.engine import create_db_engine, make_session_factory, upgrade_to_head
from app.prices import settings as cfg
from app.prices.http import TIMEOUT_SECONDS, GuardedHttpClient
from app.prices.registry import allowed_hosts
from app.prices.types import ProviderError
from app.wealth.errors import WealthError
from app.wealth.indices import INDEX_REFRESH_DAYS, IndicesService

_SPEC = importlib.util.spec_from_file_location(
    "demo_wealth", Path(__file__).resolve().parents[2] / "demo" / "wealth.py"
)
assert _SPEC is not None
assert _SPEC.loader is not None
demo = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(demo)

TODAY = datetime.now(UTC).date()
YEAR = TODAY.year - 1


class Source:
    """A fake of the three services; `bodies` can be changed between calls."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.status = 200
        self.bodies = {
            "servicios.ine.es": demo.ine_response(YEAR),
            "ec.europa.eu": demo.eurostat_response(YEAR),
            "www.fhfa.gov": demo.fhfa_response(YEAR),
        }

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        host = request.url.host
        kind = "text/csv" if host == "www.fhfa.gov" else "application/json"
        return httpx.Response(
            self.status, content=self.bodies[host], headers={"Content-Type": kind}
        )

    def client(self) -> GuardedHttpClient:
        async def no_sleep(_s: float) -> None:
            return None

        return GuardedHttpClient(
            allowed_hosts(),
            transport=httpx.MockTransport(self.handle),
            sleep=no_sleep,
            pause=(0, 0),
            retries=0,
        )


@pytest.fixture
def factory(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    engine = create_db_engine(tmp_path / "idx.db")
    upgrade_to_head(engine)
    yield make_session_factory(engine)
    engine.dispose()


def enable(factory: sessionmaker[Session], provider: str) -> None:
    with factory.begin() as session:
        cfg.enable_provider(session, provider, SYSTEM_ACTOR)


def run(coro: Any) -> Any:
    return asyncio.run(coro)


@pytest.mark.parametrize(
    ("source", "provider", "code", "points"),
    [
        ("ine", "ine_hpi", "ABC1", 2),
        ("eurostat", "eurostat_hpi", "XX.TOTAL", 2),
        ("fhfa", "fhfa_hpi", "monthly.purchase-only.ZZ_1", 2),
    ],
)
def test_search_then_confirm(
    factory: sessionmaker[Session], source: str, provider: str, code: str, points: int
) -> None:
    fake = Source()
    service = IndicesService(factory, fake.client())
    with pytest.raises(WealthError, match="E_PROVIDER_DISABLED"):
        run(service.search(source, "invented", SYSTEM_ACTOR))
    assert fake.requests == []  # off by default: nothing leaves
    enable(factory, provider)
    needle = {"ine": "ABC", "eurostat": "XX", "fhfa": "ZZ_1"}[source]
    found = run(service.search(source, needle, SYSTEM_ACTOR))
    assert code in {c["code"] for c in found}
    series_id = run(service.confirm(source, code, SYSTEM_ACTOR))
    assert len(fake.requests) == 1  # the searched table is reused
    sent = str(fake.requests[0].url)
    assert needle not in sent
    assert code not in sent
    assert service.detail(SYSTEM_ACTOR, series_id)["total"] == points
    with pytest.raises(WealthError, match="E_DUPLICATE"):
        run(service.confirm(source, code, SYSTEM_ACTOR))
    with pytest.raises(WealthError, match="E_SERIES_CODE"):
        run(service.confirm(source, "../x", SYSTEM_ACTOR))


@pytest.mark.parametrize(
    ("provider", "source", "host", "body"),
    [
        ("ine_hpi", "ine", "servicios.ine.es", b'{"not": "a list"}'),
        ("ine_hpi", "ine", "servicios.ine.es", b"[" * 40 + b"]" * 40),
        (
            "ine_hpi",
            "ine",
            "servicios.ine.es",
            json.dumps(
                [{"COD": "A", "FK_Unidad": 133, "Nombre": "n", "Data": [
                    {"Anyo": 2025, "FK_Periodo": 19, "Valor": -1}]}]
            ).encode(),
        ),
        ("eurostat_hpi", "eurostat", "ec.europa.eu", b'{"class": "dataset"}'),
        ("fhfa_hpi", "fhfa", "www.fhfa.gov", b"wrong,header\n1,2\n"),
    ],
)  # fmt: skip
def test_hostile_responses_are_refused(
    factory: sessionmaker[Session], provider: str, source: str, host: str, body: bytes
) -> None:
    fake = Source()
    fake.bodies[host] = body
    enable(factory, provider)
    with pytest.raises(ProviderError) as error:
        run(IndicesService(factory, fake.client()).search(source, "a", SYSTEM_ACTOR))
    assert error.value.code.startswith("E_PROVIDER_")


def test_response_size_limit_is_applied(factory: sessionmaker[Session]) -> None:
    fake = Source()
    fake.bodies["ec.europa.eu"] = b"[" + b" " * (17 * 1024 * 1024) + b"]"
    enable(factory, "eurostat_hpi")
    with pytest.raises(ProviderError):
        run(IndicesService(factory, fake.client()).search("eurostat", "a", SYSTEM_ACTOR))


def test_refresh_reviews_jumps_and_keeps_manual_points(factory: sessionmaker[Session]) -> None:
    fake = Source()
    enable(factory, "ine_hpi")
    service = IndicesService(factory, fake.client())
    series_id = run(service.confirm("ine", "ABC1", SYSTEM_ACTOR))
    service.set_point(series_id, date(YEAR, 1, 1), Decimal(99), SYSTEM_ACTOR)
    fake.bodies["servicios.ine.es"] = demo.ine_response(YEAR, "200")  # +100 %: waits for review
    report = run(service.refresh(SYSTEM_ACTOR, force=True))
    assert report.sources["ine_hpi"]["review"] == 1
    detail = service.detail(SYSTEM_ACTOR, series_id)
    assert {p["origin"] for p in detail["points"]} == {"manual", "download"}
    assert detail["last_value"] == "99.000000"  # the flagged point is not used
    on = detail["review"][0]["date"]
    service.review_point(series_id, on, True, SYSTEM_ACTOR)
    assert service.detail(SYSTEM_ACTOR, series_id)["last_value"] == "200.000000"
    # not due again for a week; forced refresh is limited to one every five minutes
    assert run(service.refresh(SYSTEM_ACTOR, force=False)).sources == {}
    with pytest.raises(WealthError, match="E_REFRESH_TOO_SOON"):
        run(service.refresh(SYSTEM_ACTOR, force=True))


def test_budget_and_auth_failure(factory: sessionmaker[Session]) -> None:
    fake = Source()
    enable(factory, "ine_hpi")
    service = IndicesService(factory, fake.client())
    for _ in range(6):
        run(service.search("ine", "zz", SYSTEM_ACTOR))
    assert len(fake.requests) == 1  # searches reuse the recent table
    for _ in range(3):
        service._table = None  # as after TABLE_CACHE_TTL
        run(service.search("ine", "zz", SYSTEM_ACTOR))
    service._table = None
    with pytest.raises(WealthError, match="E_PROVIDER_QUOTA"):
        run(service.search("ine", "zz", SYSTEM_ACTOR))
    enable(factory, "fhfa_hpi")
    fake.status = 403
    with pytest.raises(ProviderError):
        run(service.search("fhfa", "zz", SYSTEM_ACTOR))
    with factory() as session:
        assert "fhfa_hpi" not in cfg.enabled_providers(session)
        actions = list(session.scalars(select(m.AuditLog.action)))
    assert "provider.disabled_auth" in actions


@pytest.mark.parametrize(
    ("source", "provider", "url", "params"),
    [
        (
            "ine",
            "ine_hpi",
            "https://servicios.ine.es/wstempus/js/ES/DATOS_TABLA/80270",
            {"nult": "120"},
        ),
        (
            "eurostat",
            "eurostat_hpi",
            "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/prc_hpi_q",
            {"format": "JSON", "unit": "I15_Q", "lang": "EN"},
        ),
        ("fhfa", "fhfa_hpi", "https://www.fhfa.gov/hpi/download/monthly/hpi_master.csv", {}),
    ],
)
def test_requests_are_constant(
    factory: sessionmaker[Session],
    source: str,
    provider: str,
    url: str,
    params: dict[str, str],
) -> None:
    fake = Source()
    enable(factory, provider)
    run(IndicesService(factory, fake.client()).search(source, "secret", SYSTEM_ACTOR))
    [request] = fake.requests
    assert request.method == "GET"
    assert str(request.url.copy_with(query=None)) == url
    assert dict(request.url.params) == params


@pytest.mark.parametrize(
    ("source", "provider", "code", "expected"),
    [
        ("ine", "ine_hpi", "ABC1", [(1, "100"), (4, "102.5")]),
        ("eurostat", "eurostat_hpi", "XX.TOTAL", [(1, "100"), (4, "101.5")]),
        ("fhfa", "fhfa_hpi", "monthly.purchase-only.ZZ_1", [(1, "100"), (2, "101")]),
    ],
)
def test_converted_points(
    factory: sessionmaker[Session],
    source: str,
    provider: str,
    code: str,
    expected: list[tuple[int, str]],
) -> None:
    enable(factory, provider)
    series_id = run(IndicesService(factory, Source().client()).confirm(source, code, SYSTEM_ACTOR))
    with factory() as session:
        stored = session.execute(
            select(m.ValueIndex.on_date, m.ValueIndex.value)
            .where(m.ValueIndex.series_id == series_id)
            .order_by(m.ValueIndex.on_date)
        ).all()
    assert [(d, v) for d, v in stored] == [(date(YEAR, mo, 1), Decimal(v)) for mo, v in expected]


def _age_usage(factory: sessionmaker[Session], days: int) -> None:
    with factory.begin() as session:
        for usage in session.scalars(select(m.ProviderUsage)).all():
            session.add(
                m.ProviderUsage(
                    provider=usage.provider,
                    on_date=usage.on_date - timedelta(days=days),
                    requests=usage.requests,
                )
            )
            session.delete(usage)


def test_daily_job_and_the_global_switch(factory: sessionmaker[Session]) -> None:
    fake = Source()
    enable(factory, "ine_hpi")
    service = IndicesService(factory, fake.client())
    run(service.confirm("ine", "ABC1", SYSTEM_ACTOR))
    fake.requests.clear()
    job = SimpleNamespace(_indices=service)
    run(Maintenance._refresh_indices(job))  # type: ignore[arg-type]
    assert fake.requests == []  # asked today: not due
    _age_usage(factory, INDEX_REFRESH_DAYS)
    service._table = None
    with factory.begin() as session:
        cfg.set_prices_auto(session, False, SYSTEM_ACTOR)
    run(Maintenance._refresh_indices(job))  # type: ignore[arg-type]
    with pytest.raises(WealthError, match="E_PROVIDER_DISABLED"):
        run(service.search("ine", "abc", SYSTEM_ACTOR))
    assert run(service.refresh(SYSTEM_ACTOR, force=True)).sources == {}
    assert fake.requests == []  # prices_auto = false: nothing leaves, even with active series
    with factory.begin() as session:
        cfg.set_prices_auto(session, True, SYSTEM_ACTOR)
    run(Maintenance._refresh_indices(job))  # type: ignore[arg-type]
    assert len(fake.requests) == 1


@pytest.mark.parametrize(
    "row",
    [
        {"Anyo": 2025, "FK_Periodo": 19, "Valor": "12.5"},
        {"Anyo": 1700, "FK_Periodo": 19, "Valor": 1},
        {"Anyo": TODAY.year + 5, "FK_Periodo": 19, "Valor": 1},
    ],
    ids=["not-a-number", "too-old", "future"],
)
def test_bad_values_and_dates(factory: sessionmaker[Session], row: dict[str, Any]) -> None:
    fake = Source()
    entry = {"COD": "A", "FK_Unidad": 133, "Nombre": "n", "Data": [row]}
    fake.bodies["servicios.ine.es"] = json.dumps([entry]).encode()
    enable(factory, "ine_hpi")
    with pytest.raises(ProviderError):
        run(IndicesService(factory, fake.client()).confirm("ine", "A", SYSTEM_ACTOR))
    with factory() as session:
        assert session.scalar(select(m.ValueSeries.id)) is None


def test_redirect_and_slow_answers_are_refused(factory: sessionmaker[Session]) -> None:
    assert TIMEOUT_SECONDS == 15.0
    seen: list[str] = []

    async def no_sleep(_s: float) -> None:
        return None

    def redirect(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.host)
        return httpx.Response(302, headers={"Location": "https://elsewhere.invalid/x"})

    async def slow(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(1)
        return httpx.Response(200, content=b"[]")

    enable(factory, "ine_hpi")
    for handler, code in ((redirect, "E_PROVIDER_REDIRECT"), (slow, "E_PROVIDER_TIMEOUT")):
        http = GuardedHttpClient(
            allowed_hosts(),
            transport=httpx.MockTransport(handler),
            sleep=no_sleep,
            pause=(0, 0),
            retries=0,
            timeout=0.05,
        )
        with pytest.raises(ProviderError) as error:
            run(IndicesService(factory, http).search("ine", "a", SYSTEM_ACTOR))
        assert error.value.code == code
    assert seen == ["servicios.ine.es"]  # the redirect was not followed
