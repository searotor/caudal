"""GuardedHttpClient (SPEC 7.1; THREAT_MODEL PRE-T1, PRE-T3, PRE-I1, PRE-I2; criteria 2.4, 2.4b)."""

from __future__ import annotations

import asyncio
import logging
import traceback

import httpx
import pytest

from app.prices.http import USER_AGENT, GuardedHttpClient
from app.prices.types import ApiKey, ProviderAuthError, ProviderError
from tests.prices.fakes import no_sleep

ALLOWED = {"p": frozenset({"api.example.test"}), "q": frozenset({"other.example.test"})}
SENTINEL = "SENTINEL-KEY-9f3b2c71"


def client(handler, **kw) -> GuardedHttpClient:  # type: ignore[no-untyped-def]
    return GuardedHttpClient(
        ALLOWED, transport=httpx.MockTransport(handler), sleep=no_sleep, pause=(0, 0), **kw
    )


def ok(_req: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"ok": 1})


def run(coro):  # type: ignore[no-untyped-def]
    return asyncio.run(coro)


def test_host_must_belong_to_the_provider() -> None:
    c = client(ok)
    with pytest.raises(ProviderError) as e:
        run(c.get("p", "other.example.test", "/x", {}))
    assert e.value.code == "E_PROVIDER_HOST"
    with pytest.raises(ProviderError):
        run(c.get("unknown", "api.example.test", "/x", {}))


@pytest.mark.parametrize("path", ["x", "/a/../b", "//evil.test/x", "/a?b=1", "/a#f", "/a b"])
def test_paths_are_constrained(path: str) -> None:
    with pytest.raises(ProviderError) as e:
        run(client(ok).get("p", "api.example.test", path, {}))
    assert e.value.code == "E_PROVIDER_PATH"


def test_params_are_encoded_and_constrained() -> None:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, json={})

    run(client(handler).get("p", "api.example.test", "/x", {"q": "QZFIC0000014"}))
    assert seen[0].url.params["q"] == "QZFIC0000014"
    with pytest.raises(ProviderError):
        run(client(handler).get("p", "api.example.test", "/x", {"q": "a&b=c"}))


def test_redirect_is_never_followed() -> None:
    calls: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(str(req.url.host))
        return httpx.Response(302, headers={"location": "https://evil.example.test/"})

    with pytest.raises(ProviderError) as e:
        run(client(handler).get("p", "api.example.test", "/x", {}))
    assert e.value.code == "E_PROVIDER_REDIRECT"
    assert calls == ["api.example.test"]


@pytest.mark.parametrize("status", [401, 403])
def test_auth_errors_are_not_retried(status: int) -> None:
    calls = 0

    def handler(_req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status)

    with pytest.raises(ProviderAuthError):
        run(client(handler).get("p", "api.example.test", "/x", {}))
    assert calls == 1


def test_server_errors_are_retried_three_times() -> None:
    calls = 0

    def handler(_req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503)

    with pytest.raises(ProviderError):
        run(client(handler).get("p", "api.example.test", "/x", {}))
    assert calls == 4  # first attempt + 3 retries


def test_retry_then_success_and_retry_after_is_capped() -> None:
    waits: list[float] = []
    calls = 0

    async def sleep(s: float) -> None:
        waits.append(s)

    def handler(_req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, headers={"retry-after": "100000"})
        return httpx.Response(200, json={"v": 1})

    c = GuardedHttpClient(
        ALLOWED, transport=httpx.MockTransport(handler), sleep=sleep, pause=(0, 0), backoff=0
    )
    assert run(c.get("p", "api.example.test", "/x", {})) == {"v": 1}
    assert max(waits) <= 60


def test_response_larger_than_5_mib_is_rejected() -> None:
    big = b"[" + b"1," * (3 * 1024 * 1024) + b"1]"

    def declared(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=big)

    with pytest.raises(ProviderError) as e:
        run(client(declared).get("p", "api.example.test", "/x", {}))
    assert e.value.code == "E_PROVIDER_TOO_LARGE"

    async def chunks():  # type: ignore[no-untyped-def]
        for _ in range(6):
            yield b" " * (1024 * 1024)

    def streamed(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=chunks())

    with pytest.raises(ProviderError) as e2:
        run(client(streamed).get("p", "api.example.test", "/x", {}))
    assert e2.value.code == "E_PROVIDER_TOO_LARGE"


