"""`GuardedHttpClient`: the only way out to the network (SPEC 7.1, THREAT_MODEL PRE-T1, PRE-I2).

- `https` only, exact host from the provider's allow list (declared in code), port 443.
- Redirects are never followed (a redirect is a provider failure).
- 15 s per request, 3 retries with exponential back-off for network errors, 429 and 5xx,
  a random pause between requests, at most 5 MiB per response (a caller can lower or raise the
  limit per request with `max_bytes`; the index tables of SPEC 7.6 need more).
- `stream=True` gives the body as a text stream, so a large table is parsed line by line.
- Generic `User-Agent`, no cookies stored or sent, `trust_env=False`, certificates verified.
- The optional API key is a secret: preferably a header; in the query only if the provider
  demands it, and then every URL that could reach a log or an exception is redacted.
- Exceptions raised to callers are `ProviderError` with a closed code and no chained context:
  `httpx` exceptions (which carry the full URL) never escape.
"""

from __future__ import annotations

import asyncio
import io
import logging
import re
import secrets
import ssl
import zlib
from collections.abc import Awaitable, Callable, Mapping
from http.cookiejar import DefaultCookiePolicy
from typing import Literal, TextIO

import certifi
import httpx

from app.prices.types import ApiKey, ProviderAuthError, ProviderError
from app.prices.validate import loads_json

USER_AGENT = "Mozilla/5.0"
TIMEOUT_SECONDS = 15.0
MAX_RETRIES = 3
MAX_RESPONSE_BYTES = 5 * 1024 * 1024
MAX_RETRY_AFTER_SECONDS = 60.0
DEFAULT_PAUSE = (0.5, 2.0)

_PATH_RE = re.compile(r"/[A-Za-z0-9._~%+/-]{0,200}")
_PARAM_KEY_RE = re.compile(r"[A-Za-z0-9_.-]{1,40}")
_PARAM_VALUE_RE = re.compile(r"[A-Za-z0-9 ._:/+^=,-]{0,100}")
_DIGITS = re.compile(r"[0-9]{1,12}")
_QUERY_IN_TEXT = re.compile(r"\?[^\s\"'<>]*")

# Secrets in flight, redacted from any third-party log record (PRE-I2).
_ACTIVE_SECRETS: set[str] = set()

Sleep = Callable[[float], Awaitable[None]]
SecretSpec = tuple[Literal["query", "header"], str, ApiKey]


def _redact_text(text: str) -> str:
    for value in tuple(_ACTIVE_SECRETS):
        if value:
            text = text.replace(value, "[redacted]")
    return _QUERY_IN_TEXT.sub("?[redacted]", text)


def _redact_arg(arg: object) -> object:
    if isinstance(arg, httpx.URL):
        return str(arg.copy_with(query=None)) + ("?[redacted]" if arg.query else "")
    if isinstance(arg, int | float | bool) or arg is None:
        return arg
    return _redact_text(str(arg))


