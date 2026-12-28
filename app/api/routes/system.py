"""Health, home, first steps, audit and exports (SPEC 9)."""

from __future__ import annotations

import csv
import io
import json
import threading
import time
import zipfile
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Final

from pydantic import Field
from sqlalchemy import inspect, select
from starlette.requests import Request
from starlette.responses import FileResponse, PlainTextResponse, Response

from app.api.access import AR, A, G, P
from app.api.body import Model, parse, parse_query, read_body
from app.api.errors import ApiError
from app.api.guest import guest_home_context
from app.api.render import json_response, render, respond, wants_json
from app.api.routes.common import actor_of, me, path_id, run, sv
from app.api.routing import route
from app.api.serialize import to_jsonable
from app.api.services import first_steps_status, is_empty_install
from app.cashflow.errors import CashflowDomainError
from app.core.roles import require_admin
from app.core.types import Role
from app.db import models as m
from app.db.audit import AuditAction, acting_as, write_audit
from app.db.engine import is_bookkeeping_setting
from app.imports.catalog import ExportNeedsConfirmation, export_profile
from app.imports.profile import ImportProfile
from app.reports.export import protect
from app.wealth.errors import WealthError

EXPORT_MIN_INTERVAL = 60.0
_export_lock = threading.Lock()
_last_export = [0.0]


@route("GET", "/healthz", P)
async def healthz(request: Request) -> Response:
    return PlainTextResponse("ok")


STATIC_ROOT: Final = Path(__file__).resolve().parents[2] / "web" / "static"
_STATIC_TYPES: Final = {
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
    ".txt": "text/plain; charset=utf-8",
}


@route("GET", "/static/{path:path}", P)
async def static_file(request: Request) -> Response:
    """The vendored scripts, the stylesheet and the images of the interface (read-only tree).

    The login page needs them before there is a session, so the level is public; only files with
    a known extension under ``app/web/static`` are served and nothing outside that tree is ever
    resolved (dot segments, symlinks and hidden files are refused).
    """
    relative = str(request.path_params["path"])
    parts = relative.split("/")
    if (
        not relative
        or "\x00" in relative
        or any(p in {"", ".", ".."} or p.startswith(".") or "\\" in p for p in parts)
    ):
        raise ApiError(404, "E_NOT_FOUND")
    media = _STATIC_TYPES.get(Path(relative).suffix.lower())
    root = STATIC_ROOT.resolve()
    target = (root / relative).resolve()
    if media is None or not target.is_relative_to(root) or not target.is_file():
        raise ApiError(404, "E_NOT_FOUND")
    return FileResponse(target, media_type=media, headers={"Cache-Control": "public, max-age=3600"})


@route("GET", "/", G)
async def home(request: Request) -> Response:
    principal = me(request)
    services = sv(request)
    if principal.role is Role.GUEST:
        # A dedicated context builder that receives primitives, never domain objects.
        guest: dict[str, Any] = dict(
            guest_home_context(
                version=services.config.version,
                display_name=principal.display_name,
                locale=principal.locale,
                no_admins=principal.no_admins,
            )
        )
        # The notices about the user's own credentials (ASVS 2.2.3, 2.5.5) also reach guests; the
        # key is only present when there is something to say, so the closed contract is unchanged.
        own = await run(services.home_notices, principal.actor, principal.session_public_id)
        if own["credential_changes"]:
            guest["credential_changes"] = own["credential_changes"]
        if own["previous_failed_logins"]:
            guest["previous_failed_logins"] = own["previous_failed_logins"]
        if wants_json(request):
            return json_response(guest)
        return render(request, "guest_home.html", {"guest": guest})
    summary = await run(services.summary.summary, principal.actor)
    # The cached summary is shared: the per-user notices go in a copy (WEB_FOUNDATION.md).
    notices = await run(services.home_notices, principal.actor, principal.session_public_id)
    try:  # never in the way of the Summary: e.g. a missing exchange rate of the year
        interest = await run(services.deposits.headline, principal.actor)
    except (CashflowDomainError, WealthError):
        interest = {"unavailable": True}
    empty = await run(is_empty_install, services.factory)
    return respond(
        request,
        {**summary, "notices": notices, "interest": interest, "empty": empty},
        page="summary.html",
    )


@route("POST", "/notices/{id:int}/dismiss", A, writes=False)
async def dismiss_notice(request: Request) -> Response:
    """Dismiss one promotion notice for the signed-in administrator (ING-E4)."""
    services = sv(request)
    actor = actor_of(request)
    notice_id = path_id(request)
    store = services.ha_roles if services.ha_roles is not None else services.users
    assert store is not None  # noqa: S101  # nosec B101
    found = await run(store.dismiss_notice, actor, notice_id)
    if not found:
        raise ApiError(404, "E_NOT_FOUND")
    return json_response({"ok": True})