def test_slow_response_times_out() -> None:
    class Slow(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            await asyncio.sleep(1)
            return httpx.Response(200, json={})

    c = GuardedHttpClient(ALLOWED, transport=Slow(), sleep=no_sleep, pause=(0, 0), timeout=0.05)
    with pytest.raises(ProviderError) as e:
        run(c.get("p", "api.example.test", "/x", {}))
    assert e.value.code == "E_PROVIDER_TIMEOUT"


def test_default_timeout_and_limits_match_spec() -> None:
    from app.prices import http

    assert http.TIMEOUT_SECONDS == 15
    assert http.MAX_RESPONSE_BYTES == 5 * 1024 * 1024
    assert http.MAX_RETRIES == 3


def test_generic_user_agent_and_no_cookies() -> None:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, json={}, headers={"set-cookie": "track=abc; Path=/"})

    c = client(handler)
    run(c.get("p", "api.example.test", "/x", {}))
    run(c.get("p", "api.example.test", "/x", {}))
    for req in seen:
        assert req.headers["user-agent"] == USER_AGENT
        assert "caudal" not in USER_AGENT.lower()
        assert "cookie" not in req.headers


def test_secret_in_query_is_redacted_from_logs_and_exceptions(
    caplog: pytest.LogCaptureFixture,
) -> None:
    for name in ("httpx", "httpcore", "httpcore.http11", "httpcore.connection"):
        logging.getLogger(name).setLevel(logging.DEBUG)
    caplog.set_level(logging.DEBUG)
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(500)

    secret = ("query", "api_token", ApiKey(SENTINEL))
    try:
        with pytest.raises(ProviderError) as e:
            run(client(handler, retries=1).get("p", "api.example.test", "/x", {}, secret=secret))
    finally:
        for name in ("httpx", "httpcore", "httpcore.http11", "httpcore.connection"):
            logging.getLogger(name).setLevel(logging.WARNING)
    assert seen[0].url.params["api_token"] == SENTINEL  # it was sent...
    text = caplog.text + "".join(r.getMessage() for r in caplog.records)
    assert SENTINEL not in text  # ...but never logged
    assert any("[redacted]" in r.getMessage() for r in caplog.records if r.name == "httpx")
    formatted = "".join(traceback.format_exception(e.value))
    assert SENTINEL not in formatted
    assert SENTINEL not in repr(e.value)
    assert e.value.__context__ is None
    assert e.value.__cause__ is None


def test_api_key_never_prints() -> None:
    key = ApiKey(SENTINEL)
    assert SENTINEL not in repr(key)
    assert SENTINEL not in str(key)
    assert SENTINEL not in f"{key}"


def test_network_errors_do_not_leak_the_url() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom " + str(req.url), request=req)

    secret = ("query", "api_token", ApiKey(SENTINEL))
    with pytest.raises(ProviderError) as e:
        run(client(handler, retries=0).get("p", "api.example.test", "/x", {}, secret=secret))
    assert e.value.code == "E_PROVIDER_NETWORK"
    assert SENTINEL not in "".join(traceback.format_exception(e.value))


def test_compressed_bomb_is_rejected() -> None:
    import zlib

    bomb = zlib.compress(b"0" * (6 * 1024 * 1024), 9)

    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=bomb,
            headers={"Content-Encoding": "deflate", "Content-Type": "application/json"},
        )

    with pytest.raises(ProviderError) as e:
        run(client(handler).get("p", "api.example.test", "/x", {}))
    assert e.value.code == "E_PROVIDER_TOO_LARGE"


def test_unknown_content_encoding_is_rejected() -> None:
    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"xx", headers={"Content-Encoding": "br"})

    with pytest.raises(ProviderError) as e:
        run(client(handler).get("p", "api.example.test", "/x", {}))
    assert e.value.code == "E_PROVIDER_FORMAT"


@pytest.mark.parametrize("value", ["soon", "-1", "1e9", "9" * 40, "Wed, 21 Oct 2015 07:28:00 GMT"])
def test_malformed_retry_after_does_not_crash(value: str) -> None:
    calls = 0

    def handler(_req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, headers={"Retry-After": value})
        return httpx.Response(200, json={"ok": 1})

    assert run(client(handler).get("p", "api.example.test", "/x", {})) == {"ok": 1}


def test_malformed_content_length_is_rejected() -> None:
    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"{}", headers={"Content-Length": "lots"})

    with pytest.raises(ProviderError):
        run(client(handler).get("p", "api.example.test", "/x", {}))
