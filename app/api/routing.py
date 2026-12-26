"""Route registry: every route declares its level here and nowhere else (SPEC 9, 8.6).

Handlers are registered with ``@route(method, path, access)``; there is no default level, so a
route without a declaration cannot exist (the semgrep rule ``caudal.require-level`` forbids the
FastAPI decorators and ``add_api_route`` outside this module, and a test walks ``app.routes``).
``build_router`` turns the registry into a router for one mode: routes that do not exist in a
mode (SPEC 9: «solo SA», «solo HA») are simply absent there (404).
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from fastapi import APIRouter, Depends
from starlette.requests import Request
from starlette.responses import Response

from app.api.access import Access
from app.api.deps import require_level
from app.api.errors import ApiError
from app.auth.modes import Mode

_log = logging.getLogger("caudal.api")

Handler = Callable[[Request], Awaitable[Response]]


@dataclass(frozen=True)
class RouteDef:
    method: str
    path: str
    access: Access
    handler: Handler
    only: Mode | None = None  # None: both modes
    # False: changes nothing that a figure is computed from (a preview, a sign-in, an export):
    # the caches and the sensors are left alone
    writes: bool = True

    def exists_in(self, mode: Mode) -> bool:
        return self.only is None or self.only is mode


ROUTES: list[RouteDef] = []


def route(
    method: str, path: str, access: Access, *, only: Mode | None = None, writes: bool = True
) -> Callable[[Handler], Handler]:
    """Register ``handler`` for ``method path`` with its mandatory level."""

    def decorator(handler: Handler) -> Handler:
        ROUTES.append(RouteDef(method.upper(), path, access, handler, only, writes))
        return handler

    return decorator


def _with_change_hook(definition: RouteDef) -> Handler:
    """After a successful unsafe request, tell the services that data may have changed."""
    handler = definition.handler
    if definition.method in {"GET", "HEAD", "OPTIONS"} or not definition.writes:
        return handler

    async def wrapped(request: Request) -> Response:
        response = await handler(request)
        if response.status_code < 400:
            request.app.state.services.data_changed()
        return response

    return wrapped


def _guarded(handler: Handler) -> Handler:
    """An exception that no handler of the application knows becomes ``ApiError(500)`` here,
    inside the application, so that a browser gets the error page (with the correlation id and a
    way out) instead of the bare JSON answer of the edge. The trace is logged as the edge does."""

    async def wrapped(request: Request) -> Response:
        try:
            return await handler(request)
        except Exception as exc:
            handlers = request.app.exception_handlers
            if any(cls in handlers for cls in type(exc).__mro__ if cls is not Exception):
                raise
            _log.error("E_UNHANDLED", exc_info=True)
            raise ApiError(500, "E_INTERNAL") from None

    return wrapped


def build_router(mode: Mode) -> APIRouter:
    router = APIRouter()
    for definition in ROUTES:
        if not definition.exists_in(mode):
            continue
        router.add_api_route(
            definition.path,
            _guarded(_with_change_hook(definition)),
            methods=[definition.method],
            dependencies=[Depends(require_level(definition.access))],
            response_model=None,
            include_in_schema=False,
            response_class=Response,
            name=f"{definition.method} {definition.path}",
        )
    return router