@route("GET", "/welcome", A)
async def welcome(request: Request) -> Response:
    services = sv(request)
    actor = actor_of(request)

    def steps() -> dict[str, Any]:
        require_admin(actor)
        return first_steps_status(services.factory, services.reconciler)

    return respond(request, await run(steps), page="first_steps/index.html")


class AuditQuery(Model):
    action: str | None = Field(default=None, max_length=64, pattern=r"^[a-z_.]+$")
    date_from: date | None = None
    date_to: date | None = None
    limit: int = Field(default=100, ge=1, le=500)
    offset: int = Field(default=0, ge=0, le=1_000_000)


@route("GET", "/audit", A)
async def audit_page(request: Request) -> Response:
    query = parse_query(AuditQuery, request)
    services = sv(request)
    actor = actor_of(request)

    def rows() -> dict[str, Any]:
        require_admin(actor)
        stmt = select(m.AuditLog).order_by(m.AuditLog.id.desc())
        if query.action:
            stmt = stmt.where(m.AuditLog.action == query.action)
        if query.date_from:
            stmt = stmt.where(m.AuditLog.at >= query.date_from.isoformat())
        if query.date_to:
            stmt = stmt.where(m.AuditLog.at < f"{query.date_to.isoformat()}~")
        with services.factory() as session:
            found = session.scalars(stmt.limit(query.limit).offset(query.offset))
            items = [
                {
                    "id": r.id,
                    "at": r.at,
                    "actor_kind": r.actor_kind.value,
                    "actor_id": r.actor_id,
                    "action": r.action,
                    "object_type": r.object_type,
                    "object_id": r.object_id,
                    "outcome": r.outcome.value,
                    "detail": None if r.detail is None else json.loads(r.detail),
                }
                for r in found
            ]
        return {"items": items, "limit": query.limit, "offset": query.offset}

    return respond(request, await run(rows), page="audit.html")


@route("GET", "/export", A)
async def export_page(request: Request) -> Response:
    return respond(
        request,
        {
            "warning": "The export contains all financial data without protection.",
            "formats": ["zip(csv+json)", "yaml"],
        },
        page="export.html",
    )


# ----------------------------------------------------------------------------- exports

_EXPORT_TABLES: tuple[type[m.Base], ...] = (
    m.Institution,
    m.Holder,
    m.Account,
    m.AccountHolder,
    m.Instrument,
    m.InstrumentAlias,
    m.AccountAlias,
    m.InstrumentPriceSource,
    m.Price,
    m.FxRate,
    m.Movement,
    m.PositionSnapshot,
    m.DeclaredPosition,
    m.PlannedItem,
    m.PlannedLink,
    m.ForecastDismissal,
    m.Category,
    m.CategoryRule,
    m.CounterpartyGroup,
    m.CounterpartyGroupKey,
    m.CounterpartyDismissal,
    m.MovementMatch,
    m.MovementMatchLeg,
    m.ImportProfile,
    m.ImportEditTombstone,
    m.ImportSameRow,
    m.ValueSeries,
    m.ValueIndex,
    m.Asset,
    m.AssetHolder,
    m.AssetValuation,
    m.Loan,
    m.LoanHolder,
    m.LoanAsset,
    m.LoanRatePeriod,
    m.LoanEvent,
    m.LoanPaymentLink,
    m.LoanCost,
    m.LoanCostMovement,
    m.Advance,
    m.AdvanceItem,
    m.BudgetLine,
    m.BudgetSpecial,
    m.BudgetOneOff,
    m.BudgetOneOffMovement,
    m.BudgetMonth,
    m.BudgetMonthLine,
    m.RecurringAnswer,
    m.ObservationDismissal,
    m.AccountUpToDate,
    m.Reference,
    m.ReferencePart,
    m.Portfolio,
    m.PortfolioPosition,
    m.PortfolioTarget,
    m.AccountBrokerFee,
    m.Deposit,
    m.InterestLink,
    m.WithholdingRule,
)
# Tables deliberately left out of the data export: accounts and sessions, the audit log, import
# working tables, rebuilt caches, reference data shipped with Caudal, and settings (exported
# apart, without the bookkeeping keys)
# (tests/api/test_rc3_export_tables.py keeps this list and _EXPORT_TABLES covering every model).
EXPORT_EXCLUDED: frozenset[str] = frozenset(
    {
        "AppUser",
        "UserSession",
        "HaUser",
        "HaGrant",
        "AuditLog",
        "ImportBatch",
        "ImportRow",
        "ImportGridRow",
        "DailyAccountValue",
        "DailyFlow",
        "PriceReplaced",
        "ProviderUsage",
        "DepreciationTableRow",
        "Setting",
    }
)


