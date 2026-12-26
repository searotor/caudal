"""Lifecycle of the MQTT sensors: start/stop, debounce and the Home Assistant restart signal.

* Disabled by default and add-on mode only (THREAT_MODEL D-05): in standalone mode, or with
  ``mqtt_enabled`` false, nothing is queried and nothing is connected (Supervisor is not asked).
* Changes are grouped in 60 s and there is at most one publication per minute; no polling.
* ``homeassistant/status`` = ``online`` republishes discovery and states, at most once a minute.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Final, Literal, Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.db import models as m
from app.mqtt.credentials import MqttCredentials
from app.mqtt.identity import ensure_install_id
from app.mqtt.publisher import MqttSensorPublisher, Transport
from app.mqtt.sensors import MqttConfig, load_config
from app.mqtt.snapshot import AggregateSnapshot, build_snapshot

log = logging.getLogger(__name__)
GROUP_SECONDS: Final = 60.0
MIN_INTERVAL_SECONDS: Final = 60.0
Mode = Literal["addon", "standalone"]


class TimerLike(Protocol):
    def start(self) -> None: ...
    def cancel(self) -> None: ...


TimerFactory = Callable[[float, Callable[[], None]], TimerLike]
TransportFactory = Callable[
    [MqttCredentials, str, Callable[[], None], Callable[[], None]], Transport
]


def _thread_timer(delay: float, fn: Callable[[], None]) -> TimerLike:
    timer = threading.Timer(delay, fn)
    timer.daemon = True
    return timer


class MqttService:
    def __init__(
        self,
        factory: sessionmaker[Session],
        data_root: Path,
        *,
        mode: Mode,
        credentials: Callable[[], MqttCredentials | None],
        transport_factory: TransportFactory,
        monotonic: Callable[[], float] = time.monotonic,
        timer_factory: TimerFactory = _thread_timer,
        snapshot: Callable[[sessionmaker[Session]], AggregateSnapshot] = build_snapshot,
    ) -> None:
        self._factory = factory
        self._root = data_root
        self._mode = mode
        self._credentials = credentials
        self._transport_factory = transport_factory
        self._now = monotonic
        self._timer_factory = timer_factory
        self._snapshot = snapshot
        self._lock = threading.RLock()
        self._publisher: MqttSensorPublisher | None = None
        self._transport: Transport | None = None
        self._pending: TimerLike | None = None
        self._last_publish: float | None = None

    @property
    def running(self) -> bool:
        return self._transport is not None

    def _config(self) -> tuple[MqttConfig, dict[str, str]]:
        with self._factory() as session:
            config = load_config(session)
            names = {
                slug: name
                for slug, name in session.execute(
                    select(m.Holder.sensor_slug, m.Holder.display_name)
                )
            }
        return config, names

    # ------------------------------------------------------------------ lifecycle

    def start(self) -> bool:
        """Connect and publish, if MQTT is enabled in add-on mode. Returns whether it runs."""
        with self._lock:
            if self._transport is not None:
                return True
            if self._mode != "addon":
                return False
            config, names = self._config()
            if not config.enabled:
                return False
            creds = self._credentials()
            if creds is None:
                log.warning("MQTT_START_E_NO_CREDENTIALS")
                return False
            install_id = ensure_install_id(self._root)
            self._transport = self._transport_factory(
                creds, install_id, self._on_ha_online, self._on_connected
            )
            self._publisher = MqttSensorPublisher(self._transport, install_id, config, names)
            return True

    def stop(self, *, retire: bool = False) -> None:
        """Disconnect; with ``retire`` also retire every sensor from the broker first."""
        # The snapshot of the sensors to retire is computed before taking the lock (it is slow).
        snapshot = self._snapshot(self._factory) if retire and self._publisher is not None else None
        with self._lock:
            if self._pending is not None:
                self._pending.cancel()
                self._pending = None
            if self._publisher is not None and snapshot is not None:
                self._publisher.remove_all(snapshot)
            if self._transport is not None:
                self._transport.disconnect()
            self._transport = self._publisher = None
            self._last_publish = None

    def reconfigure(self) -> None:
        """The MQTT settings changed: start, stop (retiring the sensors) or republish."""
        with self._lock:
            config, names = self._config()
            if not config.enabled:
                self.stop(retire=True)
                return
            if self._publisher is None:
                self.start()
                return
            self._publisher.configure(config, names)
        self.publish_now()

    def remove_holder(self, slug: str) -> None:
        """A holder was deleted: retire its sensor."""
        with self._lock:
            if self._publisher is not None:
                self._publisher.remove([f"net_worth_{slug}"])

    # ------------------------------------------------------------------ publication

    def _on_connected(self) -> None:
        self.publish_now()

    def _on_ha_online(self) -> None:
        self._schedule(self._remaining())

    def notify_change(self) -> None:
        """A confirmed import, a manual change or the daily job finished."""
        self._schedule(max(GROUP_SECONDS, self._remaining()))

    def _remaining(self) -> float:
        if self._last_publish is None:
            return 0.0
        return max(0.0, self._last_publish + MIN_INTERVAL_SECONDS - self._now())

    def _schedule(self, delay: float) -> None:
        with self._lock:
            if self._publisher is None or self._pending is not None:
                return
            timer = self._timer_factory(delay, self._fire)
            self._pending = timer
            timer.start()

    def _fire(self) -> None:
        with self._lock:
            self._pending = None
        self.publish_now()

    def publish_now(self) -> None:
        """Build the snapshot outside the lock (it is slow), then publish under it, so that
        ``notify_change`` and the other lifecycle calls never wait for a calculation."""
        with self._lock:
            publisher = self._publisher
        if publisher is None:
            return
        try:
            config, names = self._config()
            snapshot = self._snapshot(self._factory)
        except Exception:  # noqa: BLE001 - never crash the app for a sensor; code only
            log.warning("MQTT_PUBLISH_E_FAILED")
            return
        with self._lock:
            if self._publisher is not publisher:
                return  # stopped (or restarted) while the snapshot was computed
            try:
                publisher.configure(config, names)
                publisher.publish_discovery(snapshot)
                publisher.publish_state(snapshot)
            except Exception:  # noqa: BLE001 - never crash the app for a sensor; code only
                log.warning("MQTT_PUBLISH_E_FAILED")
                return
            self._last_publish = self._now()
