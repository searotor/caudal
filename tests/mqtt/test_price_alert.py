"""The price-move alert: a binary sensor with aggregate attributes (no instrument identity)."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.db import models as m
from app.mqtt.payloads import attributes_topic, config_topic, state_topic
from app.mqtt.publisher import MqttSensorPublisher
from app.mqtt.sensors import DEFAULT_MOVE_PCT, DEFAULT_SENSORS, MqttConfig, load_config
from app.mqtt.snapshot import build_snapshot
from tests.mqtt.conftest import SENTINELS, TODAY, FakeTransport

D = Decimal
ID = "0123456789abcdef"


def add_prices(
    factory: sessionmaker[Session], instrument_id: int, rows: list[tuple[date, str, bool]]
) -> None:
    with factory.begin() as s:
        for day, price, review in rows:
            s.add(
                m.Price(
                    instrument_id=instrument_id, on_date=day, price=D(price), currency="EUR",
                    source=m.PriceSourceKind.IMPORT, needs_review=review,
                    fetched_at="2026-12-20T00:00:00Z",
                )
            )  # fmt: skip


def fund_id(factory: sessionmaker[Session]) -> int:
    with factory() as s:
        return s.scalars(select(m.Instrument.id).where(m.Instrument.isin == "QZ0000000042")).one()


def run(
    factory: sessionmaker[Session], up: str = "5", down: str = "5"
) -> tuple[str, dict[str, object], FakeTransport]:
    snap = build_snapshot(factory, today=lambda: TODAY)
    transport = FakeTransport()
    config = MqttConfig(True, frozenset({"price_alert"}), None, "es", D(up), D(down))
    pub = MqttSensorPublisher(transport, ID, config, {})
    pub.publish_discovery(snap)
    pub.publish_state(snap)
    by = {x.topic: x for x in transport.sent}
    state = by[state_topic(ID, "price_alert")].payload.decode()
    attrs = json.loads(by[attributes_topic(ID, "price_alert")].payload)
    return state, attrs, transport


def test_no_previous_price_is_off(world: sessionmaker[Session]) -> None:
    state, attrs, _ = run(world)  # the fixture has a single price
    assert (state, attrs) == ("OFF", {"count": 0})


def test_rise_exactly_on_the_threshold_is_on(world: sessionmaker[Session]) -> None:
    add_prices(world, fund_id(world), [(date(2025, 4, 9), "37.275", False)])  # +5% of 35.50
    # 35.50 is the older price: latest is 37.275, previous 35.50 -> +5.00
    state, attrs, _ = run(world)
    assert state == "ON"
    assert attrs == {"change_pct": "5", "count": 1, "direction": "up"}
    assert run(world, up="5.01")[0] == "OFF"


def test_fall_on_the_threshold_and_directions_are_independent(
    world: sessionmaker[Session],
) -> None:
    add_prices(world, fund_id(world), [(date(2025, 4, 9), "33.725", False)])  # -5%
    state, attrs, _ = run(world)
    assert state == "ON" and attrs["direction"] == "down" and attrs["change_pct"] == "-5"
    assert run(world, down="5.01")[0] == "OFF"
    assert run(world, up="1", down="0")[0] == "OFF"  # falls are off
    assert run(world, up="0", down="1")[0] == "ON"  # rises off, falls on


def test_zero_disables_both_directions(world: sessionmaker[Session]) -> None:
    add_prices(world, fund_id(world), [(date(2025, 4, 9), "70", False)])  # +97%
    assert run(world, up="0", down="0")[0] == "OFF"
    assert run(world, up="0", down="5")[0] == "OFF"


def test_needs_review_prices_are_ignored(world: sessionmaker[Session]) -> None:
    fid = fund_id(world)
    add_prices(world, fid, [(date(2025, 4, 9), "70", True)])  # pending review: no move
    assert run(world)[0] == "OFF"
    add_prices(world, fid, [(date(2025, 4, 10), "35.60", False)])  # +0.28% vs the valid one
    assert run(world)[0] == "OFF"


def test_discovery_and_privacy(world: sessionmaker[Session]) -> None:
    add_prices(world, fund_id(world), [(date(2025, 4, 9), "70", False)])
    _, _, transport = run(world)
    topic = config_topic(ID, "price_alert")
    assert topic == f"homeassistant/binary_sensor/caudal_{ID}/price_alert/config"
    sent = {x.topic: x for x in transport.sent}
    body = json.loads(sent[topic].payload)
    assert sent[topic].retain is True
    assert body["json_attributes_topic"] == f"caudal/{ID}/price_alert/attributes"
    assert body["payload_on"] == "ON" and body["name"] in (
        "Alerta de precio",
        "Price alert",
    )  # catalog pending
    assert not sent[state_topic(ID, "price_alert")].retain
    assert not sent[attributes_topic(ID, "price_alert")].retain
    blob = b"".join(x.payload + x.topic.encode() for x in transport.sent)
    for sentinel in SENTINELS:
        assert sentinel.encode() not in blob


def test_disabling_retires_the_binary_sensor(world: sessionmaker[Session]) -> None:
    snap = build_snapshot(world, today=lambda: TODAY)
    transport = FakeTransport()
    pub = MqttSensorPublisher(transport, ID, MqttConfig(True, frozenset(), None, "es"), {})
    pub.publish_discovery(snap)
    retired = [x for x in transport.sent if x.topic == config_topic(ID, "price_alert")]
    assert retired and retired[0].payload == b"" and retired[0].retain


@pytest.mark.parametrize(
    ("raw", "expected"),
    [('"7.5"', D("7.5")), ('"0"', D(0)), ('"100"', D(100)), ('"101"', DEFAULT_MOVE_PCT),
     ('"-1"', DEFAULT_MOVE_PCT), ('"1.234"', DEFAULT_MOVE_PCT), ("7", DEFAULT_MOVE_PCT)],
)  # fmt: skip
def test_load_config_thresholds(world: sessionmaker[Session], raw: str, expected: Decimal) -> None:
    with world.begin() as s:
        s.add(m.Setting(key="mqtt_price_move_up_pct", value=raw))
    with world() as s:
        cfg = load_config(s)
    assert cfg.move_up_pct == expected and cfg.move_down_pct == DEFAULT_MOVE_PCT


def test_attribute_keys_are_exact_and_the_percent_is_a_whole_number(
    world: sessionmaker[Session],
) -> None:
    add_prices(world, fund_id(world), [(date(2025, 4, 9), "37.9", False)])  # +6.76%
    _, attrs, _ = run(world)
    assert set(attrs) == {"change_pct", "count", "direction"}
    assert attrs["change_pct"] == "7"
    off = run(world, up="50", down="50")[1]
    assert set(off) == {"count"}


def test_price_alert_is_off_by_default() -> None:
    assert "price_alert" not in DEFAULT_SENSORS
