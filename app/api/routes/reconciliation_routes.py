"""Reconciliation: state per account, detail and the three resolutions (SPEC 9, 5.7, 6.3)."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Any

from pydantic import Field
from sqlalchemy import select
from starlette.requests import Request
from starlette.responses import Response

from app.api.access import A, V
from app.api.body import Model, parse, read_body
from app.api.errors import ApiError
from app.api.render import json_response, respond
from app.api.routes.common import actor_of, path_id, run, sv
from app.api.routes.masters import account_is_securities
from app.api.routing import route
from app.core.roles import require_viewer
from app.db import models as m
from app.wealth.bank_check import BankCheck


@route("GET", "/reconciliation", V)
async def reconciliation_overview(request: Request) -> Response:
    actor = actor_of(request)
    reconciler = sv(request).reconciler

    def load() -> object:
        require_viewer(actor)
        return {"accounts": reconciler.overview()}

    return respond(request, await run(load), page="reconciliation/index.html")


@route("GET", "/reconciliation/{snapshot_id:int}", V)
async def reconciliation_detail(request: Request) -> Response:
    actor = actor_of(request)
    reconciler, checker = sv(request).reconciler, _checker(request)
    snapshot_id = path_id(request, "snapshot_id")

    def load() -> object:
        require_viewer(actor)
        report = reconciler.report(snapshot_id)
        bulk = checker.accepted_instruments(snapshot_id, actor)
        # typed by hand next to accepted ones, and not what Caudal computes
        typed_off = sum(
            1
            for x in report.lines
            if x.instrument_id is not None
            and x.instrument_id not in bulk
            and x.declared_units is not None
            and x.declared_units != x.computed_units
        )
        return {
            "report": report,
            "bulk": sorted(bulk),
            "typed_off": typed_off,
            "manual": checker.is_manual(snapshot_id, actor),
        }

    return respond(request, await run(load), page="reconciliation/detail.html")


@route("POST", "/reconciliation/{snapshot_id:int}/adjust", A)
async def reconciliation_adjust(request: Request) -> Response:
    await read_body(request)
    result = await run(
        sv(request).reconciler.adjust, path_id(request, "snapshot_id"), actor_of(request)
    )
    return json_response({"ok": True, "result": result})


@route("POST", "/reconciliation/{snapshot_id:int}/review", A)
async def reconciliation_review(request: Request) -> Response:
    await read_body(request)
    await run(sv(request).reconciler.review, path_id(request, "snapshot_id"), actor_of(request))
    return json_response({"ok": True})


@route("POST", "/reconciliation/{snapshot_id:int}/opening", A)
async def reconciliation_opening(request: Request) -> Response:
    await read_body(request)
    result = await run(
        sv(request).reconciler.use_as_opening, path_id(request, "snapshot_id"), actor_of(request)
    )
    return json_response({"ok": True, "result": result})


# --------------------------------------------------------------------------- check an account

# ASCII digits only: `\d`, `isdigit()`, `int()` and `Decimal` disagree on the other ones
_UNITS = re.compile(r"[0-9]{1,15}(\.[0-9]{1,8})?")
_UNIT_KEY = re.compile(r"i[0-9]{1,18}")


class CheckBody(Model):
    """The figures read on the bank's screen; a field left empty is not sent."""

    as_of: date
    cash: str | None = Field(default=None, pattern=r"^-?[0-9]{1,15}(\.[0-9]{1,2})?$")
    # keys ``i<instrument id>`` (a plain number would be read as a list position by the form)
    units: dict[str, str] = Field(default_factory=dict, max_length=500)


class AcceptBody(CheckBody):
    """The same fields (typed ones stay) and the units that were on screen."""

    shown: dict[str, str] = Field(max_length=500)


def _units(values: dict[str, str], field: str) -> dict[int, Decimal]:
    out: dict[int, Decimal] = {}
    for key, value in values.items():
        named = _UNIT_KEY.fullmatch(key)  # only a well formed key is sent back
        if not (named and _UNITS.fullmatch(value)):
            name = f"{field}.{key}" if named else field  # the page highlights that input
            raise ApiError(400, "E_VALIDATION", extra={"fields": [name]})
        out[int(key[1:])] = Decimal(value)
    return out


def _checker(request: Request) -> BankCheck:
    services = sv(request)
    return BankCheck(services.factory, services.reconciler, services.matches, today=services.today)


@route("GET", "/accounts/{id:int}/check", V)
async def account_check_page(request: Request) -> Response:
    actor, account_id = actor_of(request), path_id(request)
    services, checker = sv(request), _checker(request)

    def load() -> dict[str, Any]:
        require_viewer(actor)
        with services.factory() as session:
            account = session.get(m.Account, account_id)
            if account is None:
                raise ApiError(404, "E_NOT_FOUND")
            name, currency = account.name, account.currency
            securities = account_is_securities(account.type)
            names = {i: n for i, n in session.execute(select(m.Instrument.id, m.Instrument.name))}
        findings = checker.review(account_id, actor)
        figures: dict[str, Any] | None = None
        if findings is not None and not any(
            f.code == "negative_units" and f.count for f in findings
        ):
            figures = checker.form(account_id, actor)
            for position in figures["positions"]:
                position["name"] = names.get(position["instrument_id"], "")
                position["shown"] = format(position["units"], "f")
        return {
            "id": account_id,
            "name": name,
            "currency": currency,
            "securities": securities,
            "findings": findings,
            "figures": figures,
            "last": checker.last(account_id, actor),
        }

    return respond(request, await run(load), page="accounts/check.html")


@route("POST", "/accounts/{id:int}/check", A)
async def account_check_record(request: Request) -> Response:
    body = parse(CheckBody, await read_body(request))
    units = _units(body.units, "units")
    snapshot_id = await run(
        _checker(request).record,
        path_id(request),
        body.as_of,
        actor_of(request),
        cash=None if body.cash is None else Decimal(body.cash),
        units=units,
    )
    return json_response({"ok": True, "id": snapshot_id})


@route("POST", "/accounts/{id:int}/check/accept", A)
async def account_check_accept(request: Request) -> Response:
    body = parse(AcceptBody, await read_body(request))
    done = await run(
        _checker(request).accept,
        path_id(request),
        body.as_of,
        actor_of(request),
        shown=_units(body.shown, "shown"),
        units=_units(body.units, "units"),
        cash=None if body.cash is None else Decimal(body.cash),
    )
    return json_response(
        {"ok": True, "id": done.snapshot_id, "accepted": done.accepted, "kept": done.kept}
    )
