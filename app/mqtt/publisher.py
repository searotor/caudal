"""Publishes the discovery configuration and the states (SPEC 11).

* Only the active keys of ``MqttConfig.sensors`` that exist in the closed list are published.
* ``retain`` only on the discovery configuration messages (and the empty ones that retire a
  sensor); states and availability are never retained (THREAT_MODEL MQT-I2).
* QoS 1. The only subscription is ``homeassistant/status``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Final, Protocol

from app.mqtt.payloads import (
    HA_STATUS_TOPIC,
    alert_attributes,
    attributes_topic,
    config_topic,
    discovery_config,
    state_topic,
    state_value,
    status_topic,
)
from app.mqtt.sensors import HOLDER_PREFIX, SENSOR_BY_KEY, SENSORS, MqttConfig
from app.mqtt.snapshot import AggregateSnapshot

QOS: Final = 1


class Transport(Protocol):
    def publish(self, topic: str, payload: bytes, *, qos: int, retain: bool) -> None: ...
    def subscribe(self, topic: str, *, qos: int) -> None: ...
    def disconnect(self) -> None: ...


class MqttSensorPublisher:
    def __init__(
        self,
        transport: Transport,
        install_id: str,
        config: MqttConfig,
        holder_names: Mapping[str, str] | None = None,
    ) -> None:
        self._transport = transport
        self._id = install_id
        self._config = config
        self._holder_names = dict(holder_names or {})
        self._published: set[str] = set()

    def configure(self, config: MqttConfig, holder_names: Mapping[str, str]) -> None:
        self._config = config
        self._holder_names = dict(holder_names)

    # ------------------------------------------------------------------ keys

    def active_keys(self, snapshot: AggregateSnapshot) -> list[str]:
        """Active sensors, in a stable order: the catalog ones, then the holders'."""
        wanted = self._config.sensors
        keys = [s.key for s in SENSORS if s.key in wanted]
        keys += sorted(
            HOLDER_PREFIX + slug
            for slug in snapshot.net_worth_by_holder
            if HOLDER_PREFIX + slug in wanted
        )
        return keys

    def _inactive_keys(self, snapshot: AggregateSnapshot, active: Iterable[str]) -> list[str]:
        known = {s.key for s in SENSORS} | {
            HOLDER_PREFIX + s
            for s in (*snapshot.net_worth_by_holder, *snapshot.archived_holder_slugs)
        }
        return sorted((known | self._published) - set(active))

    # ------------------------------------------------------------------ SensorPublisher

    def publish_discovery(self, snapshot: AggregateSnapshot) -> None:
        self._transport.publish(status_topic(self._id), b"online", qos=QOS, retain=False)
        active = self.active_keys(snapshot)
        for key in active:
            body = discovery_config(self._id, key, self._config, snapshot, self._holder_names)
            self._transport.publish(config_topic(self._id, key), body, qos=QOS, retain=True)
        self.remove(self._inactive_keys(snapshot, active))
        self._published = set(active)

    def publish_state(self, snapshot: AggregateSnapshot) -> None:
        for key in self.active_keys(snapshot):
            value = state_value(key, snapshot, self._config).encode()
            self._transport.publish(state_topic(self._id, key), value, qos=QOS, retain=False)
            if key == "price_alert":
                self._transport.publish(
                    attributes_topic(self._id, key),
                    alert_attributes(snapshot, self._config),
                    qos=QOS,
                    retain=False,
                )

    def remove(self, sensor_keys: Iterable[str]) -> None:
        """An empty retained configuration retires a sensor from the broker."""
        for key in sensor_keys:
            if key in SENSOR_BY_KEY or key.startswith(HOLDER_PREFIX):
                self._transport.publish(config_topic(self._id, key), b"", qos=QOS, retain=True)
                self._published.discard(key)

    def remove_all(self, snapshot: AggregateSnapshot) -> None:
        """MQTT switched off: retire every sensor and say offline."""
        self.remove(self._inactive_keys(snapshot, ()))
        self._transport.publish(status_topic(self._id), b"offline", qos=QOS, retain=False)

    def subscribe_status(self) -> None:
        self._transport.subscribe(HA_STATUS_TOPIC, qos=QOS)


def is_ha_online(topic: str, payload: bytes) -> bool:
    """A valid ``online`` message of ``homeassistant/status`` (anything else is ignored)."""
    return topic == HA_STATUS_TOPIC and payload.strip() == b"online"