class _RedactFilter(logging.Filter):
    """Redacts query strings and secrets in `httpx` / `httpcore` records, even at DEBUG."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = _redact_text(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(_redact_arg(a) for a in record.args)
        elif isinstance(record.args, Mapping):
            record.args = {k: _redact_arg(v) for k, v in record.args.items()}
        return True


_THIRD_PARTY_LOGGERS = (
    "httpx",
    "httpcore",
    "httpcore.connection",
    "httpcore.http11",
    "httpcore.http2",
    "httpcore.proxy",
)


def configure_http_logging() -> None:
    """`httpx` logs full URLs at INFO: keep both libraries at WARNING and always redact."""
    for name in _THIRD_PARTY_LOGGERS:
        lg = logging.getLogger(name)
        lg.setLevel(logging.WARNING)
        if not any(isinstance(f, _RedactFilter) for f in lg.filters):
            lg.addFilter(_RedactFilter())


configure_http_logging()


class _GuardTransport(httpx.AsyncBaseTransport):
    """Checks every outgoing request against the allow list before any connection."""

    def __init__(self, inner: httpx.AsyncBaseTransport, hosts: frozenset[str]) -> None:
        self._inner = inner
        self._hosts = hosts

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        if url.scheme != "https" or url.host not in self._hosts or url.port not in (None, 443):
            raise ProviderError("E_PROVIDER_HOST")
        if "cookie" in request.headers:
            raise ProviderError("E_PROVIDER_COOKIE")
        return await self._inner.handle_async_request(request)

    async def aclose(self) -> None:
        await self._inner.aclose()


def default_transport() -> httpx.AsyncBaseTransport:
    ctx = ssl.create_default_context(cafile=certifi.where())
    return httpx.AsyncHTTPTransport(verify=ctx, trust_env=False, retries=0, http2=False)


class _Retry(Exception):
    def __init__(self, code: str, wait: float | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.wait = wait


class GuardedHttpClient:
    """Single egress of the application. Hosts come from provider classes, never from data."""

    def __init__(
        self,
        allowed: Mapping[str, frozenset[str]],
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Sleep = asyncio.sleep,
        pause: tuple[float, float] = DEFAULT_PAUSE,
        timeout: float = TIMEOUT_SECONDS,
        max_bytes: int = MAX_RESPONSE_BYTES,
        retries: int = MAX_RETRIES,
        backoff: float = 1.0,
    ) -> None:
        self._allowed = {k: frozenset(v) for k, v in allowed.items()}
        all_hosts = frozenset(h for hosts in self._allowed.values() for h in hosts)
        self._client = httpx.AsyncClient(
            transport=_GuardTransport(transport or default_transport(), all_hosts),
            follow_redirects=False,
            trust_env=False,
            timeout=httpx.Timeout(timeout),
            headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity"},
        )
        # httpx copies any jar passed in: set the refusing policy on the client's own jar.
        self._client.cookies.jar.set_policy(DefaultCookiePolicy(allowed_domains=[]))
        self._sleep = sleep
        self._pause = pause
        self._timeout = timeout
        self._max_bytes = max_bytes
        self._retries = retries
        self._backoff = backoff
        self._rng = secrets.SystemRandom()
        self._requests = 0

    @property
    def requests_sent(self) -> int:
        return self._requests

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> GuardedHttpClient:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.aclose()

    def _build(
        self,
        provider: str,
        host: str,
        path: str,
        params: Mapping[str, str],
        secret: SecretSpec | None,
        accept: Literal["json", "csv", "bytes"],
    ) -> httpx.Request:
        if host not in self._allowed.get(provider, frozenset()):
            raise ProviderError("E_PROVIDER_HOST")
        if _PATH_RE.fullmatch(path) is None or ".." in path or "//" in path:
            raise ProviderError("E_PROVIDER_PATH")
        query: list[tuple[str, str]] = []
        for key, value in params.items():
            if (
                not isinstance(value, str)
                or _PARAM_KEY_RE.fullmatch(key) is None
                or _PARAM_VALUE_RE.fullmatch(value) is None
            ):
                raise ProviderError("E_PROVIDER_PARAM")
            query.append((key, value))
        media = {"json": "application/json", "csv": "text/csv", "bytes": "*/*"}
        headers = {"Accept": media[accept]}
        if secret is not None:
            where, name, key_obj = secret
            if _PARAM_KEY_RE.fullmatch(name) is None:
                raise ProviderError("E_PROVIDER_PARAM")
            if where == "header":
                headers[name] = key_obj.reveal()
            else:
                query.append((name, key_obj.reveal()))  # last, never in the path
        url = httpx.URL(f"https://{host}{path}", params=query)
        return self._client.build_request("GET", url, headers=headers)

    async def _once(self, request: httpx.Request, limit: int) -> bytes:
        response = await self._client.send(request, stream=True)
        try:
            status = response.status_code
            if status in (401, 403):
                raise ProviderAuthError()
            if 300 <= status < 400:
                raise ProviderError("E_PROVIDER_REDIRECT")
            if status == 429:  # quota or rate limit of the provider's plan
                raise _Retry("E_PROVIDER_QUOTA", self._retry_after(response))
            if status >= 500:
                raise _Retry("E_PROVIDER_HTTP", self._retry_after(response))
            if status == 402:  # EODHD answers 402 once the daily calls of the plan are spent
                raise ProviderError("E_PROVIDER_QUOTA")
            if status == 404:
                raise ProviderError("E_PROVIDER_NOT_FOUND")
            if status != 200:
                raise ProviderError("E_PROVIDER_HTTP")
            declared = response.headers.get("content-length")
            if declared is not None and (
                _DIGITS.fullmatch(declared) is None or int(declared) > limit
            ):
                raise ProviderError("E_PROVIDER_TOO_LARGE")
            encoding = response.headers.get("content-encoding", "identity").strip().lower()
            if encoding not in ("identity", "gzip", "deflate", ""):
                raise ProviderError("E_PROVIDER_FORMAT")
            raw = bytearray()
            if response.is_stream_consumed:  # in-memory body (test transports)
                raw.extend(response.content)
            else:
                # Raw bytes: httpx would inflate each chunk without an output limit.
                async for chunk in response.aiter_raw():
                    raw.extend(chunk)
                    if len(raw) > limit:
                        break
            if len(raw) > limit:
                raise ProviderError("E_PROVIDER_TOO_LARGE")
            if encoding in ("identity", ""):
                return bytes(raw)
            return self._inflate(bytes(raw), encoding, limit)
        finally:
            await response.aclose()
            self._client.cookies.clear()

    def _inflate(self, raw: bytes, encoding: str, limit: int) -> bytes:
        """Bounded decompression: never more than `limit` bytes of output (no zip bombs)."""
        wbits = 16 + zlib.MAX_WBITS if encoding == "gzip" else zlib.MAX_WBITS
        try:
            inflater = zlib.decompressobj(wbits)
            out = inflater.decompress(raw, limit + 1)
        except zlib.error:
            raise ProviderError("E_PROVIDER_FORMAT") from None
        if len(out) > limit or inflater.unconsumed_tail:
            raise ProviderError("E_PROVIDER_TOO_LARGE")
        return out

    @staticmethod
    def _retry_after(response: httpx.Response) -> float | None:
        value = response.headers.get("retry-after", "")
        if re.fullmatch(r"[0-9]{1,6}", value):
            return min(float(value), MAX_RETRY_AFTER_SECONDS)
        return None

    async def get(
        self,
        provider: str,
        host: str,
        path: str,
        params: Mapping[str, str],
        *,
        secret: SecretSpec | None = None,
        accept: Literal["json", "csv"] = "json",
        max_bytes: int | None = None,
        stream: bool = False,
    ) -> object | str | TextIO:
        """GET and decode. Raises `ProviderError` (or `ProviderAuthError`) with a closed code.

        `max_bytes` is the limit of this response (the client's 5 MiB by default). With
        `stream` the result is a text stream over the body (UTF-8 is checked as it is read:
        `UnicodeDecodeError` can be raised by the reader), never a second copy of it.
        """
        request = self._build(provider, host, path, params, secret, accept)
        if secret is not None:
            _ACTIVE_SECRETS.add(secret[2].reveal())
        try:
            limit = self._max_bytes if max_bytes is None else max_bytes
            body = await self._get_with_retries(request, limit)
        finally:
            if secret is not None:
                _ACTIVE_SECRETS.discard(secret[2].reveal())
        if stream:
            return io.TextIOWrapper(io.BytesIO(body), encoding="utf-8-sig", newline="")
        # up to tens of MiB: not on the event loop
        return await asyncio.to_thread(self._decode, body, accept)

    async def get_bytes(self, provider: str, host: str, path: str, *, max_bytes: int) -> bytes:
        """GET without parameters or secrets; the body as received (to hash it)."""
        request = self._build(provider, host, path, {}, None, "bytes")
        return await self._get_with_retries(request, max_bytes)

    @staticmethod
    def _decode(body: bytes, accept: Literal["json", "csv"]) -> object:
        try:
            text = body.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = None
        if text is None:
            raise ProviderError("E_PROVIDER_FORMAT")
        return loads_json(text) if accept == "json" else text

    async def _get_with_retries(self, request: httpx.Request, limit: int) -> bytes:
        attempt = 0
        while True:
            if self._requests:
                await self._sleep(self._rng.uniform(*self._pause))
            self._requests += 1
            code: str | None = None
            wait: float | None = None
            try:
                return await asyncio.wait_for(self._once(request, limit), timeout=self._timeout)
            except ProviderError:
                raise
            except _Retry as exc:
                code, wait = exc.code, exc.wait
            except (TimeoutError, httpx.TimeoutException):
                code = "E_PROVIDER_TIMEOUT"
            except httpx.HTTPError:
                code = "E_PROVIDER_NETWORK"
            except Exception:  # noqa: BLE001 - anything unexpected becomes a closed code
                code = "E_PROVIDER_INTERNAL"
                break
            attempt += 1
            if attempt > self._retries:
                break
            delay = wait if wait is not None else self._backoff * (2 ** (attempt - 1))
            await self._sleep(delay + self._rng.uniform(0, self._backoff))
        # Raised outside the `except` blocks: no chained httpx exception (it holds the URL).
        raise ProviderError(code or "E_PROVIDER_NETWORK")
