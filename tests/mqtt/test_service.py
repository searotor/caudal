"""Lifecycle: disabled by default, add-on only, grouped publications, HA restart (criterion 4c)."""

from __future__ import annotations

import json
import os
import stat
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.db import models as m
from app.mqtt.credentials import MqttCredentials
from app.mqtt.identity import InstallIdError, ensure_install_id
from app.mqtt.payloads import config_topic
from app.mqtt.service import MqttService, TimerLike
from app.mqtt.snapshot import build_snapshot
from app.mqtt.supervisor import SERVICES_MQTT_URL, SupervisorClient, parse_response
from tests.mqtt.conftest import SENTINELS, TODAY, FakeTransport

CREDS = MqttCredentials("broker.local", 1883, "user", "SENTINEL_PASSWORD", False)


class FakeTimer:
    def __init__(self, delay: float, fn: Callable[[], None]) -> None:
        self.delay, self.fn, self.started, self.cancelled = delay, fn, False, False

    def start(self) -> None:
        self.started = True

    def cancel(self) -> None:
        self.cancelled = True


class Rig:
    def __init__(self, factory: sessionmaker[Session], root: Path, mode: str = "addon") -> None:
        self.transport = FakeTransport()
        self.timers: list[FakeTimer] = []
        self.clock = 1000.0
        self.credential_calls = 0
        self.connects = 0

        def creds() -> MqttCredentials:
            self.credential_calls += 1
            return CREDS

        def make_transport(*_: object) -> FakeTransport:
            self.connects += 1
            return self.transport

        def timer(delay: float, fn: Callable[[], None]) -> TimerLike:
            t = FakeTimer(delay, fn)
            self.timers.append(t)
            return t

        self.service = MqttService(
            factory, root, mode=mode,  # type: ignore[arg-type]
            credentials=creds, transport_factory=make_transport,  # type: ignore[arg-type]
            monotonic=lambda: self.clock, timer_factory=timer,
            snapshot=lambda f: build_snapshot(f, today=lambda: TODAY),
        )  # fmt: skip


def enable(factory: sessionmaker[Session], sensors: str = '["net_worth","liquidity"]') -> None:
    with factory.begin() as s:
        s.merge(m.Setting(key="mqtt_enabled", value="true"))
        s.merge(m.Setting(key="mqtt_sensors", value=sensors))


def test_disabled_by_default_nothing_is_asked_or_connected(
    world: sessionmaker[Session], tmp_path: Path
) -> None:
    rig = Rig(world, tmp_path)
    assert rig.service.start() is False
    assert rig.credential_calls == 0 and rig.connects == 0 and not rig.transport.sent
    assert not (tmp_path / "install_id").exists()


def test_standalone_mode_never_runs_even_when_enabled(
    world: sessionmaker[Session], tmp_path: Path
) -> None:
    enable(world)
    rig = Rig(world, tmp_path, mode="standalone")
    assert rig.service.start() is False
    assert rig.credential_calls == 0 and rig.connects == 0


def test_enabled_in_addon_mode_publishes_on_connect(
    world: sessionmaker[Session], tmp_path: Path
) -> None:
    enable(world)
    rig = Rig(world, tmp_path)
    assert rig.service.start() is True
    rig.service._on_connected()  # what the transport calls after CONNACK
    iid = (tmp_path / "install_id").read_text()
    topics = {x.topic for x in rig.transport.sent}
    assert config_topic(iid, "net_worth") in topics and config_topic(iid, "liquidity") in topics
    assert f"caudal/{iid}/net_worth/state" in topics
    blob = b"".join(x.payload for x in rig.transport.sent).decode()
    assert "SENTINEL_PASSWORD" not in blob and not any(s in blob for s in SENTINELS)


def test_changes_are_grouped_and_at_most_one_publication_per_minute(
    world: sessionmaker[Session], tmp_path: Path
) -> None:
    enable(world)
    rig = Rig(world, tmp_path)
    rig.service.start()
    rig.service.publish_now()
    first = len(rig.transport.sent)
    rig.clock += 10
    for _ in range(5):
        rig.service.notify_change()
    assert len(rig.timers) == 1 and rig.timers[0].delay >= 60  # five changes, one timer
    assert len(rig.transport.sent) == first  # nothing sent before the group closes
    rig.timers[0].fn()
    assert len(rig.transport.sent) > first
    rig.service.notify_change()  # a new group right after
    assert rig.timers[1].delay >= 60


def test_ha_restart_republishes_at_most_once_a_minute(
    world: sessionmaker[Session], tmp_path: Path
) -> None:
    enable(world)
    rig = Rig(world, tmp_path)
    rig.service.start()
    rig.service.publish_now()
    rig.clock += 5
    rig.service._on_ha_online()
    rig.service._on_ha_online()
    assert len(rig.timers) == 1
    assert 54 <= rig.timers[0].delay <= 55  # waits for the minute to pass


