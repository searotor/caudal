"""``require_level``: the dependency every route declares (SPEC 8.6, THREAT_MODEL WEB-E2).

Order of checks, none of which touches a domain object (so the answer and its time do not depend
on whether an id exists, WEB-I4): identity from the database, level, CSRF token and, for the
sensitive routes, re-authentication or typed confirmation. A denied level is always the same
generic 403.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request

from app.api.access import Access, Principal
from app.api.body import read_body
from app.api.denials import DENIALS
from app.api.errors import ApiError, Denied
from app.auth.csrf import ANONYMOUS
from app.auth.ha import typed_confirmation_ok
from app.auth.modes import Mode
from app.core.types import ROLE_RANK

if TYPE_CHECKING:
    from app.api.services import Services

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
ACCESS_ATTR = "__caudal_access__"


def services(request: Request) -> Services:
    svc: Services = request.app.state.services
    return svc


def principal_of(request: Request) -> Principal:
    """The authenticated principal (only valid in routes whose level is not P)."""
    principal: Principal | None = getattr(request.state, "principal", None)
    if principal is None:
        raise ApiError(401, "E_AUTH_REQUIRED")
    return principal


def _wants_html(request: Request) -> bool:
    accept = request.headers.get("accept", "")
    return (
        request.method == "GET"
        and "text/html" in accept
        and request.headers.get("hx-request") is None
    )


def _unauthenticated(request: Request) -> ApiError:
    if _wants_html(request):
        return ApiError(303, "E_AUTH_REQUIRED", headers={"Location": "/login"})
    return ApiError(401, "E_AUTH_REQUIRED")


_DEFAULT_PORTS = {"http": 80, "https": 443}


def _origin_of(text: str) -> tuple[str, str, int] | None:
    """(scheme, host, effective port) of an origin; None for anything else (``null``, a path,
    user information...)."""
    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError:
        return None
    default = _DEFAULT_PORTS.get(parts.scheme)
    extra = parts.path or parts.query or parts.fragment or "@" in parts.netloc
    if default is None or not parts.hostname or extra:
        return None
    return parts.scheme, parts.hostname, default if port is None else port


def _same_origin(request: Request) -> bool:
    """The browser says the request comes from this origin. Without Fetch Metadata, standalone
    mode asks for an ``Origin`` equal to its own (scheme and the Host the edge already checked):
    otherwise a foreign page could sign a victim in with the anonymous token (audit H-2). In
    Ingress mode the app does not know the origin of Home Assistant and there is no anonymous
    form, so the token bound to the user is the defence."""
    site = request.headers.get("sec-fetch-site")
    if site is not None:
        return site == "same-origin"
    if services(request).config.mode is Mode.INGRESS:
        return True
    scheme = "https" if request.state.https else "http"
    origin = _origin_of(request.headers.get("origin", ""))
    return origin is not None and origin == _origin_of(
        f"{scheme}://{request.headers.get('host', '')}"
    )


async def _check_csrf(request: Request, principal: Principal | None) -> None:
    if not _same_origin(request):
        DENIALS.note("csrf")
        raise Denied
    body = await read_body(request)
    token = request.headers.get("x-csrf-token") or body.csrf_token
    identity = principal.csrf_identity if principal is not None else ANONYMOUS
    if not token or not services(request).csrf.verify(identity, token):
        DENIALS.note("csrf")
        raise Denied


def require_level(access: Access) -> Callable[[Request], Awaitable[Principal | None]]:
    """FastAPI dependency enforcing ``access`` (declared for every route in ``routing.route``)."""

    async def dependency(request: Request) -> Principal | None:
        sv = services(request)
        unsafe = request.method not in SAFE_METHODS
        principal = await run_in_threadpool(sv.identity.resolve, request)
        request.state.principal = principal
        if access.role is None:
            if unsafe:
                await _check_csrf(request, principal)
            return principal
        if principal is None:
            raise _unauthenticated(request)
        if ROLE_RANK[principal.role] < ROLE_RANK[access.role]:
            DENIALS.note("level")
            raise Denied
        if principal.must_change_password and not access.pending_password:
            raise ApiError(403, "E_PASSWORD_CHANGE_REQUIRED")
        if unsafe:
            await _check_csrf(request, principal)
            body = await read_body(request)
            ingress = sv.config.mode is Mode.INGRESS
            needs_typed = access.confirm or (access.reauth and ingress)
            if needs_typed and not typed_confirmation_ok(body.confirmation):
                raise ApiError(403, "E_CONFIRMATION_REQUIRED")
            if access.reauth and not ingress and not principal.reauth_ok:
                raise ApiError(403, "E_REAUTH_REQUIRED")
        return principal

    dependency_any: Any = dependency
    setattr(dependency_any, ACCESS_ATTR, access)
    return dependency
