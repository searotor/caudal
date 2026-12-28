"""The outermost ASGI layer: correlation id, access gate, host check, headers and errors.

One pure-ASGI middleware so that every response, including the ones the gates and the error
handler produce, carries the security headers of THREAT_MODEL section 6:

* Ingress mode: refuse (403, no body) every connection whose TCP peer is not the Supervisor's
  proxy or that lacks a valid ``X-Remote-User-Id`` (ING-S1, ING-S2). The identity headers are read
  only after that check; ``X-Forwarded-For`` is never used.
* Standalone mode: ``Host`` check (AUT-S5), the effective TLS mode (``proxy`` without a trusted
  proxy over HTTPS is treated as ``off``) and the client IP (``X-Forwarded-For`` only from the
  configured proxies, AUT-S6).
* Fetch Metadata isolation: a request of another site is refused unless it is a top-level
  navigation to a page (never an export or JSON).
* A body limit per route and a generic 500 with a correlation id (WEB-I3).
"""

from __future__ import annotations

import json
import logging
import re
import secrets
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any, Final

from app.api.config import AppConfig
from app.api.denials import DENIALS
from app.api.errors import FORBIDDEN_BODY
from app.api.security import security_headers
from app.auth.modes import (
    LOOPBACK_IPS,
    PROXY_IP,
    Mode,
    TlsMode,
    valid_ha_user_id,
    valid_ingress_path,
)
from app.imports.grid import GridLimits
from app.logging import correlation_id, new_correlation_id

_log = logging.getLogger("caudal.api")

Scope = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[MutableMapping[str, Any]]]
Send = Callable[[MutableMapping[str, Any]], Awaitable[None]]

DEFAULT_BODY_LIMIT: Final = 2 * 2**20
GRID_BODY_LIMIT: Final = GridLimits().max_body_bytes  # edit requests (SPEC 6.7)
_GRID_PATH: Final = re.compile(r"/import/[0-9]+/grid/edits\Z")
_HISTORY_PATH: Final = re.compile(r"/prices/[0-9]+/history\Z")  # a file too
_TOO_LARGE: Final = b'{"error":"E_BODY_TOO_LARGE"}'
_GRID_TOO_LARGE: Final = b'{"error":"E_GRID_LIMIT","detail":"body"}'
UPLOAD_BODY_LIMIT: Final = 21 * 2**20  # the reader limit (20 MiB) plus multipart overhead
PP_BODY_LIMIT: Final = 51 * 2**20  # Portfolio Performance XML: 50 MiB (SPEC 6.1)
_UPLOAD_PATHS: Final = frozenset(
    {"/import/upload", "/profiles/test", "/profiles/import", "/prices/upload", "/profiles/new"}
)
_PP_PATH: Final = "/import/pp/upload"
# A copy to restore (app/backup/service.py): in pieces of 8 MiB, or whole up to 16 MiB in a
# browser without JavaScript; the rest is the form around them.
_BACKUP_LIMITS: Final = {
    "/backup/restore/chunk": 8 * 2**20 + 64 * 2**10,
    "/backup/restore/upload": 16 * 2**20 + 64 * 2**10,
}
_IDENTITY_HEADERS: Final = (
    b"x-remote-user-id",
    b"x-remote-user-name",
    b"x-remote-user-display-name",
    b"x-ingress-path",
)

TLS_OFF_PAGE: Final = (
    b'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Caudal</title></head>'
    b"<body><h1>Caudal</h1>"
    b"<p>This address is not allowed while TLS is off. Without TLS, Caudal only answers on "
    b"localhost, 127.0.0.1 and [::1].</p>"
    b"<p>Set CAUDAL_TLS to <code>proxy</code>, <code>cert</code> or <code>self-signed</code> "
    b"(see the documentation) to use it from another device.</p>"
    b"<p>Este equipo no admite esta direccion con TLS desactivado. Sin TLS, Caudal solo responde "
    b"en localhost, 127.0.0.1 y [::1]. Activa CAUDAL_TLS (<code>proxy</code>, <code>cert</code> "
    b"o <code>self-signed</code>) para usarlo desde otro dispositivo.</p>"
    b"</body></html>"
)


def foreign_read_refused(scope: Scope) -> bool:
    """A safe request that another site started and that is not a plain visit to a page
    (audit E-1). Unsafe methods are refused by the CSRF check; a browser without Fetch Metadata
    sends no ``Sec-Fetch-Site`` and is not affected."""
    if scope["method"] not in {"GET", "HEAD", "OPTIONS"}:
        return False
    if header(scope, b"sec-fetch-site") not in {"cross-site", "same-site"}:
        return False
    path = str(scope["path"])
    visit = (
        scope["method"] == "GET"
        and header(scope, b"sec-fetch-mode") == "navigate"
        and header(scope, b"sec-fetch-dest") == "document"
        and "text/html" in (header(scope, b"accept") or "")
    )
    return not visit or path.endswith(("/export", ".json"))


