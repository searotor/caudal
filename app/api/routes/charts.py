"""The series of the charts: the household and each scope."""

from __future__ import annotations

from datetime import timedelta
from typing import Any, get_args

from pydantic import Field
from starlette.requests import Request
from starlette.responses import Response

from app.api.access import V
from app.api.body import Model, parse_query
from app.api.errors import ApiError
from app.api.render import respond
from app.api.routes.common import (
    actor_of,
    row_or_404,
    run,
    sv,
)
from app.api.routing import route
from app.core.calc.periods import Period, period_start
from app.core.roles import require_viewer
from app.core.types import (
    Actor,
    Scope,
    ScopeKind,
)
from app.db import models as m


class SeriesQuery(Model):
    range: str = Field(default="1y", pattern=r"^(1m|6m|ytd|1y|5y|all)$")


_MAX_POINTS = 400


def _period(span: str) -> Period:
    for name in get_args(Period):
        if name == span:
            return name  # type: ignore[no-any-return]
    raise ApiError(400, "E_BAD_REQUEST")


_CLASSES_SET = frozenset(
    {"equity", "fixed_income", "money_market", "mixed", "real_estate", "commodity", "other"}
)


def _series(services: Any, actor: Actor, scope: Scope, span: str) -> dict[str, Any]:
    engine = services.summary.engine(actor)
    today = engine.today
    firsts = [engine.calc.first_activity(a) for a in engine.ledger.accounts]
    first = min((d for d in firsts if d is not None), default=None)
    start = period_start(_period(span), today, first_activity=first)
    points = engine.calc.daily(scope, start, today)
    opening = engine.calc.value(scope, start - timedelta(days=1))
    contributed = opening
    rows: list[dict[str, Any]] = []
    for p in points:
        contributed += p.inflow + p.outflow
        rows.append({"on": p.on, "value": p.value, "contributed": contributed})
    if len(rows) > _MAX_POINTS:
        step = -(-len(rows) // _MAX_POINTS)
        last = rows[-1]
        rows = rows[::step]
        if rows[-1]["on"] != last["on"]:
            rows.append(last)
    return {"currency": engine.ledger.base_currency, "points": rows}


@route("GET", "/charts/household/series.json", V)
async def chart_household(request: Request) -> Response:
    query = parse_query(SeriesQuery, request)
    services, actor = sv(request), actor_of(request)
    data = await run(_series, services, actor, Scope(ScopeKind.HOUSEHOLD), query.range)
    return respond(request, data)


_SCOPE_MODELS = {
    "account": m.Account,
    "holder": m.Holder,
    "institution": m.Institution,
    "instrument": m.Instrument,
}


@route("GET", "/charts/{scope_kind}/{ref}/series.json", V)
async def chart_scope(request: Request) -> Response:
    query = parse_query(SeriesQuery, request)
    services, actor = sv(request), actor_of(request)
    kind = str(request.path_params["scope_kind"])
    ref = str(request.path_params["ref"])

    def load() -> dict[str, Any]:
        require_viewer(actor)
        scope: Scope
        if kind == "asset_class":
            if ref not in _CLASSES_SET:
                raise ApiError(404, "E_NOT_FOUND")
            scope = Scope(ScopeKind.ASSET_CLASS, ref)
        elif kind in _SCOPE_MODELS and ref.isascii() and ref.isdigit() and len(ref) <= 12:
            with services.factory() as session:
                row_or_404(session, _SCOPE_MODELS[kind], int(ref))
            scope = Scope(ScopeKind(kind), int(ref))
        else:
            raise ApiError(404, "E_NOT_FOUND")
        return _series(services, actor, scope, query.range)

    return respond(request, await run(load))
