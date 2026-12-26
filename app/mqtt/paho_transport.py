"""The paho-mqtt transport (the only module that imports the MQTT client library).

Connects with the Supervisor credentials, sets the last will (``offline`` on the availability
topic, not retained), re-subscribes to ``homeassistant/status`` on every (re)connection and
forwards only valid ``online`` messages of that topic.
"""

from __future__ import annotations

import logging
import ssl
from collections.abc import Callable
from typing import Any, Final

import paho.mqtt.client as mqtt
from paho.mqtt.enums import CallbackAPIVersion

from app.mqtt.credentials import MqttCredentials
from app.mqtt.payloads import HA_STATUS_TOPIC, status_topic
from app.mqtt.publisher import QOS, is_ha_online

log = logging.getLogger(__name__)
KEEPALIVE: Final = 60


class PahoTransport:
    def __init__(
        self,
        credentials: MqttCredentials,
        install_id: str,
        on_ha_online: Callable[[], None],
        on_connected: Callable[[], None],
    ) -> None:
        self._client = mqtt.Client(CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv311)
        self._on_ha_online = on_ha_online
        self._on_connected = on_connected
        client = self._client
        if credentials.username:
            client.username_pw_set(credentials.username, credentials.password)
        if credentials.ssl:
            client.tls_set_context(ssl.create_default_context())
        client.will_set(status_topic(install_id), b"offline", qos=QOS, retain=False)
        client.on_connect = self._connected
        client.on_message = self._message
        client.reconnect_delay_set(min_delay=1, max_delay=120)
        client.connect_async(credentials.host, credentials.port, KEEPALIVE)
        client.loop_start()

    def _connected(self, client: Any, _userdata: Any, _flags: Any, reason: Any, *_: Any) -> None:
        if getattr(reason, "is_failure", False):
            log.warning("MQTT_CONNECT_E_REFUSED")
            return
        client.subscribe(HA_STATUS_TOPIC, qos=QOS)  # the only subscription
        self._on_connected()

    def _message(self, _client: Any, _userdata: Any, message: Any) -> None:
        if is_ha_online(message.topic, bytes(message.payload)):
            self._on_ha_online()

    def publish(self, topic: str, payload: bytes, *, qos: int, retain: bool) -> None:
        self._client.publish(topic, payload, qos=qos, retain=retain)

    def subscribe(self, topic: str, *, qos: int) -> None:
        if topic != HA_STATUS_TOPIC:  # defense in depth: no command topics, ever
            raise ValueError("E_TOPIC")
        self._client.subscribe(topic, qos=qos)

    def disconnect(self) -> None:
        self._client.disconnect()
        self._client.loop_stop()