class _Plain(Decimal):
    """A Decimal that prints without an exponent, so a number stays an unquoted number."""

    def __str__(self) -> str:
        return format(self, "f")


def csv_safe(value: Any) -> Any:
    """Cell values for CSV: text that starts like a formula gets a leading ``'``, as in every
    other export (``protect``); numbers stay numbers (THREAT_MODEL LCE-I3, LCE-T2, CLAUDE.md)."""
    if value is None or isinstance(value, bool | int):
        return value
    if isinstance(value, Decimal):
        return _Plain(value)
    if isinstance(value, str):
        return protect(value)
    if hasattr(value, "value") and isinstance(getattr(value, "value", None), str):
        return csv_safe(value.value)
    return csv_safe(str(value))


def _build_export(session: Any) -> bytes:
    buffer = io.BytesIO()
    document: dict[str, Any] = {"exported_at": datetime.now(UTC).isoformat(), "tables": {}}
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for model in _EXPORT_TABLES:
            columns = [c.key for c in inspect(model).columns]
            rows = [[getattr(obj, c) for c in columns] for obj in session.scalars(select(model))]
            document["tables"][model.__tablename__] = [
                dict(zip(columns, (to_jsonable(v) for v in row), strict=True)) for row in rows
            ]
            out = io.StringIO()
            # Every text cell goes through csv_safe (formula prefix), as defusedcsv would do.
            # nosemgrep: python.lang.security.use-defusedcsv.use-defusedcsv
            writer = csv.writer(out, quoting=csv.QUOTE_NONNUMERIC)
            writer.writerow(columns)
            for row in rows:
                writer.writerow([csv_safe(v) for v in row])
            # A BOM so that spreadsheets read UTF-8; every text cell is quoted (LCE-T2).
            archive.writestr(f"{model.__tablename__}.csv", out.getvalue().encode("utf-8-sig"))
        settings = [
            {"key": s.key, "value": json.loads(s.value)}
            for s in session.scalars(select(m.Setting))
            if not is_bookkeeping_setting(s.key)
        ]
        document["tables"]["setting"] = settings
        archive.writestr("data.json", json.dumps(document, separators=(",", ":"), sort_keys=True))
    return buffer.getvalue()


def _check_rate_limit() -> None:
    with _export_lock:
        now = time.monotonic()
        if now - _last_export[0] < EXPORT_MIN_INTERVAL:
            raise ApiError(429, "E_EXPORT_TOO_SOON", headers={"Retry-After": "60"})
        _last_export[0] = now


@route("POST", "/export/data", AR, writes=False)
async def export_data(request: Request) -> Response:
    await read_body(request)
    _check_rate_limit()
    services = sv(request)
    actor = actor_of(request)

    def build() -> bytes:
        require_admin(actor)
        with acting_as(actor), services.factory.begin() as session:
            payload = _build_export(session)
            write_audit(
                session.connection(),
                AuditAction.EXPORT_DATA,
                detail={"bytes": len(payload)},
                actor=actor,
            )
        return payload

    payload = await run(build)
    name = f"caudal-export-{datetime.now(UTC):%Y%m%d}.zip"
    return Response(
        payload,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


class ExportProfilesBody(Model):
    confirm_personal: bool = False


@route("POST", "/export/profiles", AR, writes=False)
async def export_profiles(request: Request) -> Response:
    body = parse(ExportProfilesBody, await read_body(request))
    services = sv(request)
    actor = actor_of(request)

    def build() -> str:
        require_admin(actor)
        with services.factory() as session:
            holders = [h.display_name for h in session.scalars(select(m.Holder))]
            rows = list(
                session.scalars(
                    select(m.ImportProfile)
                    .where(m.ImportProfile.archived_at.is_(None))
                    .order_by(m.ImportProfile.id)
                )
            )
        documents: list[str] = []
        try:
            for row in rows:
                text, _hits = export_profile(
                    ImportProfile.from_yaml(row.yaml), holders, confirm=body.confirm_personal
                )
                documents.append(text)
        except ExportNeedsConfirmation as exc:
            raise ApiError(
                409, "E_EXPORT_NEEDS_CONFIRMATION", extra={"findings": len(exc.hits)}
            ) from None
        with services.factory.begin() as session:
            write_audit(
                session.connection(),
                AuditAction.EXPORT_PROFILES,
                detail={"profiles": len(rows)},
                actor=actor,
            )
        return "\n---\n".join(documents)

    text = await run(build)
    name = f"caudal-profiles-{datetime.now(UTC):%Y%m%d}.yaml"
    return Response(
        text,
        media_type="application/yaml",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
