"""The sensors take the calculation of the Summary: same figures, movements read once."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import func, select, update

from app.api.summary import SummaryService
from app.core.types import SYSTEM_ACTOR
from app.db import models as m
from app.db.repository import SqlLedgerRepository
from app.mqtt.payloads import format_percent
from app.mqtt.snapshot import AggregateSnapshot, build_snapshot
from tests.golden import figures, households


@pytest.fixture(scope="module")
def home(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[figures.Application, date]]:
    folder = tmp_path_factory.mktemp("shared")
    document, today = households.small_document(folder / "demo")
    households.write_database(document, folder / "small.db", today)
    with figures.application(folder / "small.db", folder / "data", today) as app:
        yield app, today


def _change(app: figures.Application) -> None:
    """Data written and the daily values of an account emptied, as after an import."""
    services = app.services
    with services.factory.begin() as session:
        session.execute(update(m.Holder).values(display_name=m.Holder.display_name))
        account = session.scalars(select(m.Movement.account_id).limit(1)).one()
        first = session.scalars(select(func.min(m.Movement.trade_date))).one()
    SqlLedgerRepository(services.factory).invalidate_cache([account], first)
    services.data_changed()


def _published(snapshot: AggregateSnapshot) -> AggregateSnapshot:
    """The return of the year with the decimals of its sensor. The Summary computes it from the
    stored daily values, which keep 4 decimals: it moves in the eighth digit."""
    assert snapshot.ytd_twr_pct is not None
    return replace(snapshot, ytd_twr_pct=Decimal(format_percent(snapshot.ytd_twr_pct)))


def test_the_sensors_say_the_same_with_the_calculation_of_the_summary(
    home: tuple[figures.Application, date],
) -> None:
    app, today = home
    services = app.services
    assert services.mqtt is not None
    alone = _published(build_snapshot(services.factory, today=lambda: today))
    _change(app)
    for _time in range(2):  # it computes, as before a visit; then it finds it made
        assert _published(services.mqtt._snapshot(services.factory)) == alone


def test_after_a_visit_the_sensors_read_no_movements(
    home: tuple[figures.Application, date], monkeypatch: pytest.MonkeyPatch
) -> None:
    app, _today = home
    services = app.services
    assert services.mqtt is not None
    load = SqlLedgerRepository._load_movements
    loads: list[int] = []

    def counted(*args: Any, **kwargs: Any) -> Any:
        loads.append(1)
        return load(*args, **kwargs)

    monkeypatch.setattr(SqlLedgerRepository, "_load_movements", staticmethod(counted))
    _change(app)
    shown = services.summary.summary(SYSTEM_ACTOR)
    assert loads == [1]
    snapshot = services.mqtt._snapshot(services.factory)
    assert loads == [1]
    assert snapshot.net_worth == shown["net_worth"]
    assert snapshot.liquidity == shown["liquidity"]
    assert snapshot.last_month_savings == shown["savings"]["last_month"]


def test_two_that_ask_at_once_compute_once(
    home: tuple[figures.Application, date], monkeypatch: pytest.MonkeyPatch
) -> None:
    app, _today = home
    summary = app.services.summary
    _change(app)
    building, go_on = threading.Event(), threading.Event()
    build = SummaryService._build
    built: list[int] = []

    def slow(self: SummaryService, today: date) -> Any:
        built.append(1)
        building.set()
        assert go_on.wait(20)
        return build(self, today)

    monkeypatch.setattr(SummaryService, "_build", slow)
    found: list[Any] = []
    threads = [
        threading.Thread(target=lambda: found.append(summary.engine(SYSTEM_ACTOR)))
        for _ in range(3)
    ]
    for thread in threads:
        thread.start()
    assert building.wait(20)
    go_on.set()
    for thread in threads:
        thread.join(60)
    assert len(built) == 1
    assert len(found) == 3
    assert len({id(x) for x in found}) == 1


def test_a_write_while_waiting_is_not_missed(
    home: tuple[figures.Application, date], monkeypatch: pytest.MonkeyPatch
) -> None:
    app, _today = home
    summary = app.services.summary
    _change(app)
    build = SummaryService._build
    built: list[int] = []

    def with_a_write(self: SummaryService, today: date) -> Any:
        engine = build(self, today)
        if not built:
            _change(app)
        built.append(1)
        return engine

    monkeypatch.setattr(SummaryService, "_build", with_a_write)
    first = summary.engine(SYSTEM_ACTOR)
    assert summary.engine(SYSTEM_ACTOR) is not first
    assert len(built) == 2


def test_without_a_rate_the_sensors_compute_by_themselves(
    home: tuple[figures.Application, date],
) -> None:
    app, today = home
    factory = app.services.factory
    asked: list[date] = []

    def missing(day: date) -> None:
        asked.append(day)

    alone = build_snapshot(factory, today=lambda: today)
    assert build_snapshot(factory, today=lambda: today, household=missing) == alone
    assert asked == [today]