class BodyTooLarge(Exception):
    pass


def header(scope: Scope, name: bytes) -> str | None:
    for key, value in scope.get("headers", ()):
        if key == name:
            return bytes(value).decode("latin-1")
    return None


def text_header(scope: Scope, name: bytes) -> str | None:
    """A header that carries a person's name: Home Assistant sends it in UTF-8 (0.1.0.dev11; it
    was read as latin-1, so «José» showed as «JosÃ©»). Bytes that are not UTF-8 stay latin-1."""
    for key, value in scope.get("headers", ()):
        if key == name:
            raw = bytes(value)
            try:
                return raw.decode("utf-8")
            except UnicodeDecodeError:
                return raw.decode("latin-1")
    return None


def header_count(scope: Scope, name: bytes) -> int:
    return sum(1 for key, _ in scope.get("headers", ()) if key == name)


def host_only(value: str | None) -> str | None:
    """The host of a ``Host`` header without its port (``[::1]:8080`` -> ``[::1]``)."""
    if not value:
        return None
    text = value.strip().lower()
    if text.startswith("["):
        end = text.find("]")
        return text[: end + 1] if end > 0 else None
    if text.count(":") > 1:
        return None
    return text.rsplit(":", 1)[0] if ":" in text else text


def body_limit(method: str, path: str) -> int:
    if method not in {"POST", "PUT", "PATCH"}:
        return DEFAULT_BODY_LIMIT
    if path == _PP_PATH:
        return PP_BODY_LIMIT
    if path in _BACKUP_LIMITS:
        return _BACKUP_LIMITS[path]
    if path in _UPLOAD_PATHS or _HISTORY_PATH.search(path):
        return UPLOAD_BODY_LIMIT
    if _GRID_PATH.search(path):
        return GRID_BODY_LIMIT
    return DEFAULT_BODY_LIMIT


