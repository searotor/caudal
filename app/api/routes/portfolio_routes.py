"""The portfolios of the user and their reports (SPEC 16.4.7): `/portfolios*`.

Reading is `viewer`, every change is `admin` with CSRF. The simulations carry amounts, so they
are `POST`s that write nothing: the amount never is in an address. The groups of a portfolio
only change how it is shown: weights and charts are of the whole of it (SPEC 16.4.2).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator
from sqlalchemy import func, select
from starlette.requests import Request
from starlette.responses import Response

from app.api.access import A, V
from app.api.body import Model, parse, parse_query, read_body
from app.api.errors import ApiError
from app.api.render import respond
from app.api.routes.common import actor_of, me, ok, path_id, run, run_export, sv
from app.api.routes.lookups import reference_names
from app.api.routing import route
from app.core.calc.flags import Flag
from app.core.calc.periods import period_start
from app.core.roles import require_viewer
from app.core.textcheck import PlainText
from app.db import models as m
from app.db.audit import AuditAction, write_audit
from app.i18n import translations
from app.portfolios.analysis import REVIEW_DROP, REVIEW_SALE
from app.portfolios.review import main_line
from app.portfolios.service import PortfolioDetail, PortfolioInput, ReferenceInput, TargetInput
from app.portfolios.types import ReportScope, ReportScopeKind, ReviewLine
from app.prices import settings as price_settings
from app.reports.export import ReportTable, calc_cell, export_table

MAX_AMOUNT = Decimal("1000000000000")
MAX_POSITIONS = 500
CENT = Decimal("0.01")
# The reports there are pages for, in the order of SPEC 16.4.3.
REPORTS = ("result", "comparison", "allocation", "sale", "costs", "falls", "concentration")
REVIEW = "review"  # the seven answers in one page
_ID = r"[1-9][0-9]{0,17}"
_SCOPE = rf"^(all|(portfolio|holder|institution):{_ID})$"
_POSITION = rf"^{_ID}:{_ID}$"

Period = Literal["ytd", "1y", "5y", "all", "custom"]


class ReportQuery(Model):
    scope: str = Field(default="all", pattern=_SCOPE)
    period: Period = "1y"
    from_: date | None = Field(default=None, alias="from")
    to: date | None = None
    reference_id: int | None = Field(default=None, ge=1, le=2**62)
    sales: Literal["0", "1"] = "0"  # the sales of shares and ETF, only when asked for
    # suppositions of the costs and the falls: percentages, never amounts
    return_pct: Decimal | None = Field(default=None, ge=-20, le=100, decimal_places=4)
    equity_drop_pct: Decimal = Field(default=REVIEW_DROP, ge=0, le=100, decimal_places=2)

    @model_validator(mode="before")
    @classmethod
    def _blank(cls, value: Any) -> Any:
        # a form sent without JavaScript carries its empty controls
        return {k: v for k, v in value.items() if v != ""}


class ExportQuery(ReportQuery):
    format: Literal["csv", "xlsx", "ods"] = "csv"


class NameBody(Model):
    name: PlainText = Field(min_length=1, max_length=80)


class PortfolioBody(NameBody):
    band_points: Decimal = Field(default=Decimal(5), ge=0, le=100, decimal_places=2)
    # typed as a percentage of the target: 25 is a quarter of it
    band_ratio_pct: Decimal = Field(default=Decimal(25), ge=0, le=100, decimal_places=2)
    max_sale_cost: Decimal = Field(default=Decimal(0), ge=0, le=MAX_AMOUNT, decimal_places=4)
    price_buffer_pct: Decimal = Field(default=Decimal(0), ge=0, le=20, decimal_places=2)
    reference_id: int | None = Field(default=None, ge=1, le=2**62)

    def portfolio(self) -> PortfolioInput:
        return PortfolioInput(
            self.name,
            self.band_points,
            self.band_ratio_pct / 100,
            self.max_sale_cost,
            self.price_buffer_pct,
            self.reference_id,
        )


class FromAccountBody(NameBody):
    account_id: int = Field(ge=1, le=2**62)


class ArchiveBody(Model):
    archived: bool


class EmptyBody(Model):
    pass


class PositionsBody(Model):
    positions: list[str] = Field(default_factory=list, max_length=MAX_POSITIONS)

    @field_validator("positions")
    @classmethod
    def _pairs(cls, value: list[str]) -> list[str]:
        if not all(re.fullmatch(_POSITION, v) for v in value):
            raise ValueError("positions")
        return value

    def pairs(self) -> list[tuple[int, int]]:
        return [(int(a), int(i)) for a, i in (v.split(":") for v in self.positions)]


class TargetRow(Model):
    instrument_id: int | None = Field(default=None, ge=1, le=2**62)
    target_pct: Decimal | None = Field(default=None, ge=0, le=100, decimal_places=2)
    min_buy: Decimal = Field(default=Decimal(0), ge=0, le=MAX_AMOUNT, decimal_places=4)
    fractional: bool = False
    tax_free_switch: bool | None = None
    buy_account_id: int | None = Field(default=None, ge=1, le=2**62)


class TargetsBody(Model):
    targets: list[TargetRow] = Field(default_factory=list, max_length=MAX_POSITIONS)

    @model_validator(mode="after")
    def _rows(self) -> TargetsBody:
        if any(r.instrument_id is None and r.target_pct is not None for r in self.targets):
            raise ValueError("targets")  # a percentage for no instrument
        return self

    def inputs(self) -> list[TargetInput]:
        return [
            TargetInput(
                r.instrument_id,
                r.target_pct,
                r.min_buy,
                r.fractional,
                r.tax_free_switch,
                r.buy_account_id,
            )
            for r in self.targets
            if r.instrument_id is not None  # the empty row to add an instrument
        ]


class PartRow(Model):
    instrument_id: int | None = Field(default=None, ge=1, le=2**62)
    weight: Decimal | None = Field(default=None, gt=0, le=100, decimal_places=2)


class ReferenceBody(NameBody):
    kind: Literal["mix", "fixed"]
    annual_rate_pct: Decimal | None = Field(default=None, ge=-20, le=100, decimal_places=4)
    parts: list[PartRow] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def _complete(self) -> ReferenceBody:
        chosen = [p for p in self.parts if p.instrument_id is not None or p.weight is not None]
        if self.kind == "fixed":
            if self.annual_rate_pct is None:
                raise ValueError("annual_rate_pct")
            return self
        ids = [p.instrument_id for p in chosen]
        if not chosen or any(p.instrument_id is None or p.weight is None for p in chosen):
            raise ValueError("parts")
        if len(set(ids)) != len(ids):
            raise ValueError("parts")
        return self

    def reference(self) -> ReferenceInput:
        if self.kind == "fixed":
            return ReferenceInput(self.name, annual_rate_pct=self.annual_rate_pct)
        parts = {
            p.instrument_id: p.weight
            for p in self.parts
            if p.instrument_id is not None and p.weight is not None
        }
        return ReferenceInput(self.name, parts=parts)


class AmountBody(Model):
    amount: Decimal = Field(gt=0, le=MAX_AMOUNT, decimal_places=2)


class SaleBody(AmountBody):
    scope: str = Field(default="all", pattern=_SCOPE)


def _scope(text: str) -> ReportScope:
    kind, _, number = text.partition(":")
    scope_kind: ReportScopeKind = kind  # type: ignore[assignment]  # the pattern closes it
    return ReportScope(scope_kind, int(number) if number else None)


def _bars(values: Sequence[Decimal]) -> list[dict[str, str]]:
    """Where each bar of a horizontal chart starts and how long it is, in % of the drawing. A
    loss goes to the left of zero, so its sign is seen without colour."""
    low = min([Decimal(0), *values])
    span = max([Decimal(0), *values]) - low or Decimal(1)
    zero = -low / span * 100
    out = []
    for value in values:
        width = abs(value) / span * 100
        x = zero if value >= 0 else zero - width
        out.append({"x": str(x.quantize(CENT)), "width": str(width.quantize(CENT))})
    return out


def _context(request: Request, data: dict[str, Any]) -> dict[str, Any]:
    """The names, the currency and the portfolios that a page of this module shows."""
    services, actor = sv(request), actor_of(request)
    data["lookups"] = reference_names(services, actor, me(request).locale)
    with services.factory() as session:
        data["currency"] = price_settings.base_currency(session)
    data["portfolios"] = services.portfolios.rows(actor)
    return data


# --------------------------------------------------------------------------- my portfolios


@route("GET", "/portfolios", V)
async def portfolios_page(request: Request) -> Response:
    services, actor = sv(request), actor_of(request)

    def load() -> dict[str, Any]:
        data: dict[str, Any] = {
            "proposals": services.portfolios.proposals(actor),
            "references": services.portfolios.references(actor),
        }
        _context(request, data)
        data["gains"] = {r.id: r.value - r.cost for r in data["portfolios"]}
        return data

    return respond(request, await run(load), page="portfolios/list.html")


def _instrument_rows(detail: PortfolioDetail) -> list[dict[str, Any]]:
    """One row per instrument, whatever the accounts it is held in: the targets are of the
    instrument. In the order of the groups, then as the service gives them."""
    rows: dict[int, dict[str, Any]] = {}
    for p in detail.positions:
        row = rows.get(p.instrument_id)
        if row is None:
            rows[p.instrument_id] = {
                "instrument_id": p.instrument_id,
                "group": p.group,
                "kind": p.kind,
                "account_ids": [] if p.account_id is None else [p.account_id],
                "units": p.units,
                "value": p.value,
                "cost": p.cost,
                "pct": p.pct,
                "price_on": p.price_on,
            }
            continue
        if p.account_id is not None:
            row["account_ids"].append(p.account_id)
        row["units"] += p.units
        for key, value in (("value", p.value), ("cost", p.cost), ("pct", p.pct)):
            # one part unknown: the sum is unknown, never a partial one
            row[key] = None if value is None or row[key] is None else row[key] + value
        if p.price_on is not None:
            row["price_on"] = min(row["price_on"] or p.price_on, p.price_on)
    for row in rows.values():
        value, cost = row["value"], row["cost"]
        row["gain"] = None if value is None or cost is None else value - cost
        target = detail.targets.get(row["instrument_id"])
        row["target_pct"] = None if target is None else target.target_pct
    return list(rows.values())


def _detail_data(request: Request, portfolio_id: int) -> dict[str, Any]:
    services, actor = sv(request), actor_of(request)
    detail = services.portfolios.detail(actor, portfolio_id)
    rows = _instrument_rows(detail)
    data: dict[str, Any] = {
        "detail": detail,
        "rows": rows,
        "changed": {
            i: t.min_buy != 0
            or t.fractional
            or t.tax_free_switch is not None
            or t.buy_account_id is not None
            for i, t in detail.targets.items()
        },
        "chart": {"points": [{"on": d, "value": v, "cost": c} for d, v, c in detail.points]},
        "band_ratio_pct": (detail.settings.band_ratio * 100).normalize(),
        "free": services.portfolios.free_positions(actor),
        "references": services.portfolios.references(actor),
    }
    return _context(request, data)


@route("GET", "/portfolios/{id:int}", V)
async def portfolio_page(request: Request) -> Response:
    data = await run(_detail_data, request, path_id(request))
    return respond(request, data, page="portfolios/detail.html")


@route("POST", "/portfolios", A)
async def portfolio_create(request: Request) -> Response:
    body = parse(PortfolioBody, await read_body(request))
    number = await run(sv(request).portfolios.create, actor_of(request), body.portfolio())
    return ok(id=number)


@route("POST", "/portfolios/from-account", A)
async def portfolio_from_account(request: Request) -> Response:
    body = parse(FromAccountBody, await read_body(request))
    number = await run(
        sv(request).portfolios.create_from_account,
        actor_of(request),
        body.account_id,
        body.name,
    )
    return ok(id=number)


@route("POST", "/portfolios/{id:int}", A)
async def portfolio_update(request: Request) -> Response:
    body = parse(PortfolioBody, await read_body(request))
    await run(sv(request).portfolios.update, actor_of(request), path_id(request), body.portfolio())
    return ok()


@route("POST", "/portfolios/{id:int}/archive", A)
async def portfolio_archive(request: Request) -> Response:
    body = parse(ArchiveBody, await read_body(request))
    await run(sv(request).portfolios.archive, actor_of(request), path_id(request), body.archived)
    return ok()


@route("POST", "/portfolios/{id:int}/delete", A)
async def portfolio_delete(request: Request) -> Response:
    parse(EmptyBody, await read_body(request))
    await run(sv(request).portfolios.delete, actor_of(request), path_id(request))
    return ok()


@route("POST", "/portfolios/{id:int}/positions", A)
async def portfolio_positions(request: Request) -> Response:
    body = parse(PositionsBody, await read_body(request))
    await run(
        sv(request).portfolios.set_positions, actor_of(request), path_id(request), body.pairs()
    )
    return ok()


@route("POST", "/portfolios/{id:int}/targets", A)
async def portfolio_targets(request: Request) -> Response:
    body = parse(TargetsBody, await read_body(request))
    await run(
        sv(request).portfolios.set_targets, actor_of(request), path_id(request), body.inputs()
    )
    return ok()


@route("POST", "/portfolios/references", A)
async def reference_create(request: Request) -> Response:
    body = parse(ReferenceBody, await read_body(request))
    number = await run(sv(request).portfolios.save_reference, actor_of(request), body.reference())
    return ok(id=number)


@route("POST", "/portfolios/references/{id:int}", A)
async def reference_update(request: Request) -> Response:
    body = parse(ReferenceBody, await read_body(request))
    await run(
        sv(request).portfolios.save_reference,
        actor_of(request),
        body.reference(),
        path_id(request),
    )
    return ok()


@route("POST", "/portfolios/references/{id:int}/delete", A)
async def reference_delete(request: Request) -> Response:
    parse(EmptyBody, await read_body(request))
    await run(sv(request).portfolios.delete_reference, actor_of(request), path_id(request))
    return ok()


# --------------------------------------------------------------------------- reports


def _range(request: Request, query: ReportQuery) -> tuple[date, date]:
    services = sv(request)
    today = services.today()
    if query.period == "custom":
        if query.from_ is None or query.to is None or query.from_ > query.to:
            raise ApiError(400, "E_VALIDATION", extra={"fields": ["from", "to"]})
        return query.from_, query.to
    first = None
    if query.period == "all":
        with services.factory() as session:
            first = session.scalar(
                select(func.min(m.Movement.trade_date)).where(m.Movement.instrument_id.is_not(None))
            )
    return period_start(query.period, today, first_activity=first), today


def _result_data(request: Request, query: ReportQuery) -> dict[str, Any]:
    start, end = _range(request, query)
    analysis, actor, scope = sv(request).analysis, actor_of(request), _scope(query.scope)
    result = analysis.result(actor, scope, start, end)
    estimated = analysis.estimated_positions(actor, scope)
    gains = [line.gain for line in result.lines]
    return {
        "result": result,
        "bars": _bars(gains),
        # line by line: whether part of its cost was estimated, and whether a price is old
        "estimated": [(x.account_id, x.instrument_id) in estimated for x in result.lines],
        "stale": [bool(x.flags & Flag.STALE_PRICE) for x in result.lines],
        # the line that weighs most in the result, whatever its sign
        "top": main_line(result.lines),
        "fees_only": not result.lines and result.total != 0,
    }


def _reference_of(request: Request, query: ReportQuery) -> int | None:
    """The one asked for; else the one of the portfolio of the scope."""
    scope = _scope(query.scope)
    if query.reference_id is not None:
        return query.reference_id
    if scope.kind != "portfolio" or scope.id is None:
        return None
    settings, _targets = sv(request).portfolios.plan_inputs(actor_of(request), scope.id)
    return settings.reference_id


def _comparison_data(request: Request, query: ReportQuery) -> dict[str, Any]:
    services, actor = sv(request), actor_of(request)
    start, end = _range(request, query)
    reference_id = _reference_of(request, query)
    comparison = None
    if reference_id is not None:
        comparison = services.analysis.comparison(
            actor, _scope(query.scope), reference_id, start, end
        )
    more = None  # how much more the reference would be worth today
    if comparison is not None and None not in (comparison.value_end, comparison.reference_end):
        more = comparison.reference_end - comparison.value_end  # type: ignore[operator]
    return {
        "comparison": comparison,
        "distributing": []
        if reference_id is None
        else services.analysis.distributing(actor, reference_id),
        "difference": more,
        "reference_id": reference_id,
        "references": services.portfolios.references(actor),
    }


def _allocation_data(request: Request, query: ReportQuery) -> dict[str, Any]:
    scope = _scope(query.scope)
    if scope.kind != "portfolio" or scope.id is None:
        return {"portfolio_id": None, "rebalance": None}
    report = sv(request).planning.rebalance(
        actor_of(request), scope.id, with_sales=query.sales == "1"
    )
    return {
        "portfolio_id": scope.id,
        "rebalance": report,
        "far": report.plan is not None
        and _too_far(
            report.plan.contribution, sum((d.value for d in report.plan.deviations), Decimal(0))
        ),
    }


def _too_far(contribution: Decimal | None, value: Decimal) -> bool:
    """A contribution over what the portfolio is worth is not a figure to give."""
    return contribution is not None and contribution > value


def _costs_data(request: Request, query: ReportQuery) -> dict[str, Any]:
    costs = sv(request).analysis.costs(actor_of(request), _scope(query.scope), query.return_pct)
    totals = [None if x.annual_cost is None else x.annual_cost + x.fees for x in costs.lines]
    projection = costs.projection
    return {
        "costs": costs,
        "yearly": costs.products + costs.fees,
        "bars": _bars([Decimal(0) if x is None else x for x in totals]),
        "line_totals": totals,
        "less": None if projection is None else projection.without_costs - projection.with_costs,
    }


def _falls_data(request: Request, query: ReportQuery) -> dict[str, Any]:
    start, end = _range(request, query)
    falls = sv(request).analysis.falls(
        actor_of(request), _scope(query.scope), start, end, query.equity_drop_pct
    )
    return {
        "falls": falls,
        "chart": {"points": [{"on": p.on, "fall": p.fall} for p in falls.points]},
        # with anything but the lack of history not known, there is no figure at all
        "blocked": any(x.code != "history" for x in falls.missing),
    }


def _concentration_data(request: Request, query: ReportQuery) -> dict[str, Any]:
    scope = _scope(query.scope)
    return {"concentration": sv(request).analysis.concentration(actor_of(request), scope)}


def _review_data(request: Request, query: ReportQuery) -> dict[str, Any]:
    services, actor, scope = sv(request), actor_of(request), _scope(query.scope)
    lines: Sequence[ReviewLine] = services.analysis.review(actor, scope)
    if scope.kind == "portfolio":
        value = next((r.value for r in services.portfolios.rows(actor) if r.id == scope.id), None)
        lines = [_without_far_contribution(x, value) for x in lines]
    return {
        "lines": lines,
        "on": services.today(),
        "sale_amount": REVIEW_SALE,
        "drop_pct": REVIEW_DROP,
    }


def _without_far_contribution(line: ReviewLine, value: Decimal | None) -> ReviewLine:
    contribution = line.values.get("contribution")
    if not isinstance(contribution, Decimal) or value is None:
        return line
    if not _too_far(contribution, value):
        return line
    return replace(line, values={**line.values, "contribution": None})


_PAGES = {
    "result": _result_data,
    "comparison": _comparison_data,
    "allocation": _allocation_data,
    "costs": _costs_data,
    "falls": _falls_data,
    "concentration": _concentration_data,
    REVIEW: _review_data,
}


def _report_query(request: Request, report: str, model: type[ReportQuery]) -> Any:
    query = parse_query(model, request)
    if report == "falls" and "period" not in request.query_params:
        return query.model_copy(update={"period": "all"})  # the worst fall of all there is
    return query


@route("GET", "/portfolios/reports", V)
async def reports_page(request: Request) -> Response:
    def load() -> dict[str, Any]:
        require_viewer(actor_of(request))
        return _context(request, {"reports": list(REPORTS)})

    return respond(request, await run(load), page="portfolios/reports.html")


@route("GET", "/portfolios/reports/{report}", V)
async def report_page(request: Request) -> Response:
    report = request.path_params["report"]
    if report not in (*REPORTS, REVIEW):
        raise ApiError(404, "E_NOT_FOUND")
    query = _report_query(request, report, ReportQuery)

    def load() -> dict[str, Any]:
        require_viewer(actor_of(request))
        data: dict[str, Any] = {"report": report, "query": query.model_dump(mode="json")}
        if report in _PAGES:  # a sale starts with its form, empty
            data.update(_PAGES[report](request, query))
        return _context(request, data)

    return respond(request, await run(load), page=f"portfolios/{report}.html")


@route("POST", "/portfolios/{id:int}/buy", V, writes=False)
async def buy_simulation(request: Request) -> Response:
    body = parse(AmountBody, await read_body(request))
    number = path_id(request)

    def load() -> dict[str, Any]:
        report = sv(request).planning.buy(actor_of(request), number, body.amount)
        data: dict[str, Any] = {"buy": report, "portfolio_id": number}
        data["report"] = "allocation"
        data["query"] = {"scope": f"portfolio:{number}"}
        return _context(request, data)

    return respond(
        request, await run(load), page="portfolios/buy.html", fragment="portfolios/_buy.html"
    )


@route("POST", "/portfolios/reports/sale", V, writes=False)
async def sale_simulation(request: Request) -> Response:
    body = parse(SaleBody, await read_body(request))

    def load() -> dict[str, Any]:
        report = sv(request).planning.sale(actor_of(request), _scope(body.scope), body.amount)
        gains = [Decimal(0) if line.outcome is None else line.outcome.gain for line in report.lines]
        after = [line.year_after for line in report.lines]
        data: dict[str, Any] = {
            "sale": report,
            "bars": _bars(gains),
            "year_net": report.year.gains - report.year.losses,
            "year_after": [None if y is None else y.gains - y.losses for y in after],
            # the losses of earlier years that are used, or left, by each line with a loss
            "prior_used": [
                f"{account}|{instrument}"
                for (account, instrument), use in report.loss_use.items()
                if use.prior_against_gains or use.prior_against_income or use.prior_left
            ],
            "report": "sale",
            "query": {"scope": body.scope},
        }
        return _context(request, data)

    return respond(
        request,
        await run(load),
        page="portfolios/sale_result.html",
        fragment="portfolios/_sale.html",
    )


# --------------------------------------------------------------------------- exports


async def _download(
    request: Request, name: str, fmt: Literal["csv", "xlsx", "ods"], build: Any
) -> Response:
    actor, services, locale = actor_of(request), sv(request), me(request).locale

    def work() -> tuple[bytes, str]:
        require_viewer(actor)
        _ = translations(locale).gettext
        table: ReportTable = build(_)
        content, media = export_table("portfolio", table, fmt, locale=locale)
        with services.factory.begin() as session:
            write_audit(
                session.connection(),
                AuditAction.LIST_EXPORT,
                object_type="portfolio",
                detail={"format": fmt, "rows": len(table.rows)},
                actor=actor,
            )
        return content, media

    content, media = await run_export(actor, work)
    return Response(
        content,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="caudal-{name}.{fmt}"'},
    )


def _names(request: Request) -> tuple[dict[int, str], dict[int, str]]:
    lookups = reference_names(sv(request), actor_of(request), me(request).locale)
    return (
        {a["id"]: a["name"] for a in lookups["accounts"]},
        {i["id"]: i["name"] for i in lookups["instruments"]},
    )


@route("GET", "/portfolios/export", V)
async def portfolios_export(request: Request) -> Response:
    query = parse_query(ExportQuery, request)

    def build(_: Any) -> ReportTable:
        rows = [
            [r.name, Decimal(r.positions), calc_cell(r.cost), calc_cell(r.value),
             calc_cell(r.value - r.cost)]
            for r in sv(request).portfolios.rows(actor_of(request))
        ]  # fmt: skip
        header = [_("Name"), _("Positions"), _("Invested"), _("Value"), _("Unrealised gain")]
        return ReportTable(header, rows)

    return await _download(request, "portfolios", query.format, build)


@route("GET", "/portfolios/{id:int}/export", V)
async def portfolio_export_one(request: Request) -> Response:
    query = parse_query(ExportQuery, request)
    number = path_id(request)

    def build(_: Any) -> ReportTable:
        detail = sv(request).portfolios.detail(actor_of(request), number)
        accounts, instruments = _names(request)
        groups = {"funds": _("Funds"), "listed": _("Shares and ETF"), "other": _("Other")}
        rows: list[list[str | Decimal | date | None]] = [
            [
                groups[r["group"]],
                instruments.get(r["instrument_id"]),
                ", ".join(accounts.get(a, "") for a in r["account_ids"]),
                r["units"],
                calc_cell(r["value"]),
                calc_cell(r["cost"]),
                calc_cell(r["gain"]),
                calc_cell(r["pct"]),
                r["target_pct"],
                r["price_on"],
            ]
            for r in _instrument_rows(detail)
        ]
        header = [
            _("Group"), _("Name"), _("Account"), _("Units"), _("Value"), _("Invested"),
            _("Unrealised gain"), _("Weight (%)"), _("Target (%)"), _("Price date"),
        ]  # fmt: skip
        return ReportTable(header, rows)

    return await _download(request, "portfolio", query.format, build)


def _result_table(request: Request, query: ReportQuery, _: Any) -> ReportTable:
    result = _result_data(request, query)["result"]
    accounts, instruments = _names(request)
    rows: list[list[str | Decimal | date | None]] = [
        [
            accounts.get(line.account_id),
            instruments.get(line.instrument_id),
            calc_cell(line.value_start),
            calc_cell(line.value_end),
            calc_cell(line.inflow),
            calc_cell(line.outflow),
            calc_cell(line.income),
            calc_cell(line.gain),
            calc_cell(line.gain_currency),
            calc_cell(line.gain_instrument),
            None if line.twr is None else (line.twr * 100).quantize(CENT),
            None if line.xirr is None else (line.xirr * 100).quantize(CENT),
        ]
        for line in result.lines
    ]
    empty: list[None] = [None] * 4
    rows.append([_("Fees without an instrument"), None, None, None, None, None, None,
                 calc_cell(-result.unassigned_fees), *empty])  # fmt: skip
    if result.missing:
        rows.append([_("Total: not known, some data are missing"), *[None] * 11])
    else:
        rows.append([_("Total"), None, None, None, None, None, None, calc_cell(result.total),
                     *empty])  # fmt: skip
    header = [
        _("Account"), _("Name"), _("Value at start"), _("Value at end"), _("Money in"),
        _("Money out"), _("Income"), _("Gain or loss"), _("Currency effect"),
        _("Instrument effect"), _("TWR (%)"), _("XIRR (%)"),
    ]  # fmt: skip
    return ReportTable(header, rows)


def _comparison_table(request: Request, query: ReportQuery, _: Any) -> ReportTable:
    comparison = _comparison_data(request, query)["comparison"]
    points = [] if comparison is None else comparison.points  # no reference: only the header
    rows = [[p.on, calc_cell(p.value), calc_cell(p.reference)] for p in points]
    return ReportTable([_("Date"), _("Portfolio"), _("Reference")], rows)


# One route each, so that every export there is can be listed and audited.
@route("GET", "/portfolios/reports/result/export", V)
async def result_export(request: Request) -> Response:
    query = parse_query(ExportQuery, request)
    return await _download(
        request, "result", query.format, lambda _: _result_table(request, query, _)
    )


@route("GET", "/portfolios/reports/comparison/export", V)
async def comparison_export(request: Request) -> Response:
    query = parse_query(ExportQuery, request)
    return await _download(
        request, "comparison", query.format, lambda _: _comparison_table(request, query, _)
    )


def _costs_table(request: Request, query: ReportQuery, _: Any) -> ReportTable:
    costs = _costs_data(request, query)["costs"]
    accounts, instruments = _names(request)
    rows: list[list[str | Decimal | date | None]] = [
        [
            accounts.get(x.account_id),
            instruments.get(x.instrument_id),
            calc_cell(x.value),
            x.annual_cost_pct,
            None if x.annual_cost is None else calc_cell(x.annual_cost),
            calc_cell(x.fees),
        ]
        for x in costs.lines
    ]
    rows.append([_("Fees without an instrument"), None, None, None, None,
                 calc_cell(costs.unassigned_fees)])  # fmt: skip
    header = [
        _("Account"), _("Name"), _("Value"), _("Yearly cost (%)"), _("Cost per year"),
        _("Fees, 12 months"),
    ]  # fmt: skip
    return ReportTable(header, rows)


def _falls_table(request: Request, query: ReportQuery, _: Any) -> ReportTable:
    falls = _falls_data(request, query)["falls"]
    rows: list[list[str | Decimal | date | None]] = [
        [p.on, p.index.quantize(Decimal("0.000001")), p.fall.quantize(CENT)] for p in falls.points
    ]
    return ReportTable([_("Date"), _("Index"), _("Fall (%)")], rows)


def _concentration_table(request: Request, query: ReportQuery, _: Any) -> ReportTable:
    report = _concentration_data(request, query)["concentration"]
    lookups = reference_names(sv(request), actor_of(request), me(request).locale)
    instruments = {str(i["id"]): i["name"] for i in lookups["instruments"]}
    institutions = {str(i["id"]): i["name"] for i in lookups["institutions"]}
    groups = [
        (_("Instrument"), report.by_instrument, instruments),
        (_("Institution"), report.by_institution, institutions),
        (_("Asset class"), report.by_class, {}),
        (_("Currency"), report.by_currency, {}),
    ]
    rows: list[list[str | Decimal | date | None]] = [
        [
            group,
            names.get(x.key, x.key),
            calc_cell(x.value),
            x.pct.quantize(CENT),
            _("yes") if x.over else _("no"),
        ]
        for group, lines, names in groups
        for x in ([] if report.missing else lines)
    ]
    header = [_("Group"), _("Name"), _("Value"), _("Weight (%)"), _("Above the limit")]
    return ReportTable(header, rows)


@route("GET", "/portfolios/reports/costs/export", V)
async def costs_export(request: Request) -> Response:
    query = parse_query(ExportQuery, request)
    return await _download(
        request, "costs", query.format, lambda _: _costs_table(request, query, _)
    )


@route("GET", "/portfolios/reports/falls/export", V)
async def falls_export(request: Request) -> Response:
    query = _report_query(request, "falls", ExportQuery)
    return await _download(
        request, "falls", query.format, lambda _: _falls_table(request, query, _)
    )


@route("GET", "/portfolios/reports/concentration/export", V)
async def concentration_export(request: Request) -> Response:
    query = parse_query(ExportQuery, request)
    return await _download(
        request, "concentration", query.format, lambda _: _concentration_table(request, query, _)
    )