def test_disabling_retires_every_sensor_and_disconnects(
    world: sessionmaker[Session], tmp_path: Path
) -> None:
    enable(world)
    rig = Rig(world, tmp_path)
    rig.service.start()
    rig.service.publish_now()
    rig.transport.sent.clear()
    with world.begin() as s:
        s.merge(m.Setting(key="mqtt_enabled", value="false"))
    rig.service.reconfigure()
    iid = (tmp_path / "install_id").read_text()
    assert rig.transport.disconnected and not rig.service.running
    assert (config_topic(iid, "net_worth"), b"", True) in [
        (x.topic, x.payload, x.retain) for x in rig.transport.sent
    ]


def test_deleting_a_holder_retires_its_sensor(world: sessionmaker[Session], tmp_path: Path) -> None:
    enable(world)
    rig = Rig(world, tmp_path)
    rig.service.start()
    rig.service.remove_holder("ana")
    iid = (tmp_path / "install_id").read_text()
    assert (config_topic(iid, "net_worth_ana"), b"", True) in [
        (x.topic, x.payload, x.retain) for x in rig.transport.sent
    ]


def test_a_failing_publication_does_not_raise(world: sessionmaker[Session], tmp_path: Path) -> None:
    enable(world)
    rig = Rig(world, tmp_path)
    rig.service.start()
    rig.service._snapshot = lambda _f: (_ for _ in ()).throw(RuntimeError("SENTINEL_AMOUNT 1.00"))
    rig.service.publish_now()  # swallowed; only a closed code is logged


# ------------------------------------------------------------------ identity and credentials


def test_install_id_is_random_stable_and_private(tmp_path: Path) -> None:
    first = ensure_install_id(tmp_path)
    assert len(first) == 16 and ensure_install_id(tmp_path) == first
    assert stat.S_IMODE((tmp_path / "install_id").stat().st_mode) == 0o600
    assert ensure_install_id(tmp_path / ".") == first
    other = tmp_path / "other"
    other.mkdir()
    assert ensure_install_id(other) != first
    (other / "install_id").write_text("../../etc/passwd")
    with pytest.raises(InstallIdError):
        ensure_install_id(other)


def test_install_id_symlink_is_refused(tmp_path: Path) -> None:
    target = tmp_path / "target"
    target.write_text("0123456789abcdef")
    link = tmp_path / "d"
    link.mkdir()
    os.symlink(target, link / "install_id")
    with pytest.raises(InstallIdError):
        ensure_install_id(link)


def test_credentials_are_not_in_repr_and_not_written(tmp_path: Path) -> None:
    assert "SENTINEL_PASSWORD" not in repr(CREDS) and "broker.local" not in repr(CREDS)
    ensure_install_id(tmp_path)
    assert [p.name for p in tmp_path.iterdir()] == ["install_id"]


def _supervisor(
    handler: Callable[[httpx.Request], httpx.Response], monkeypatch: pytest.MonkeyPatch
) -> MqttCredentials | None:
    monkeypatch.setenv("SUPERVISOR_TOKEN", "token-value")
    return SupervisorClient(httpx.MockTransport(handler)).mqtt_credentials()


def test_supervisor_query_is_the_exact_literal_request(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={"result": "ok", "data": {"host": "core-mosquitto", "port": 1883,
                                           "username": "u", "password": "p", "ssl": False,
                                           "protocol": "3.1.1", "addon": "x"}},
        )  # fmt: skip

    creds = _supervisor(handler, monkeypatch)
    assert creds == MqttCredentials("core-mosquitto", 1883, "u", "p", False)
    assert [(r.method, str(r.url)) for r in seen] == [("GET", SERVICES_MQTT_URL)]
    assert SERVICES_MQTT_URL == "http://supervisor/services/mqtt"
    assert seen[0].headers["Authorization"] == "Bearer token-value"


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(401),
        httpx.Response(302, headers={"Location": "http://evil.example/"}),
        httpx.Response(200, content=b"not json"),
        httpx.Response(200, json={"data": {"host": "bad host!", "port": 1883}}),
        httpx.Response(200, json={"data": {"host": "h", "port": 70000}}),
        httpx.Response(200, json={"data": {"host": "h", "port": 1883, "password": "x" * 300}}),
        httpx.Response(200, content=b"{" + b" " * 70000 + b"}"),
    ],
)
def test_supervisor_bad_answers_give_none(
    response: httpx.Response, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _supervisor(lambda _r: response, monkeypatch) is None


def test_supervisor_without_token_makes_no_request(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)

    def boom(_r: httpx.Request) -> httpx.Response:
        raise AssertionError("no request expected")

    assert SupervisorClient(httpx.MockTransport(boom)).mqtt_credentials() is None


def test_parse_response_accepts_ip_hosts() -> None:
    body = json.dumps({"data": {"host": "172.30.32.1", "port": 8883, "ssl": True}}).encode()
    creds = parse_response(body)
    assert creds is not None and creds.ssl and creds.port == 8883
