"""Phase 5 criteria 4c, 6 and 9-5b: what MQTT publishes (SPEC 11, THREAT_MODEL 4.7)."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.core.calc import Calculator
from app.core.types import Scope, ScopeKind
from app.db import models as m
from app.db.repository import SqlLedgerRepository
from app.mqtt.payloads import (
    HA_STATUS_TOPIC,
    config_topic,
    format_money,
    format_percent,
    state_topic,
    status_topic,
)
from app.mqtt.publisher import MqttSensorPublisher, is_ha_online
from app.mqtt.sensors import (
    DEFAULT_SENSORS,
    SAVINGS_KEYS,
    SENSORS,
    MqttConfig,
    load_config,
)
from app.mqtt.snapshot import AggregateSnapshot, build_snapshot
from tests.mqtt.conftest import SENTINELS, TODAY, FakeTransport

D = Decimal
ALL_KEYS = frozenset({s.key for s in SENSORS} | {"net_worth_ana", "net_worth_ben"})
ID = "0123456789abcdef"


def snapshot(world: sessionmaker[Session]) -> AggregateSnapshot:
    return build_snapshot(world, today=lambda: TODAY)


def publish(
    world: sessionmaker[Session], sensors: frozenset[str], rounding: int | None = None
) -> tuple[FakeTransport, AggregateSnapshot]:
    snap = snapshot(world)
    transport = FakeTransport()
    config = MqttConfig(True, sensors, rounding, "es")
    publisher = MqttSensorPublisher(transport, ID, config, {"ana": "Ana", "ben": "Ben"})
    publisher.publish_discovery(snap)
    publisher.publish_state(snap)
    return transport, snap


def states(transport: FakeTransport) -> dict[str, str]:
    prefix = f"caudal/{ID}/"
    return {
        msg.topic.removeprefix(prefix).removesuffix("/state"): msg.payload.decode()
        for msg in transport.sent
        if msg.topic.endswith("/state")
    }


# ------------------------------------------------------------------ defaults (criterion 4c)


def test_defaults_are_disabled_and_savings_and_holders_are_off(
    factory: sessionmaker[Session],
) -> None:
    with factory() as s:
        config = load_config(s)
    assert config.enabled is False
    assert config.sensors == DEFAULT_SENSORS
    assert not config.sensors & SAVINGS_KEYS
    assert SAVINGS_KEYS == {
        "last_month_savings",
        "savings_rate_12m",
        "price_alert",
        "net_worth_total",
        "loans_outstanding",
        "days_to_rate_review",
    }
    assert not any(k.startswith("net_worth_") for k in config.sensors)


def test_settings_are_read_and_malformed_values_fall_back(
    factory: sessionmaker[Session],
) -> None:
    with factory.begin() as s:
        s.add_all(
            [
                m.Setting(key="mqtt_enabled", value="true"),
                m.Setting(key="mqtt_sensors", value='["net_worth","net_worth_ana","Bad Key",7]'),
                m.Setting(key="mqtt_rounding", value='"100"'),
            ]
        )
    with factory() as s:
        config = load_config(s)
    assert config == MqttConfig(True, frozenset({"net_worth", "net_worth_ana"}), 100, "es")
    with factory.begin() as s:
        s.merge(m.Setting(key="mqtt_rounding", value='"7"'))
        s.merge(m.Setting(key="mqtt_enabled", value='"yes"'))
    with factory() as s:
        config = load_config(s)
    assert config.rounding is None
    assert config.enabled is False


def test_only_active_keys_are_published_states_without_retain(
    world: sessionmaker[Session],
) -> None:
    active = frozenset({"net_worth", "liquidity", "net_worth_ben", "net_worth_nobody", "bogus"})
    transport, _ = publish(world, active)
    configs = [x for x in transport.sent if x.topic.startswith("homeassistant/")]
    published = {x.topic for x in configs if x.payload}
    assert published == {
        config_topic(ID, "net_worth"),
        config_topic(ID, "liquidity"),
        config_topic(ID, "net_worth_ben"),
    }
    assert set(states(transport)) == {"net_worth", "liquidity", "net_worth_ben"}
    for msg in transport.sent:
        assert msg.qos == 1
        if msg.topic.endswith("/state") or msg.topic == status_topic(ID):
            assert msg.retain is False
        else:
            assert msg.retain is True  # discovery config, and empty ones that retire a sensor
    # everything that is not active is retired with an empty retained configuration
    retired = {x.topic for x in configs if not x.payload}
    assert config_topic(ID, "ytd_gain") in retired
    assert config_topic(ID, "last_month_savings") in retired
    assert config_topic(ID, "net_worth_ana") in retired
    assert config_topic(ID, "bogus") not in retired | published


def test_publisher_never_subscribes_except_to_homeassistant_status(
    world: sessionmaker[Session],
) -> None:
    snap = snapshot(world)
    transport = FakeTransport()
    publisher = MqttSensorPublisher(transport, ID, MqttConfig(True, ALL_KEYS, None, "es"))
    publisher.subscribe_status()
    publisher.publish_discovery(snap)
    publisher.publish_state(snap)
    assert transport.subscriptions == [HA_STATUS_TOPIC]


def test_ha_status_payload_is_validated() -> None:
    assert is_ha_online(HA_STATUS_TOPIC, b"online")
    assert is_ha_online(HA_STATUS_TOPIC, b"online\n")
    for bad in (b"offline", b"ONLINE", b"", b"online;rm", b"\xff"):
        assert not is_ha_online(HA_STATUS_TOPIC, bad)
    assert not is_ha_online("homeassistant/other", b"online")
    assert not is_ha_online("caudal/x/command", b"online")


def test_removing_and_disabling_retire_sensors(world: sessionmaker[Session]) -> None:
    transport, snap = publish(world, ALL_KEYS)
    publisher = MqttSensorPublisher(transport, ID, MqttConfig(True, ALL_KEYS, None, "es"))
    transport.sent.clear()
    publisher.remove(["net_worth_ben", "evil/../topic"])
    assert [(x.topic, x.payload, x.retain) for x in transport.sent] == [
        (config_topic(ID, "net_worth_ben"), b"", True)
    ]
    transport.sent.clear()
    publisher.remove_all(snap)
    retired = {x.topic for x in transport.sent if x.payload == b""}
    assert retired == {config_topic(ID, k) for k in ALL_KEYS}
    assert transport.sent[-1].topic == status_topic(ID)
    assert transport.sent[-1].payload == b"offline"


# ------------------------------------------------------------------ discovery content


def test_discovery_payload_is_the_standard_one_without_attributes(
    world: sessionmaker[Session],
) -> None:
    transport, _ = publish(world, ALL_KEYS)
    by_topic = {
        x.topic: json.loads(x.payload) for x in transport.sent if x.payload.startswith(b"{")
    }
    net = by_topic[config_topic(ID, "net_worth")]
    assert net == {
        "name": "Patrimonio total",
        "unique_id": f"caudal_{ID}_net_worth",
        "state_topic": f"caudal/{ID}/net_worth/state",
        "availability_topic": f"caudal/{ID}/status",
        "payload_available": "online",
        "payload_not_available": "offline",
        "qos": 1,
        "device": {"identifiers": [f"caudal_{ID}"], "name": "Caudal", "manufacturer": "Caudal"},
        "unit_of_measurement": "EUR",
        "device_class": "monetary",
        "state_class": "total",
    }
    assert by_topic[config_topic(ID, "ytd_return")]["unit_of_measurement"] == "%"
    assert by_topic[config_topic(ID, "ytd_return")]["state_class"] == "measurement"
    assert by_topic[config_topic(ID, "last_price_date")]["device_class"] == "date"
    assert by_topic[config_topic(ID, "last_import")]["device_class"] == "timestamp"
    assert by_topic[config_topic(ID, "net_worth_ana")]["name"] == "Patrimonio de Ana"
    for body in by_topic.values():
        if body.get("unique_id", "").endswith("_price_alert"):  # aggregate attributes only
            assert body["json_attributes_topic"] == f"caudal/{ID}/price_alert/attributes"
        else:
            assert "json_attributes_topic" not in body
        assert "command_topic" not in body
    assert state_topic(ID, "net_worth") == f"caudal/{ID}/net_worth/state"


def test_phase_8c_sensors_are_aggregates_with_their_ha_attributes(
    world: sessionmaker[Session],
) -> None:
    keys = frozenset({"net_worth", "net_worth_total", "loans_outstanding", "days_to_rate_review"})
    transport, _ = publish(world, keys)
    by_topic = {
        x.topic: json.loads(x.payload) for x in transport.sent if x.payload.startswith(b"{")
    }
    days = by_topic[config_topic(ID, "days_to_rate_review")]
    assert (days["unit_of_measurement"], days["device_class"], days["state_class"]) == (
        "d",
        "duration",
        "measurement",
    )
    for key in ("net_worth_total", "loans_outstanding"):
        assert by_topic[config_topic(ID, key)]["device_class"] == "monetary"
    got = states(transport)
    # without assets or loans the total equals the financial net worth
    assert got["net_worth_total"] == got["net_worth"]
    assert got["loans_outstanding"] == "0.00"
    assert got["days_to_rate_review"] == "unknown"


# ------------------------------------------------------------------ values = summary (6)


def test_sensor_values_equal_the_summary(world: sessionmaker[Session]) -> None:
    transport, snap = publish(world, ALL_KEYS)
    got = states(transport)
    ledger = SqlLedgerRepository(world).load(TODAY)
    engine = Calculator(ledger)
    household = Scope(ScopeKind.HOUSEHOLD)
    year = engine.summary(household, date(2025, 1, 1), TODAY)
    with world() as s:
        holders = {h.sensor_slug: h.id for h in s.query(m.Holder)}
    assert got["net_worth"] == format_money(engine.value(household, TODAY), None) == "5155.00"
    for slug, hid in holders.items():
        assert got[f"net_worth_{slug}"] == format_money(
            engine.value(Scope(ScopeKind.HOLDER, hid), TODAY), None
        )
    assert got["net_worth_ana"] == "3093.00"
    assert got["net_worth_ben"] == "2062.00"
    assert got["ytd_gain"] == format_money(year.gain, None)
    assert got["ytd_return"] == format_percent(year.twr * 100)
    assert got["liquidity"] == "4800.00"  # the fund account does not count as liquidity
    assert (
        got["planned_expenses"] == "1320.00"
    )  # 11 monthly occurrences (June to April) inside 12 months
    assert got["last_month_savings"] == "1600.00"  # March: 2 500 income, 900 expense
    assert got["savings_rate_12m"] == "unknown"  # fewer than 12 months of data
    assert got["last_price_date"] == "2025-04-08"
    assert got["last_import"] == "2025-04-09T10:00:00+00:00"
    assert snap.currency == "EUR"
    assert snap.net_worth_by_holder.keys() == {"ana", "ben"}


def test_rounding_to_units(world: sessionmaker[Session]) -> None:
    transport, _ = publish(world, frozenset({"net_worth", "ytd_gain", "ytd_return"}), 100)
    got = states(transport)
    assert got["net_worth"] == "5200.00"
    assert D(got["ytd_gain"]) % 100 == 0
    assert format_money(D("1234.5"), 1000) == "1000.00"
    assert format_money(D("1500"), 1000) == "2000.00"
    assert format_money(D("12.345"), None) == "12.34"  # half-even, as the rest of the app


# ------------------------------------------------------------------ sentinels (9-5b)


def test_sentinel_texts_never_reach_mqtt(world: sessionmaker[Session]) -> None:
    transport, _ = publish(world, ALL_KEYS)
    assert transport.sent
    blob = b"\n".join(x.topic.encode() + b"\0" + x.payload for x in transport.sent).decode()
    for sentinel in SENTINELS:
        assert sentinel not in blob
    assert "SENTINEL_PLANNED_HOTEL" not in blob
    topics = {x.topic for x in transport.sent}
    assert all(
        t.startswith(
            (
                f"caudal/{ID}/",
                f"homeassistant/sensor/caudal_{ID}/",
                f"homeassistant/binary_sensor/caudal_{ID}/",
            )
        )
        for t in topics
    )


@pytest.mark.parametrize("locale", ["es", "en"])
def test_names_follow_the_default_locale(world: sessionmaker[Session], locale: str) -> None:
    snap = snapshot(world)
    transport = FakeTransport()
    publisher = MqttSensorPublisher(
        transport, ID, MqttConfig(True, frozenset({"liquidity"}), None, locale)
    )
    publisher.publish_discovery(snap)
    body = next(json.loads(x.payload) for x in transport.sent if x.payload.startswith(b"{"))
    assert body["name"] == {"es": "Liquidez", "en": "Liquidity"}[locale]
