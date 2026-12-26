"""The closed Supervisor exception (THREAT_MODEL SUP-1): ``GET http://supervisor/services/mqtt``.

Add-on mode only, only when MQTT is enabled. Literal URL, ``GET``, no redirects, 5 s per
operation and a deadline for the whole call, response <= 64 KiB validated with pydantic, token
from ``SUPERVISOR_TOKEN`` read only here, once, when the client is built (the application then
removes it from the environment). There is no access to the Core API (D-15 a). The token and the
credentials are never logged.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import os
import re
from typing import Final

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.mqtt.credentials import MqttCredentials

SERVICES_MQTT_URL: Final = "http://supervisor/services/mqtt"
TIMEOUT_SECONDS: Final = 5.0  # of each connect, write and read
DEADLINE_SECONDS: Final = 10.0  # of the whole call, headers included
MAX_RESPONSE_BYTES: Final = 64 * 1024
_HOSTNAME = re.compile(r"[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?")

log = logging.getLogger(__name__)


class _Data(BaseModel):
    model_config = ConfigDict(extra="ignore", hide_input_in_errors=True, strict=True)
    host: str = Field(min_length=1, max_length=253)
    port: int = Field(ge=1, le=65535)
    username: str = Field(default="", max_length=256)
    password: str = Field(default="", max_length=256)
    ssl: bool = False

    @field_validator("host")
    @classmethod
    def _host(cls, value: str) -> str:
        if _HOSTNAME.fullmatch(value):
            return value
        try:
            ipaddress.ip_address(value)
        except ValueError:
            raise ValueError("E_HOST") from None
        return value


class _Response(BaseModel):
    model_config = ConfigDict(extra="ignore", hide_input_in_errors=True, strict=True)
    data: _Data


def parse_response(body: bytes) -> MqttCredentials | None:
    """Validate a Supervisor response; ``None`` when it is not a valid one."""
    if len(body) > MAX_RESPONSE_BYTES:
        return None
    try:
        parsed = _Response.model_validate(json.loads(body))
    except (ValueError, ValidationError):
        return None
    d = parsed.data
    return MqttCredentials(d.host, d.port, d.username, d.password, d.ssl)


class SupervisorClient:
    """Fetches the credentials of the MQTT service; ``None`` on any failure (code only in logs)."""

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._transport = transport
        self._token = os.environ.get("SUPERVISOR_TOKEN", "")

    def mqtt_credentials(self) -> MqttCredentials | None:
        token = self._token
        if not token:
            log.warning("MQTT_SUPERVISOR_E_NO_TOKEN")
            return None
        try:
            # called from worker threads only (start and settings), never on an event loop
            body = asyncio.run(self._fetch(token))
        except (httpx.HTTPError, TimeoutError):
            log.warning("MQTT_SUPERVISOR_E_UNREACHABLE")
            return None
        except RuntimeError:  # called on a running event loop: a programming error, never a hang
            log.warning("MQTT_SUPERVISOR_E_LOOP")
            return None
        if body is None:
            return None
        credentials = parse_response(body)
        if credentials is None:
            log.warning("MQTT_SUPERVISOR_E_INVALID")
        return credentials

    async def _fetch(self, token: str) -> bytes | None:
        """The raw answer, or ``None`` (logged). The deadline cancels whatever is waiting, the
        headers included, and closes the connection. Resolving the name ``supervisor`` runs on the
        loop's executor, bounded by the system resolver's own timeouts rather than the deadline."""
        async with (
            asyncio.timeout(DEADLINE_SECONDS),
            httpx.AsyncClient(
                transport=self._transport,
                timeout=TIMEOUT_SECONDS,
                follow_redirects=False,
                trust_env=False,
            ) as client,
            client.stream(
                "GET",
                SERVICES_MQTT_URL,
                headers={"Authorization": f"Bearer {token}", "Accept-Encoding": "identity"},
            ) as response,
        ):
            if response.status_code != 200:
                log.warning("MQTT_SUPERVISOR_E_STATUS")
                return None
            encoding = response.headers.get("content-encoding", "identity").strip().lower()
            if encoding not in ("identity", ""):
                log.warning("MQTT_SUPERVISOR_E_INVALID")
                return None
            body = bytearray()
            if response.is_stream_consumed:  # in-memory body (test transports)
                body.extend(response.content)
            else:
                # raw bytes: httpx would inflate each chunk before the cap below applies
                async for chunk in response.aiter_raw():
                    body.extend(chunk)
                    if len(body) > MAX_RESPONSE_BYTES:
                        break
            if len(body) > MAX_RESPONSE_BYTES:
                log.warning("MQTT_SUPERVISOR_E_TOO_LARGE")
                return None
            return bytes(body)
