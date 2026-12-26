"""One definition for the summary and the sensors (criterion 6, review 5 I1/I8, m10)."""

from __future__ import annotations

import threading
from datetime import date
from decimal import Decimal
from pathlib import Path

from sqlalchemy.orm import Session, sessionmaker

from app.api.summary import SummaryService
from app.cashflow.service import CashflowService
from app.core.types import SYSTEM_ACTOR, MovementType
from app.db import models as m
from app.mqtt.payloads import config_topic, format_money, state_value
from app.mqtt.sensors import load_config
from app.mqtt.snapshot import build_snapshot
from tests.imports.cashflow_support import add_movements
from tests.mqtt.conftest import TODAY
from tests.mqtt.test_service import Rig, enable

D = Decimal


def _deposit(factory: sessionmaker[Session], maturity: date) -> None:
    with factory.begin() as s:
        inst = s.query(m.Institution).one()
        row = m.Account(
            institution_id=inst.id, name="Deposit", type=m.AccountType.TERM_DEPOSIT,
            currency="EUR", cash_tracking=True, counts_as_liquidity=False, maturity_on=maturity,
        )  # fmt: skip
        s.add(row)
        s.flush()
        account_id = row.id
    env = type("Env", (), {"factory": factory})
    add_movements(
        env,  # type: ignore[arg-type]
        [{"account": account_id, "day": "2025-03-20", "amount": "1000",
          "type": MovementType.CONTRIBUTION}],
    )  # fmt: skip


def _summary(factory: sessionmaker[Session]) -> dict[str, object]:
    cashflow = CashflowService(factory, today=lambda: TODAY)
    return SummaryService(factory, cashflow, today=lambda: TODAY).summary(SYSTEM_ACTOR)


def test_summary_and_sensors_agree_with_a_deposit_inside_the_horizon(
    world: sessionmaker[Session],
) -> None:
    _deposit(world, date(2025, 9, 1))
    summary = _summary(world)
    snap = build_snapshot(world, today=lambda: TODAY)
    with world() as s:
        config = load_config(s)
    assert snap.liquidity == summary["liquidity"]
    assert snap.planned_expenses_horizon == summary["planned_expenses_horizon"]
    assert state_value("liquidity", snap, config) == format_money(
        D(str(summary["liquidity"])), config.rounding
    )
    cash_only = D(2500 * 3 - 900 * 3)
    assert summary["liquidity"] == cash_only + D(1000)  # the deposit counts: matures in 5 months
    savings = summary["savings"]
    assert isinstance(savings, dict)
    assert snap.last_month_savings == savings["last_month"]
    assert snap.savings_rate_12m == (
        None if savings["rate_12m"] is None else savings["rate_12m"] * 100
    )


def test_a_deposit_beyond_the_horizon_is_left_out_of_both(world: sessionmaker[Session]) -> None:
    _deposit(world, date(2027, 1, 1))
    summary = _summary(world)
    snap = build_snapshot(world, today=lambda: TODAY)
    assert snap.liquidity == summary["liquidity"] == D(2500 * 3 - 900 * 3)


def test_the_horizon_setting_moves_both(world: sessionmaker[Session]) -> None:
    _deposit(world, date(2025, 9, 1))
    with world.begin() as s:
        s.merge(m.Setting(key="liquidity_horizon_months", value="2"))
    summary = _summary(world)
    snap = build_snapshot(world, today=lambda: TODAY)
    assert snap.liquidity == summary["liquidity"] == D(2500 * 3 - 900 * 3)  # deposit too far
    assert snap.planned_expenses_horizon == summary["planned_expenses_horizon"] == D(120)


def test_no_categorizable_data_is_unknown_in_both(factory: sessionmaker[Session]) -> None:
    summary = _summary(factory)
    snap = build_snapshot(factory, today=lambda: TODAY)
    savings = summary["savings"]
    assert isinstance(savings, dict)
    assert savings["last_month"] is None and snap.last_month_savings is None


def test_archived_holders_are_not_in_the_summary_nor_the_sensors(
    world: sessionmaker[Session],
) -> None:
    with world.begin() as s:
        ben = s.query(m.Holder).filter_by(sensor_slug="ben").one()
        ben.archived_at = "2025-04-01T00:00:00.000Z"
    summary = _summary(world)
    allocation = summary["allocation"]
    assert isinstance(allocation, dict)
    assert set(allocation["holder"]) == {"Ana"}
    snap = build_snapshot(world, today=lambda: TODAY)
    assert set(snap.net_worth_by_holder) == {"ana"}
    assert snap.archived_holder_slugs == {"ben"}


def test_an_archived_holder_sensor_is_retired_after_a_restart(
    world: sessionmaker[Session], tmp_path: Path
) -> None:
    enable(world, '["net_worth","net_worth_ben"]')
    with world.begin() as s:
        s.query(m.Holder).filter_by(sensor_slug="ben").one().archived_at = "2025-04-01T00:00:00Z"
    rig = Rig(world, tmp_path)  # a fresh publisher: it remembers nothing it published before
    rig.service.start()
    rig.service.publish_now()
    iid = (tmp_path / "install_id").read_text()
    sent = [(x.topic, x.payload, x.retain) for x in rig.transport.sent]
    assert (config_topic(iid, "net_worth_ben"), b"", True) in sent
    assert not any(t == config_topic(iid, "net_worth_ben") and p for t, p, _r in sent)


def test_notify_change_does_not_wait_for_a_running_snapshot(
    world: sessionmaker[Session], tmp_path: Path
) -> None:
    enable(world)
    rig = Rig(world, tmp_path)
    rig.service.start()
    inside, release = threading.Event(), threading.Event()
    real = rig.service._snapshot

    def slow(factory: sessionmaker[Session]):  # type: ignore[no-untyped-def]
        inside.set()
        assert release.wait(10)
        return real(factory)

    rig.service._snapshot = slow
    worker = threading.Thread(target=rig.service.publish_now)
    worker.start()
    try:
        assert inside.wait(10)
        done = threading.Event()
        threading.Thread(target=lambda: (rig.service.notify_change(), done.set())).start()
        assert done.wait(2), "notify_change blocked behind the snapshot"
    finally:
        release.set()
        worker.join(10)
    assert any(x.topic.endswith("/state") or x.payload for x in rig.transport.sent)
