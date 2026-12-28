"""The FastAPI application factory (SPEC 8.6, 9)."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from jinja2 import TemplateError
from sqlalchemy.exc import IntegrityError
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.api.config import AppConfig
from app.api.edge import EdgeMiddleware
from app.api.errors import FORBIDDEN_BODY, ApiError, domain_error, error_payload
from app.api.render import is_htmx, render, wants_json
from app.api.routes import load_all
from app.api.routing import build_router
from app.api.services import Services, build_services
from app.auth.ha import HaRoleError
from app.auth.passwords import HasherBusyError
from app.auth.users import AuthError
from app.cashflow.errors import CashflowDomainError
from app.core.calc.flags import CalcError
from app.core.calc.model import AssetError, FxMissing, LoanError
from app.imports.types import ImportError_
from app.logging import log_event
from app.portfolios.service import PortfolioError
from app.prices.keys import KeyStoreError
from app.prices.price_csv import PriceCsvError
from app.prices.service import ServiceError
from app.prices.settings import SettingError
from app.prices.types import ProviderError
from app.wealth.errors import WealthError

_log = logging.getLogger("caudal.api")


_HTML_ERROR_STATUSES = frozenset({400, 403, 404, 409, 500, 503})


def _is_browser_navigation(request: Request) -> bool:
    """A browser asking for a page: ``text/html`` accepted, no HTMX, no ``.json`` route."""
    return (
        "text/html" in request.headers.get("accept", "")
        and not is_htmx(request)
        and not wants_json(request)
    )


def _html_error(request: Request, error: ApiError) -> Response | None:
    """The translated error page (``error.html``); None when it cannot be rendered, so the JSON
    answer is the fallback. The page depends only on the closed code, never on the id asked for
    (a guest gets the same 403 for an existing and a missing item)."""
    if error.status not in _HTML_ERROR_STATUSES or not _is_browser_navigation(request):
        return None
    try:
        return render(
            request,
            "error.html",
            {
                "status": error.status,
                "code": error.code,
                "message": "",
                "cid": getattr(request.state, "cid", None),
            },
            status=error.status,
            headers=error.headers,
        )
    except (TemplateError, AttributeError, KeyError, LookupError):
        log_event(_log, logging.WARNING, "E_ERROR_PAGE")
        return None


def _api_response(error: ApiError, request: Request | None = None) -> Response:
    if request is not None:
        page = _html_error(request, error)
        if page is not None:
            return page
    if error.status == 403 and error.code == "E_FORBIDDEN":
        return Response(FORBIDDEN_BODY, status_code=403, media_type="application/json")
    if 300 <= error.status < 400:
        return Response(status_code=error.status, headers=error.headers)
    return JSONResponse(error_payload(error), status_code=error.status, headers=error.headers)


async def _on_api_error(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, ApiError)  # noqa: S101  # nosec B101
    return _api_response(exc, request)


async def _on_domain_error(request: Request, exc: Exception) -> Response:
    translated = domain_error(exc)
    return _api_response(translated or ApiError(400, "E_BAD_REQUEST"), request)


async def _on_http_exception(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, HTTPException)  # noqa: S101  # nosec B101
    status = exc.status_code
    # SPEC 9 (phase 8a): the POSTs of the old planned expenses no longer exist. Only their GET
    # redirects remain, so the router answers 405 for them; they are 404.
    if status == 405 and request.scope.get("path", "").startswith("/planned-expenses"):
        status = 404
    code = {404: "E_NOT_FOUND", 405: "E_METHOD_NOT_ALLOWED"}.get(status, "E_HTTP")
    return _api_response(ApiError(status, code), request)


async def _on_fx_missing(request: Request, exc: Exception) -> Response:
    """A calculation that needs an exchange rate that is not stored: a readable answer, never a
    500 for the whole page (the screens that can leave the account out already do)."""
    log_event(_log, logging.WARNING, "E_FX_MISSING")
    return _api_response(ApiError(409, "E_FX_MISSING"), request)


async def _on_calc_error(request: Request, exc: Exception) -> Response:
    """Data the engine cannot calculate, met by a route that does not handle it itself."""
    assert isinstance(exc, CalcError)  # noqa: S101  # nosec B101
    log_event(_log, logging.WARNING, "E_CALC")
    return _api_response(ApiError(409, exc.code), request)


async def _on_integrity(request: Request, exc: Exception) -> Response:
    unique = "UNIQUE" in str(getattr(exc, "orig", "")).upper()
    return _api_response(
        ApiError(409 if unique else 400, "E_NAME_CONFLICT" if unique else "E_CONSTRAINT"), request
    )


def create_app(config: AppConfig, *, services: Services | None = None, **options: Any) -> FastAPI:
    """Build the application: modes, routes, middleware and background jobs."""
    load_all()
    svc = services or build_services(config, **options)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        # Leftovers of a crash (uploads, spooled files) are removed before serving (ASVS 8.1.2).
        await run_in_threadpool(svc.tmp.purge)
        svc.maintenance.schedule(svc.scheduler)
        svc.scheduler.start()
        if svc.mqtt is not None:
            await run_in_threadpool(svc.mqtt.start)
        log_event(_log, logging.INFO, "APP_STARTED")
        try:
            yield
        finally:
            if svc.mqtt is not None:
                await run_in_threadpool(svc.mqtt.stop)
            if svc.scheduler.running:
                svc.scheduler.shutdown(wait=False)

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, debug=False, lifespan=lifespan)
    app.state.services = svc
    app.include_router(build_router(config.mode))
    app.add_exception_handler(ApiError, _on_api_error)
    app.add_exception_handler(HTTPException, _on_http_exception)
    for cls in (
        PermissionError,
        ImportError_,
        CashflowDomainError,
        ServiceError,
        SettingError,
        KeyStoreError,
        PriceCsvError,
        AuthError,
        HaRoleError,
        HasherBusyError,
        ProviderError,
        WealthError,
        LoanError,
        PortfolioError,
        AssetError,
    ):
        app.add_exception_handler(cls, _on_domain_error)
    app.add_exception_handler(IntegrityError, _on_integrity)
    app.add_exception_handler(FxMissing, _on_fx_missing)
    app.add_exception_handler(CalcError, _on_calc_error)
    app.add_middleware(EdgeMiddleware, config=config, hosts=svc.hosts)
    return app
