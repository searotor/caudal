"""MQTT credentials: only in memory, never written to ``/data`` or logs (THREAT_MODEL MQT-S1)."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class MqttCredentials:
    host: str
    port: int
    username: str
    password: str = field(repr=False)
    ssl: bool

    def __repr__(self) -> str:  # never shows the host, the user or the password
        return "MqttCredentials(<hidden>)"
