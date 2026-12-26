"""Regressions of the fifth security audit of 1.0.0rc3. Invented data only."""

from __future__ import annotations

import socket
import threading
import time
from pathlib import Path

import httpx
import pytest

from app.mqtt import supervisor

ROOT = Path(__file__).resolve().parents[2]


class _ToLocal(httpx.AsyncHTTPTransport):
    """The real transport, sent to a local server instead of the Supervisor."""

    def __init__(self, port: int) -> None:
        super().__init__()
        self.port = port

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        request.url = request.url.copy_with(host="127.0.0.1", port=self.port)
        return await super().handle_async_request(request)


def test_headers_dripped_slowly_fail_within_the_deadline(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    server = socket.create_server(("127.0.0.1", 0))
    server.settimeout(5)
    closed = threading.Event()

    def drip() -> None:
        conn, _ = server.accept()
        with conn:
            conn.recv(4096)
            try:
                for byte in b"HTTP/1.1 200 OK\r\nX-Slow: " + b"a" * 200:
                    conn.sendall(bytes([byte]))
                    time.sleep(0.05)  # well under the timeout of each read
            except OSError:
                closed.set()  # the client hung up

    thread = threading.Thread(target=drip, daemon=True)
    thread.start()
    monkeypatch.setenv("SUPERVISOR_TOKEN", "token-value")
    monkeypatch.setattr(supervisor, "DEADLINE_SECONDS", 0.5)
    started = time.monotonic()
    client = supervisor.SupervisorClient(_ToLocal(server.getsockname()[1]))
    assert client.mqtt_credentials() is None
    assert time.monotonic() - started < 3
    assert "MQTT_SUPERVISOR_E_UNREACHABLE" in caplog.text
    assert closed.wait(5)
    thread.join(5)
    server.close()


def test_the_changelogs_hold_one_rc3_with_its_requirement() -> None:
    text = (ROOT / "CHANGELOG.md").read_text()
    unreleased = text.split("## [Unreleased]")[1].split("\n## [")[0]
    assert unreleased.strip() == ""
    assert text.count("## [1.0.0rc3]") == 1
    assert "last two are kept" not in text
    addon = (ROOT / "addon/CHANGELOG.md").read_text().split("## 1.0.0rc2")[0]
    assert "Home Assistant Core 2026.7.0" in addon


def test_the_docs_explain_a_greyed_out_button_and_what_the_deletion_keeps() -> None:
    for path, words in (
        ("docs/user/en/14-updating.md", ("greyed out", "2026.7.0")),
        ("docs/user/es/14-updating.md", ("en gris", "2026.7.0")),
        ("docs/user/en/16-troubleshooting.md", ("greyed out", "cannot be read (permissions)")),
        ("docs/user/es/16-troubleshooting.md", ("en gris", "no se puede leer (permisos)")),
        ("docs/user/en/13-backup-restore.md", ("withholding rules of a country",)),
        ("docs/user/es/13-backup-restore.md", ("reglas de retención de un país",)),
        ("addon/DOCS.md", ("even with Caudal's sensors off", "estén desactivados")),
    ):
        text = " ".join((ROOT / path).read_text().split())
        for expected in words:
            assert expected in text, path


def test_supervisor_query_on_a_running_loop_answers_none() -> None:
    """Round 6: called on an event loop by mistake, the query fails closed instead of raising."""
    import asyncio

    from app.mqtt.supervisor import SupervisorClient

    async def inside_a_loop() -> object:
        client = SupervisorClient()
        client._token = "".join(["invented", "-", "token"])
        return client.mqtt_credentials()

    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # the unstarted coroutine is dropped
        assert asyncio.run(inside_a_loop()) is None
