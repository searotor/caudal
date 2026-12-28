"""Income and expense reports (SPEC 9, 5.11, 5.12): `/reports*`, read only, `viewer`.

The page and each `.json` get the same dictionary; the page also gets the option lists of the
filters and the query of its export links.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import Field
from starlette.requests import Request
from starlette.responses import Response

from app.api.access import V
from app.api.body import parse_query
from app.api.render import is_htmx, json_response, render, wants_json
from app.api.routes.common import actor_of, me, path_id, run, run_export, sv
from app.api.routes.lookups import reference_names
from app.api.routing import route
from app.api.serialize import to_jsonable
from app.budget.observations import SPENDING
from app.core.calc.reports import CompareMode
from app.reports.service import (
    CounterpartyQuery,
    ExportQuery,
    NetWorthQuery,
    ReportQuery,
    SeriesQuery,
    SideQuery,
    XoQuery,
)

Tab = Literal[
    "breakdown",
    "category",
    "compare",
    "flow",
    "heatmap",
    "counterparties",
    "networth",
    "savings_rate",
    "fixed_variable",
]
# The filters an export link repeats.
_EXPORT_PARAMS = frozenset(
    {
        "period",
        "ref",
        "from",
        "to",
        "account",
        "holder",
        "category",
        "uncat",
        "compare",
        "side",
        "category_id",
        "end",
        "months",
        "xo",
        "exact",
    }
)


class PageQuery(ReportQuery):
    tab: Tab = "breakdown"
    side: Literal["income", "expense"] = "expense"
    category_id: int | None = Field(default=None, ge=1, le=2**62)
    end: str | None = Field(default=None, max_length=7)
    months: int = 12
    range: Literal["1y", "5y", "all"] = "1y"
    group: Literal["kind", "asset_class"] = "kind"
    xo: int | None = Field(default=None, ge=0, le=1)
    exact: int | None = Field(default=None, ge=0, le=1)


def _common[Q: ReportQuery](query: PageQuery, model: type[Q], **extra: Any) -> Q:
    """The common filters of a page, without the boxes that its period does not use."""
    ranged = query.period == "range"
    values: dict[str, Any] = {
        "period": query.period,
        "ref": None if ranged else query.ref,
        "from": query.from_ if ranged else None,
        "to": query.to if ranged else None,
        "account": query.account,
        "holder": query.holder,
        "category": query.category,
        "uncat": query.uncat,
        "compare": query.compare,
    }
    values.update(extra)
    return model.model_validate(values)


def _series_query(query: PageQuery) -> SeriesQuery:
    return SeriesQuery(
        account=query.account,
        holder=query.holder,
        end=query.end,
        months=query.months,
        xo=query.xo,
    )


def _page_data(request: Request, query: PageQuery) -> dict[str, Any]:
    reports, actor, locale = sv(request).reports, actor_of(request), me(request).locale
    tab = query.tab
    if tab == "networth":
        return reports.networth(actor, query.range, query.group)
    if tab in ("savings_rate", "fixed_variable"):
        method = reports.savings_rate if tab == "savings_rate" else reports.fixed_variable
        return method(actor, _series_query(query), locale=locale)
    if tab == "flow":
        return reports.flow(actor, _common(query, ReportQuery), locale=locale)
    if tab == "heatmap":
        return reports.heatmap(actor, _common(query, ReportQuery), query.side, locale=locale)
    if tab == "counterparties":
        texts = _common(query, CounterpartyQuery, side=query.side, exact=query.exact)
        return reports.counterparties(actor, texts, query.side, locale=locale)
    if tab == "compare":
        mode: CompareMode = "prev" if query.compare == "none" else query.compare
        return reports.compare(
            actor, _common(query, XoQuery, compare=mode, xo=query.xo), locale=locale
        )
    common = _common(query, XoQuery, xo=query.xo)
    if tab == "category":
        if query.category_id is not None:
            return reports.category(actor, query.category_id, common, locale=locale)
        meta = reports.breakdown(
            actor, _common(query, XoQuery, compare="none", xo=query.xo), locale=locale
        )
        return {
            **{k: meta[k] for k in ("currency", "period", "warnings", "unassigned_accounts")},
            "category_id": None,
            "points": [],
        }
    return reports.breakdown(actor, common, locale=locale)


@route("GET", "/reports", V)
async def reports_page(request: Request) -> Response:
    query = parse_query(PageQuery, request)
    services, actor, locale = sv(request), actor_of(request), me(request).locale

    def load() -> tuple[dict[str, Any], dict[str, Any]]:
        data = _page_data(request, query)
        lookups = reference_names(services, actor, locale, with_categories=True)
        return data, lookups

    data, lookups = await run(load)
    if wants_json(request):
        return json_response(data)
    pairs = [
        (k, v) for k, v in request.query_params.multi_items() if k in _EXPORT_PARAMS and v != ""
    ]
    if query.tab == "compare" and query.compare == "none":
        pairs = [(k, v) for k, v in pairs if k != "compare"] + [("compare", "prev")]
    context = {
        "data": to_jsonable(data),
        "tab": query.tab,
        "lookups": lookups,
        "categories": lookups["categories"],
        "accounts": [a for a in lookups["accounts"] if a["track_cashflow"]],
        "holders": lookups["holders"],
        "export_query": pairs,
        "today": services.today(),
    }
    if query.tab == "breakdown":  # the first one that is seen
        current = services.budget.current_month()
        found = await run(services.observations.top, actor, current, kinds=SPENDING)
        context["observations"] = to_jsonable(found)
    if query.tab == "savings_rate":
        notes = await run(
            services.reports.savings_notes, actor, _series_query(query), locale=locale
        )
        context["notes"] = to_jsonable(notes)
        # the household's cushion, whatever the filters
        summary = await run(services.summary.summary, actor)
        context["cushion"] = to_jsonable(
            {
                k: summary[k]
                for k in (
                    "coverage",
                    "liquidity",
                    "planned_expenses_horizon",
                    "horizon_months",
                    "currency",
                )
            }
        )
    template = f"reports/_{query.tab}.html" if is_htmx(request) else "reports/index.html"
    return render(request, template, context)


# ----------------------------------------------------------------------------- data


@route("GET", "/reports/breakdown.json", V)
async def breakdown_json(request: Request) -> Response:
    query = parse_query(XoQuery, request)
    reports, locale = sv(request).reports, me(request).locale
    return json_response(await run(reports.breakdown, actor_of(request), query, locale=locale))


@route("GET", "/reports/category/{id:int}.json", V)
async def category_json(request: Request) -> Response:
    query = parse_query(XoQuery, request)
    reports, locale = sv(request).reports, me(request).locale
    return json_response(
        await run(reports.category, actor_of(request), path_id(request), query, locale=locale)
    )


@route("GET", "/reports/compare.json", V)
async def compare_json(request: Request) -> Response:
    query = parse_query(XoQuery, request)
    reports, locale = sv(request).reports, me(request).locale
    return json_response(await run(reports.compare, actor_of(request), query, locale=locale))


@route("GET", "/reports/flow.json", V)
async def flow_json(request: Request) -> Response:
    query = parse_query(ReportQuery, request)
    reports, locale = sv(request).reports, me(request).locale
    data = await run(reports.flow, actor_of(request), query, locale=locale)
    data.pop("geometry")
    return json_response(data)


@route("GET", "/reports/heatmap.json", V)
async def heatmap_json(request: Request) -> Response:
    query = parse_query(SideQuery, request)
    reports, locale = sv(request).reports, me(request).locale
    return json_response(
        await run(reports.heatmap, actor_of(request), query, query.side, locale=locale)
    )


@route("GET", "/reports/counterparties.json", V)
async def counterparties_json(request: Request) -> Response:
    query = parse_query(CounterpartyQuery, request)
    reports, locale = sv(request).reports, me(request).locale
    return json_response(
        await run(reports.counterparties, actor_of(request), query, query.side, locale=locale)
    )


@route("GET", "/reports/networth.json", V)
async def networth_json(request: Request) -> Response:
    query = parse_query(NetWorthQuery, request)
    reports = sv(request).reports
    return json_response(await run(reports.networth, actor_of(request), query.range, query.group))


@route("GET", "/reports/savings-rate.json", V)
async def savings_rate_json(request: Request) -> Response:
    query = parse_query(SeriesQuery, request)
    reports, locale = sv(request).reports, me(request).locale
    return json_response(await run(reports.savings_rate, actor_of(request), query, locale=locale))


@route("GET", "/reports/fixed-variable.json", V)
async def fixed_variable_json(request: Request) -> Response:
    query = parse_query(SeriesQuery, request)
    reports, locale = sv(request).reports, me(request).locale
    return json_response(await run(reports.fixed_variable, actor_of(request), query, locale=locale))


class ExportPageQuery(ExportQuery):
    category_id: int | None = Field(default=None, ge=1, le=2**62)


@route("GET", "/reports/export", V)
async def reports_export(request: Request) -> Response:
    query = parse_query(ExportPageQuery, request)
    services, actor, locale = sv(request), actor_of(request), me(request).locale
    values = {k: getattr(query, k) for k in ExportQuery.model_fields}
    values["from"] = values.pop("from_")
    if query.category_id is not None:
        values["id"] = query.category_id
    export = ExportQuery.model_validate(values)

    def build() -> tuple[bytes, str, date]:
        content, media = services.reports.export(
            actor, export.report, export, export.format, locale=locale
        )
        return content, media, services.today()

    content, media, today = await run_export(actor, build)
    name = f"caudal-{export.report}-{today:%Y%m%d}.{export.format}"
    return Response(
        content,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
