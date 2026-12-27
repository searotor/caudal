"""Term deposits and the interest screen (0.1.0.dev13)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import Field, model_validator
from starlette.requests import Request
from starlette.responses import Response

from app.api.access import A, V
from app.api.body import Model, parse, parse_query, read_body
from app.api.render import is_htmx, respond, wants_json
from app.api.routes.common import actor_of, created, me, ok, path_id, run, run_export, sv
from app.api.routes.lookups import reference_names
from app.api.routing import route
from app.db.audit import AuditAction, write_audit
from app.db.types import DOMAIN_LIMIT
from app.i18n import translations
from app.reports.export import ReportTable, export_table
from app.wealth.deposits import BULK_MAX, DepositInput, DepositPatch
from app.wealth.withholding import BRACKETS_MAX, RuleInput, WithholdingService

_Id = Field(ge=1, le=2**62)
_Rate = Field(default=None, ge=0, le=100, max_digits=9, decimal_places=4)
# The range of a MONEY column (app/db/types.py): 19 digits with 2 decimals would exceed it.
_Money = Field(default=None, ge=0, lt=DOMAIN_LIMIT, max_digits=19, decimal_places=2)
_Months = Field(default=None, ge=1, le=120)
_Pct = Field(default=None, ge=0, le=100, max_digits=7, decimal_places=4)


def _lookups(request: Request) -> dict[str, Any]:
    return reference_names(sv(request), actor_of(request), me(request).locale)


class _Term(Model):
    matures_on: date | None = None
    term_months: int | None = _Months

    @model_validator(mode="after")
    def _one_term(self) -> _Term:
        if (self.matures_on is None) == (self.term_months is None):
            raise ValueError("term")
        return self


class DepositBody(_Term):
    movement_id: int = _Id
    rate_pct: Decimal | None = _Rate
    gross_interest: Decimal | None = _Money
    renewed_from_id: int | None = Field(default=None, ge=1, le=2**62)
    withholding_pct: Decimal | None = _Pct


class BulkBody(_Term):
    movement_ids: list[int] = Field(min_length=1, max_length=BULK_MAX)
    rate_pct: Decimal | None = _Rate
    withholding_pct: Decimal | None = _Pct

    @model_validator(mode="after")
    def _ids(self) -> BulkBody:
        if any(not 1 <= x <= 2**62 for x in self.movement_ids):
            raise ValueError("movement_ids")
        return self


class EditBody(Model):
    """The whole card: a blank optional field clears it."""

    matures_on: date
    rate_pct: Decimal | None = _Rate
    gross_interest: Decimal | None = _Money
    renewed_from_id: int | None = Field(default=None, ge=1, le=2**62)
    withholding_pct: Decimal | None = _Pct


class CloseBody(Model):
    movement_id: int | None = Field(default=None, ge=1, le=2**62)  # None reopens it


class EmptyBody(Model):
    pass


class CandidatesQuery(Model):
    q: str | None = Field(default=None, max_length=100)
    account: int | None = Field(default=None, ge=1, le=2**62)
    from_: date | None = Field(default=None, alias="from")
    to: date | None = None


class InterestQuery(Model):
    year: int | None = Field(default=None, ge=1900, le=2200)


class InterestExportQuery(InterestQuery):
    format: Literal["csv", "xlsx", "ods"] = "csv"


@route("GET", "/deposits", V)
async def deposits_page(request: Request) -> Response:
    services, actor = sv(request), actor_of(request)

    def load() -> dict[str, Any]:
        return {**services.deposits.page(actor), "lookups": _lookups(request)}

    return respond(request, await run(load), page="deposits/index.html")


@route("GET", "/deposits/candidates", V)
async def deposit_candidates(request: Request) -> Response:
    query = parse_query(CandidatesQuery, request)
    services, actor = sv(request), actor_of(request)

    def load() -> dict[str, Any]:
        data = services.deposits.candidates(
            actor, search=query.q, account_id=query.account, start=query.from_, end=query.to
        )
        return {
            **data,
            "lookups": _lookups(request),
            "q": query.q or "",
            "account": query.account,
            "from": query.from_,
            "to": query.to,
        }

    data = await run(load)
    if is_htmx(request) and not wants_json(request):
        return respond(request, data, page="deposits/_candidates.html")
    return respond(request, data, page="deposits/candidates.html")


@route("POST", "/deposits", A)
async def deposit_create(request: Request) -> Response:
    body = parse(DepositBody, await read_body(request))
    item = DepositInput(
        body.movement_id,
        body.matures_on,
        body.term_months,
        body.rate_pct,
        body.gross_interest,
        body.renewed_from_id,
        body.withholding_pct,
    )
    return created(id=await run(sv(request).deposits.create, actor_of(request), item))


@route("POST", "/deposits/bulk", A)
async def deposit_bulk(request: Request) -> Response:
    body = parse(BulkBody, await read_body(request))
    items = [
        DepositInput(
            x,
            body.matures_on,
            body.term_months,
            body.rate_pct,
            withholding_pct=body.withholding_pct,
        )
        for x in body.movement_ids
    ]
    count = await run(sv(request).deposits.create_many, actor_of(request), items)
    return ok(created=count)


@route("POST", "/deposits/{id:int}", A)
async def deposit_update(request: Request) -> Response:
    body = parse(EditBody, await read_body(request))
    patch = DepositPatch(
        frozenset(
            {"matures_on", "rate_pct", "gross_interest", "renewed_from_id", "withholding_pct"}
        ),
        matures_on=body.matures_on,
        rate_pct=body.rate_pct,
        gross_interest=body.gross_interest,
        renewed_from_id=body.renewed_from_id,
        withholding_pct=body.withholding_pct,
    )
    await run(sv(request).deposits.update, actor_of(request), path_id(request), patch)
    return ok()


@route("POST", "/deposits/{id:int}/close", A)
async def deposit_close(request: Request) -> Response:
    body = parse(CloseBody, await read_body(request))
    patch = DepositPatch(frozenset({"close_movement_id"}), close_movement_id=body.movement_id)
    await run(sv(request).deposits.update, actor_of(request), path_id(request), patch)
    return ok()


@route("POST", "/deposits/{id:int}/delete", A)
async def deposit_delete(request: Request) -> Response:
    parse(EmptyBody, await read_body(request))
    await run(sv(request).deposits.delete, actor_of(request), path_id(request))
    return ok()


@route("GET", "/interest", V)
async def interest_page(request: Request) -> Response:
    query = parse_query(InterestQuery, request)
    services, actor = sv(request), actor_of(request)
    year = query.year or services.today().year

    def load() -> dict[str, Any]:
        data = services.deposits.interest(actor, year)
        gaps = services.deposits.interest_checks(actor, year).gaps
        return {**data, "gaps": gaps, "lookups": _lookups(request)}

    return respond(request, await run(load), page="interest/index.html")


@route("GET", "/interest/export", V)
async def interest_export(request: Request) -> Response:
    query = parse_query(InterestExportQuery, request)
    services, actor = sv(request), actor_of(request)
    year = query.year or services.today().year
    locale = me(request).locale

    def work() -> tuple[bytes, str]:
        lookups = _lookups(request)
        names = {a["id"]: a["name"] for a in lookups.get("accounts", [])}
        return services.deposits.export_interest(
            actor, year, query.format, locale=locale, account_names=names
        )

    content, media = await run_export(actor, work)
    name = f"caudal-intereses-{year}.{query.format}"
    return Response(
        content,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


class DepositsExportQuery(Model):
    format: Literal["csv", "xlsx", "ods"] = "csv"


@route("GET", "/deposits/export", V)
async def deposits_export(request: Request) -> Response:
    """Every deposit of the Deposits page (0.1.0.dev15)."""
    query = parse_query(DepositsExportQuery, request)
    services, actor = sv(request), actor_of(request)
    locale = me(request).locale

    def work() -> tuple[bytes, str]:
        _ = translations(locale).gettext
        data = services.deposits.page(actor)
        names = {a["id"]: a["name"] for a in _lookups(request).get("accounts", [])}
        states = {
            "open": _("Running"),
            "matured": _("Maturity entry missing"),
            "closed": _("Matured"),
        }
        header = [
            _("Account"), _("Opened"), _("Maturity"), _("Principal"), _("Currency"),
            _("Contracted rate (gross) %"), _("State"), _("Net interest"), _("Withholding"),
            _("Gross"), _("Days"), _("Net yearly return %"),
        ]  # fmt: skip
        rows: list[list[str | Decimal | date | None]] = []
        for d in data["deposits"]:
            f = d["figures"] or {}
            rows.append([
                names.get(d["account_id"], str(d["account_id"])), d["opened_on"], d["matures_on"],
                _dec(d["principal"]), d["currency"], _dec(d["rate_pct"]),
                states.get(d["status"], d["status"]), _dec(f.get("net")),
                _dec(f.get("withholding")), _dec(f.get("gross")),
                None if f.get("days") is None else Decimal(f["days"]), _dec(f.get("annual_pct")),
            ])  # fmt: skip
        content, media = export_table("deposits", ReportTable(header, rows), query.format,
                                      locale=locale)  # fmt: skip
        with services.factory.begin() as session:
            write_audit(
                session.connection(),
                AuditAction.LIST_EXPORT,
                object_type="deposits",
                detail={"format": query.format, "rows": len(rows)},
                actor=actor,
            )
        return content, media

    content, media = await run_export(actor, work)
    name = f"caudal-{'depositos' if locale == 'es' else 'deposits'}.{query.format}"
    return Response(
        content,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


def _dec(value: Any) -> Decimal | None:
    return None if value is None or value == "" else Decimal(str(value))


# --------------------------------------------------------------- each interest and its charge


class ChargeBody(Model):
    charge_id: int | None = Field(default=None, ge=1, le=2**62)  # None: it has no charge


@route("GET", "/interest/list", V)
async def interest_list(request: Request) -> Response:
    query = parse_query(InterestQuery, request)
    services, actor = sv(request), actor_of(request)
    year = query.year or services.today().year

    def load() -> dict[str, Any]:
        data = services.deposits.interest_entries(actor, year)
        names = reference_names(services, actor, me(request).locale, with_categories=True)
        return {
            **data,
            # what the selector comes with; `taxes_category_id` is «Taxes» itself
            "taxes_default_id": services.deposits.withholding_category(actor),
            "lookups": names,
        }

    return respond(request, await run(load), page="interest/list.html")


@route("POST", "/interest/links/{id:int}", A)
async def interest_charge_set(request: Request) -> Response:
    body = parse(ChargeBody, await read_body(request))
    await run(sv(request).deposits.set_charge, actor_of(request), path_id(request), body.charge_id)
    return ok()


@route("POST", "/interest/links/{id:int}/reset", A)
async def interest_charge_reset(request: Request) -> Response:
    parse(EmptyBody, await read_body(request))
    await run(sv(request).deposits.reset_charge, actor_of(request), path_id(request))
    return ok()


# ----------------------------------------------------------------------- withholding rules


class BracketBody(Model):
    from_amount: Decimal = Field(ge=0, lt=DOMAIN_LIMIT, max_digits=19, decimal_places=2)
    rate_pct: Decimal = Field(ge=0, le=100, max_digits=7, decimal_places=4)


class RuleBody(Model):
    kind: Literal["interest", "dividend", "fund", "government_debt"]
    account_id: int | None = Field(default=None, ge=1, le=2**62)  # None: the country
    effective_from: date = Field(ge=date(1900, 1, 1), le=date(2200, 12, 31))
    basis: Literal["payment", "year"] = "payment"
    withholds: bool = True
    brackets: list[BracketBody] = Field(min_length=1, max_length=BRACKETS_MAX)


class RuleKeyBody(Model):
    kind: Literal["interest", "dividend", "fund", "government_debt"]
    country: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")
    account_id: int | None = Field(default=None, ge=1, le=2**62)
    effective_from: date


@route("POST", "/settings/taxes", A)
async def tax_rule_save(request: Request) -> Response:
    body = parse(RuleBody, await read_body(request))
    item = RuleInput(
        body.kind,
        body.effective_from,
        tuple((b.from_amount, b.rate_pct) for b in body.brackets),
        body.account_id,
        body.basis,
        body.withholds,
    )
    await run(WithholdingService(sv(request).factory).save, actor_of(request), item)
    return ok()


@route("POST", "/settings/taxes/delete", A)
async def tax_rule_delete(request: Request) -> Response:
    body = parse(RuleKeyBody, await read_body(request))
    services, actor = sv(request), actor_of(request)

    def work() -> None:
        WithholdingService(services.factory).delete(
            actor,
            country=body.country,
            account_id=body.account_id,
            kind=body.kind,
            on=body.effective_from,
        )

    await run(work)
    return ok()
