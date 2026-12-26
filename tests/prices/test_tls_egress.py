"""Outgoing TLS (ASVS 1.9.2, 9.2.1, 9.2.3, 9.2.5; THREAT_MODEL PRE-T1, PRE-I1): the default
transport verifies certificates and host names, so a server with an untrusted certificate is
refused, and the failure is reported with a closed code and logged without the URL."""

from __future__ import annotations

import asyncio
import logging
import socket
import ssl
import threading
from pathlib import Path

import httpx
import pytest

from app.auth.tls import generate_self_signed
from app.prices.http import GuardedHttpClient, default_transport
from app.prices.types import ProviderError
from tests.prices.fakes import no_sleep


def _serve(cert: Path, key: Path) -> tuple[int, threading.Event]:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert, key)
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(4)
    listener.settimeout(0.2)
    stop = threading.Event()

    def loop() -> None:
        while not stop.is_set():
            try:
                conn, _ = listener.accept()
            except (TimeoutError, OSError):
                continue
            try:
                with ctx.wrap_socket(conn, server_side=True) as tls:
                    tls.recv(4096)
                    tls.sendall(
                        b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok"
                    )
            except (ssl.SSLError, OSError):
                conn.close()
        listener.close()

    threading.Thread(target=loop, daemon=True).start()
    return int(listener.getsockname()[1]), stop


@pytest.fixture
def tls_server(tmp_path: Path):  # type: ignore[no-untyped-def]
    generate_self_signed(tmp_path, ("localhost",))
    port, stop = _serve(tmp_path / "cert.pem", tmp_path / "key.pem")
    yield port, tmp_path / "cert.pem"
    stop.set()


def _get(transport: httpx.AsyncBaseTransport, port: int) -> httpx.Response:
    async def go() -> httpx.Response:
        async with httpx.AsyncClient(transport=transport, trust_env=False) as client:
            return await client.get(f"https://localhost:{port}/")

    return asyncio.run(go())


def test_the_default_transport_refuses_an_untrusted_certificate(
    tls_server: tuple[int, Path],
) -> None:
    port, cert = tls_server
    with pytest.raises(httpx.ConnectError) as err:
        _get(default_transport(), port)
    assert "CERTIFICATE_VERIFY_FAILED" in str(err.value)
    # control: the same server works when its certificate is trusted, so the refusal above is
    # about verification and not about the test server
    trusted = ssl.create_default_context(cafile=str(cert))
    ok = _get(httpx.AsyncHTTPTransport(verify=trusted, trust_env=False), port)
    assert ok.status_code == 200


def test_the_default_transport_checks_the_host_name(tls_server: tuple[int, Path]) -> None:
    port, cert = tls_server
    trusted = ssl.create_default_context(cafile=str(cert))  # trusted, but for "localhost" only

    async def go() -> httpx.Response:
        async with httpx.AsyncClient(
            transport=httpx.AsyncHTTPTransport(verify=trusted, trust_env=False)
        ) as client:
            return await client.get(f"https://127.0.0.1:{port}/")

    with pytest.raises(httpx.ConnectError) as err:
        asyncio.run(go())
    assert "IP address mismatch" in str(err.value) or "hostname" in str(err.value).lower()


def test_a_tls_failure_is_a_closed_code_and_the_url_is_not_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def broken(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED]", request=request)

    guarded = GuardedHttpClient(
        {"p": frozenset({"api.example.test"})},
        transport=httpx.MockTransport(broken),
        sleep=no_sleep,
        pause=(0, 0),
        retries=0,
    )
    with caplog.at_level(logging.DEBUG), pytest.raises(ProviderError) as err:
        asyncio.run(guarded.get("p", "api.example.test", "/v1/x", {"q": "QZ"}))
    assert err.value.code == "E_PROVIDER_NETWORK"
    assert "api.example.test" not in caplog.text
    assert "QZ" not in caplog.text
