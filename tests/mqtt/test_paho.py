"""The paho transport: last will, credentials in memory only, one subscription (criterion 4c)."""

from __future__ import annotations

from typing import Any

import pytest

from app.mqtt import paho_transport
from app.mqtt.credentials import MqttCredentials
from app.mqtt.payloads import HA_STATUS_TOPIC, status_topic

ID = "0123456789abcdef"


class FakeClient:
    instances: list[FakeClient] = []

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.calls: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []
        self.on_connect: Any = None
        self.on_message: Any = None
        FakeClient.instances.append(self)

    def __getattr__(self, name: str) -> Any:
        def record(*args: Any, **kwargs: Any) -> None:
            self.calls.append((name, args, kwargs))

        return record


class Msg:
    def __init__(self, topic: str, payload: bytes) -> None:
        self.topic, self.payload = topic, payload


@pytest.fixture
def transport(monkeypatch: pytest.MonkeyPatch) -> tuple[Any, FakeClient, list[str]]:
    FakeClient.instances.clear()
    monkeypatch.setattr(paho_transport.mqtt, "Client", FakeClient)
    events: list[str] = []
    creds = MqttCredentials("broker.local", 1883, "user", "secret", False)
    t = paho_transport.PahoTransport(
        creds, ID, lambda: events.append("ha_online"), lambda: events.append("connected")
    )
    return t, FakeClient.instances[0], events


def names(client: FakeClient) -> list[str]:
    return [c[0] for c in client.calls]


def test_will_is_offline_not_retained_and_connection_is_async(
    transport: tuple[Any, FakeClient, list[str]],
) -> None:
    _t, client, _ = transport
    will = next(c for c in client.calls if c[0] == "will_set")
    assert will[1] == (status_topic(ID), b"offline")
    assert will[2] == {"qos": 1, "retain": False}
    assert names(client).index("will_set") < names(client).index("connect_async")
    assert ("username_pw_set", ("user", "secret"), {}) in client.calls


def test_the_only_subscription_is_homeassistant_status(
    transport: tuple[Any, FakeClient, list[str]],
) -> None:
    t, client, events = transport
    client.on_connect(client, None, None, type("R", (), {"is_failure": False})())
    assert [c[1][0] for c in client.calls if c[0] == "subscribe"] == [HA_STATUS_TOPIC]
    assert events == ["connected"]
    with pytest.raises(ValueError, match="E_TOPIC"):
        t.subscribe("caudal/x/set", qos=1)


def test_only_a_valid_online_message_is_forwarded(
    transport: tuple[Any, FakeClient, list[str]],
) -> None:
    _t, client, events = transport
    client.on_message(client, None, Msg(HA_STATUS_TOPIC, b"offline"))
    client.on_message(client, None, Msg("caudal/x/command", b"online"))
    assert events == []
    client.on_message(client, None, Msg(HA_STATUS_TOPIC, b"online"))
    assert events == ["ha_online"]