class EdgeMiddleware:
    def __init__(
        self, app: Callable[..., Awaitable[None]], *, config: AppConfig, hosts: tuple[str, ...]
    ) -> None:
        self.app = app
        self.config = config
        self.hosts = frozenset(hosts)

    # ------------------------------------------------------------------ entry

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        if scope["type"] != "http":
            await send({"type": "websocket.close", "code": 1008})
            return
        cid = new_correlation_id()
        state: dict[str, Any] = scope.setdefault("state", {})
        nonce = secrets.token_urlsafe(16)
        started = False
        tls, https = self._effective_tls(scope)
        state.update(cid=cid, nonce=nonce, effective_tls=tls, https=https)

        async def wrapped_send(message: MutableMapping[str, Any]) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                message["headers"] = self._response_headers(message.get("headers", ()), state, cid)
            await send(message)

        try:
            refusal = self._gate(scope, state)
            if refusal is None and foreign_read_refused(scope):
                refusal = 403, b"", "none"
            if refusal is not None:
                status, body, ctype = refusal
                if status == 403:
                    DENIALS.note("gate")
                await self._respond(wrapped_send, status, body, ctype)
                return
            limit = body_limit(scope["method"], scope["path"])
            too_large = _GRID_TOO_LARGE if _GRID_PATH.search(scope["path"]) else _TOO_LARGE
            declared = header(scope, b"content-length")
            if (
                declared is not None
                and declared.isascii()
                and declared.isdigit()
                and int(declared) > limit
            ):
                await self._respond(wrapped_send, 413, too_large, "json")
                return
            received = 0

            async def limited_receive() -> MutableMapping[str, Any]:
                nonlocal received
                message = await receive()
                if message["type"] == "http.request":
                    received += len(message.get("body", b""))
                    if received > limit:
                        raise BodyTooLarge
                return message

            await self.app(scope, limited_receive, wrapped_send)
        except BodyTooLarge:
            if not started:
                path = str(scope["path"])
                body = _GRID_TOO_LARGE if _GRID_PATH.search(path) else _TOO_LARGE
                await self._respond(wrapped_send, 413, body, "json")
        except Exception:  # noqa: BLE001 - last line of defence: a generic 500 with no data
            _log.error("E_UNHANDLED", exc_info=True)
            if not started:
                body = json.dumps({"error": "E_INTERNAL", "cid": cid}).encode()
                await self._respond(wrapped_send, 500, body, "json")

    # ------------------------------------------------------------------ pieces

    def _peer(self, scope: Scope) -> str | None:
        client = scope.get("client")
        return str(client[0]) if client else None

    def _effective_tls(self, scope: Scope) -> tuple[TlsMode, bool]:
        """(effective TLS mode, request believed to be HTTPS)."""
        cfg = self.config
        if cfg.mode is Mode.INGRESS:
            return TlsMode.OFF, False
        if cfg.tls is TlsMode.PROXY:
            trusted = self._peer(scope) in cfg.trusted_proxies
            forwarded = (header(scope, b"x-forwarded-proto") or "").strip().lower()
            if trusted and forwarded == "https":
                return TlsMode.PROXY, True
            return TlsMode.OFF, False  # not from the proxy or not HTTPS: loopback only
        return cfg.tls, scope.get("scheme") == "https"

    def _client_ip(self, scope: Scope) -> str:
        peer = self._peer(scope) or "unknown"
        if self.config.mode is Mode.STANDALONE and peer in self.config.trusted_proxies:
            forwarded = header(scope, b"x-forwarded-for")
            if forwarded:
                last = forwarded.split(",")[-1].strip()
                if 0 < len(last) <= 45:
                    return last
        return peer

    def _gate(self, scope: Scope, state: dict[str, Any]) -> tuple[int, bytes, str] | None:
        peer = self._peer(scope)
        path = str(scope["path"])
        state["client_ip"] = self._client_ip(scope)
        if self.config.mode is Mode.INGRESS:
            return self._gate_ingress(scope, state, peer, path)
        return self._gate_standalone(scope, state, peer, path)

    def _gate_ingress(
        self, scope: Scope, state: dict[str, Any], peer: str | None, path: str
    ) -> tuple[int, bytes, str] | None:
        if path == "/healthz" and peer in (LOOPBACK_IPS | {PROXY_IP}):
            return None
        if peer != PROXY_IP:
            return 403, b"", "none"  # direct access: no body, headers are not read (ING-S1)
        # A repeated identity header is never resolved by "first wins" (ING-S2, F5-B3).
        if any(header_count(scope, name) > 1 for name in _IDENTITY_HEADERS):
            return 403, b"", "none"
        user_id = valid_ha_user_id(header(scope, b"x-remote-user-id"))
        if user_id is None:
            return 403, b"", "none"
        state["ha_user_id"] = user_id
        state["ha_username"] = text_header(scope, b"x-remote-user-name")
        state["ha_display_name"] = text_header(scope, b"x-remote-user-display-name")
        state["ingress_path"] = valid_ingress_path(header(scope, b"x-ingress-path")) or ""
        return None

    def _gate_standalone(
        self, scope: Scope, state: dict[str, Any], peer: str | None, path: str
    ) -> tuple[int, bytes, str] | None:
        if path == "/healthz":
            local = LOOPBACK_IPS | set(self.config.trusted_proxies)
            if peer not in local:
                return 403, FORBIDDEN_BODY, "json"
        host = host_only(header(scope, b"host"))
        tls = state["effective_tls"]
        allowed = (
            frozenset(("localhost", "127.0.0.1", "[::1]")) if tls is TlsMode.OFF else self.hosts
        )
        if host is None or host not in allowed:
            if tls is TlsMode.OFF:
                return 400, TLS_OFF_PAGE, "html"
            return 400, b"Invalid host header", "text"
        return None

    def _response_headers(
        self, existing: Any, state: dict[str, Any], cid: str
    ) -> list[tuple[bytes, bytes]]:
        out = [(k, v) for k, v in existing if k.lower() not in (b"server", b"x-powered-by")]
        names = {k.lower() for k, _ in out}
        extra = security_headers(
            state["nonce"], mode=self.config.mode, tls=state["effective_tls"], https=state["https"]
        )
        out.extend((k, v) for k, v in extra if k not in names)
        if b"cache-control" not in names:
            out.append((b"cache-control", b"no-store"))
            out.append((b"pragma", b"no-cache"))
        # API responses are data for scripts, never pages (ASVS 14.4.2): a browser that is sent
        # to one downloads it instead of rendering it.
        is_json = any(
            k.lower() == b"content-type" and v.lower().startswith(b"application/json")
            for k, v in out
        )
        if is_json and b"content-disposition" not in names:
            out.append((b"content-disposition", b'attachment; filename="api.json"'))
        out.append((b"x-correlation-id", cid.encode("ascii")))
        return out

    @staticmethod
    async def _respond(send: Send, status: int, body: bytes, kind: str) -> None:
        ctype = {
            "json": b"application/json",
            "html": b"text/html; charset=utf-8",
            "text": b"text/plain; charset=utf-8",
            "none": b"",
        }[kind]
        headers = [(b"content-length", str(len(body)).encode())]
        if ctype:
            headers.append((b"content-type", ctype))
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": body})


__all__ = ["EdgeMiddleware", "correlation_id", "host_only"]
