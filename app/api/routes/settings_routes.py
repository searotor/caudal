"""Settings, providers, API keys, wipe (SPEC 9, 4.2, 7.2)."""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import time
from decimal import Decimal
from typing import Any, Final
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, model_validator
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.requests import Request
from starlette.responses import Response

from app.api.access import AR, ARC, A
from app.api.body import Model, parse, read_body
from app.api.errors import ApiError
from app.api.render import respond
from app.api.routes.common import actor_of, me, ok, run, sv
from app.api.routes.lookups import reference_names
from app.api.routing import route
from app.backup.service import BackupError
from app.core.roles import require_admin
from app.db import models as m
from app.db.audit import AuditAction, acting_as, write_audit
from app.db.engine import truncate_wal
from app.db.premigrate import left_behind, note_pending_removal, remove_copies
from app.db.repository import SqlLedgerRepository
from app.logging import log_event
from app.mqtt.sensors import DEFAULT_SENSORS
from app.prices import settings as cfg
from app.prices.indices.registry import INDEX_PROVIDERS
from app.prices.keys import KeyStoreError
from app.prices.registry import PROVIDERS, price_provider
from app.prices.types import ApiKey
from app.wealth.withholding import WithholdingService

_log = logging.getLogger("caudal.settings")


_PCT: Final = r"^[0-9]{1,3}(\.[0-9]{1,2})?$"


_AMOUNT: Final = r"^[0-9]{1,12}(\.[0-9]{1,4})?$"
# Settings that a null takes back to «not written» instead of leaving as they are.
_CLEARABLE: Final = ("tax_estimate_pct", "tax_common_regime", "concentration_limit_pct")


class PriorLoss(Model):
    holder_id: int = Field(ge=1, le=2**62)
    year: int = Field(ge=1990, le=2200)
    amount: str | None = Field(default=None, pattern=_AMOUNT)  # blank: none left of that year


class SettingsBody(Model):
    base_currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    timezone: str | None = Field(default=None, max_length=64)
    default_locale: str | None = Field(default=None, pattern=r"^(es|en)$")
    daily_job_time: str | None = Field(default=None, pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
    prices_auto: bool | None = None
    category_suggestions: bool | None = None
    # months before the last check with the bank is called old; 0 = no reminder
    bank_check_months: int | None = Field(default=None, ge=0, le=24)
    # "First steps": the opening position is not needed
    opening_step_skipped: bool | None = None
    stale_price_days: int | None = Field(default=None, ge=1, le=60)
    tolerance_units: str | None = Field(default=None, pattern=r"^[0-9]{1,6}(\.[0-9]{1,6})?$")
    tolerance_cash: str | None = Field(default=None, pattern=r"^[0-9]{1,6}(\.[0-9]{1,4})?$")
    tolerance_value: str | None = Field(default=None, pattern=r"^[0-9]{1,6}(\.[0-9]{1,4})?$")
    liquidity_horizon_months: int | None = Field(default=None, ge=1, le=120)
    audit_retention_days: int | None = Field(default=None, ge=30, le=3650)
    projection_return_pct: str | None = Field(
        default=None, pattern=r"^-?[0-9]{1,2}(\.[0-9]{1,2})?$"
    )
    projection_horizon_months: int | None = Field(default=None, ge=12, le=600)
    # 0.1.0.dev13: withholding on deposit interest when the gross is not given; 0 = none
    deposit_withholding_pct: str | None = Field(
        default=None, pattern=r"^[0-9]{1,2}(\.[0-9]{1,2})?$"
    )
    projection_savings_window: int | None = Field(default=None)
    default_country: str | None = Field(default=None, pattern=r"^([A-Z]{2})?$")  # "" = none
    mqtt_enabled: bool | None = None
    mqtt_sensors: list[str] | None = Field(default=None, max_length=60)
    mqtt_rounding: str | None = Field(default=None, pattern=r"^(none|1|10|100|1000)$")
    mqtt_price_move_up_pct: str | None = Field(default=None, pattern=_PCT)
    mqtt_price_move_down_pct: str | None = Field(default=None, pattern=_PCT)
    # the settings of the portfolios (SPEC 16.4.1)
    tax_estimate_pct: str | None = Field(default=None, pattern=_PCT)  # null = no estimate
    tax_common_regime: bool | None = None  # null = not answered
    repurchase_months_listed: int | None = Field(default=None, ge=0, le=24)
    repurchase_months_unlisted: int | None = Field(default=None, ge=0, le=24)
    prior_losses: list[PriorLoss] | None = Field(default=None, max_length=200)
    deposit_guarantee_limit: str | None = Field(default=None, pattern=_AMOUNT)
    concentration_limit_pct: str | None = Field(default=None, pattern=_PCT)  # null = no limit

    @model_validator(mode="after")
    def _check(self) -> SettingsBody:
        if self.projection_savings_window not in (None, 3, 12):
            raise ValueError("window")
        if (
            self.projection_return_pct is not None
            and not -20 <= float(self.projection_return_pct) <= 20
        ):
            raise ValueError("return")
        for pct in (self.mqtt_price_move_up_pct, self.mqtt_price_move_down_pct):
            if pct is not None and Decimal(pct) > 100:
                raise ValueError("price_move")
        for pct in (self.tax_estimate_pct, self.concentration_limit_pct):
            if pct is not None and Decimal(pct) > 100:
                raise ValueError("portfolio_pct")
        if self.mqtt_sensors is not None and not all(
            re.fullmatch(r"[a-z0-9_]{1,48}", k) for k in self.mqtt_sensors
        ):
            raise ValueError("sensors")
        if self.timezone is not None:
            try:
                ZoneInfo(self.timezone)
            except (ZoneInfoNotFoundError, ValueError, OSError):
                raise ValueError("timezone") from None
        losses = self.prior_losses or []
        if len({(x.holder_id, x.year) for x in losses}) != len(losses):
            raise ValueError("prior_losses")
        return self


def _prior_losses(session: Session, losses: list[PriorLoss]) -> dict[str, Any]:
    """What is stored, holder -> year -> amount, with the holders sent written anew. Those the
    form does not show (the archived ones) keep theirs."""
    sent = {x.holder_id for x in losses}
    found = set(session.scalars(select(m.Holder.id).where(m.Holder.id.in_(sent))))
    if sent - found:
        raise ApiError(400, "E_VALIDATION", extra={"fields": ["prior_losses"]})
    stored: dict[str, Any] = _current(session).get("prior_losses") or {}
    for holder in sent:
        years = {
            str(x.year): x.amount for x in losses if x.holder_id == holder and x.amount is not None
        }
        if years:
            stored[str(holder)] = years
        else:
            stored.pop(str(holder), None)
    return stored


def _current(session: Any) -> dict[str, Any]:
    return {
        s.key: json.loads(s.value)
        for s in session.scalars(select(m.Setting))
        if not s.key.startswith("setup_token")
    }


@route("GET", "/settings", A)
async def settings_page(request: Request) -> Response:
    services, actor = sv(request), actor_of(request)
    locale = me(request).locale

    def load() -> dict[str, Any]:
        require_admin(actor)
        with services.factory() as session:
            values = _current(session)
        year = services.today().year
        return {
            "settings": values,
            # a loss can be used in the four years after its own
            "loss_years": list(range(year - 4, year)),
            "mqtt_available": services.mqtt_available,
            "mqtt_default_sensors": sorted(DEFAULT_SENSORS),
            "taxes": WithholdingService(services.factory).page(actor),
            "lookups": reference_names(services, actor, locale),
        }

    return respond(request, await run(load), page="settings/index.html")


def _valuation_settings(session: Session) -> tuple[str, int]:
    """The settings that enter every cached daily value: the currency and the stale flags."""
    return cfg.base_currency(session), cfg.stale_price_days(session)


@route("POST", "/settings", A)
async def settings_update(request: Request) -> Response:
    body = parse(SettingsBody, await read_body(request))
    services, actor = sv(request), actor_of(request)
    changes = body.model_dump(exclude_none=True)
    for key in _CLEARABLE:
        if key in body.model_fields_set and getattr(body, key) is None:
            changes[key] = None
    changes.pop("prior_losses", None)  # merged with what is stored, inside the transaction

    def work() -> list[str]:
        require_admin(actor)
        with acting_as(actor), services.factory.begin() as session:
            before = _valuation_settings(session)
            if body.prior_losses is not None:
                changes["prior_losses"] = _prior_losses(session, body.prior_losses)
            for key, value in changes.items():
                cfg._put(session, key, value, actor)
            after = _valuation_settings(session)
        if after != before:  # every cached daily value changes (SPEC 5.9)
            SqlLedgerRepository(services.factory).clear_cache()
        return sorted(changes)

    keys = await run(work)
    if any(k.startswith("mqtt_") or k == "default_locale" for k in keys):
        await run(services.mqtt_reconfigure)
    return ok(updated=keys)


# ----------------------------------------------------------------------------- providers


@route("GET", "/settings/providers", A)
async def providers_page(request: Request) -> Response:
    services, actor = sv(request), actor_of(request)

    def load() -> dict[str, Any]:
        require_admin(actor)
        with services.factory() as session:
            enabled = cfg.enabled_providers(session)
            manual = cfg.manual_only_providers(session)
            auto = cfg.prices_auto(session)
            rows = []
            key_error: str | None = None
            for p in PROVIDERS:
                is_set, since = False, None
                if p.needs_api_key:
                    try:
                        is_set, since = services.keys.is_set(p.id)
                    except KeyStoreError as exc:  # the page is where it gets fixed: always open
                        key_error = exc.code
                rows.append(
                    {
                        "id": p.id,
                        "official": p.official,
                        "needs_api_key": p.needs_api_key,
                        "enabled": p.id in enabled,
                        "manual_only": p.id in manual,
                        "daily_budget": cfg.daily_budget(session, p.id),
                        "key_configured": is_set,  # never the value
                        "key_set_at": since,
                        "key_managed_outside": p.needs_api_key
                        and services.keys.managed_outside(p.id),
                    }
                )
            index_sources = [
                {
                    "id": p.id,
                    "official": p.official,
                    "enabled": p.id in enabled,
                    "last_ok_on": session.scalar(
                        select(func.max(m.ValueSeries.last_ok_on)).where(
                            m.ValueSeries.source == m.IndexSource(p.source)
                        )
                    ),
                }
                for p in INDEX_PROVIDERS
            ]
        return {
            "providers": rows,
            "index_sources": index_sources,
            "ecb_enabled": "ecb" in enabled,
            "prices_auto": auto,
            "key_error": key_error,
        }

    return respond(request, await run(load), page="settings/providers.html")


class ProviderBody(Model):
    enabled: bool | None = None
    acknowledged: bool = False
    manual_only: bool | None = None
    daily_budget: int | None = Field(default=None, ge=1, le=100_000)


@route("POST", "/settings/providers/{provider_id}", A)
async def provider_update(request: Request) -> Response:
    body = parse(ProviderBody, await read_body(request))
    services, actor = sv(request), actor_of(request)
    provider_id = str(request.path_params["provider_id"])

    def work() -> None:
        require_admin(actor)
        with acting_as(actor), services.factory.begin() as session:
            if body.enabled is True:
                cfg.enable_provider(session, provider_id, actor, acknowledged=body.acknowledged)
            elif body.enabled is False:
                cfg.disable_provider(session, provider_id, actor)
            if body.manual_only is not None:
                cfg.set_provider_manual_only(session, provider_id, body.manual_only, actor)
            if body.daily_budget is not None:
                cfg.set_daily_budget(session, provider_id, body.daily_budget, actor)

    await run(work)
    return ok()


class KeyBody(Model):
    key: str = Field(min_length=8, max_length=128)


def _check_keyed(provider_id: str) -> None:
    try:
        provider = price_provider(provider_id)
    except KeyError:
        raise ApiError(404, "E_PROVIDER_NOT_FOUND") from None
    if not provider.needs_api_key:
        raise ApiError(400, "E_PROVIDER_NO_KEY_NEEDED")


@route("POST", "/settings/providers/{provider_id}/key", AR)
async def provider_key_set(request: Request) -> Response:
    body = parse(KeyBody, await read_body(request))
    services, actor = sv(request), actor_of(request)
    provider_id = str(request.path_params["provider_id"])
    _check_keyed(provider_id)

    def work() -> None:
        try:
            services.keys.set(provider_id, ApiKey(body.key), actor)
        except KeyStoreError as exc:
            raise ApiError(400, exc.code) from None

    await run(work)
    return ok()  # the connection test is the next refresh; the value is never echoed


@route("POST", "/settings/providers/{provider_id}/key/delete", AR)
async def provider_key_delete(request: Request) -> Response:
    await read_body(request)
    services, actor = sv(request), actor_of(request)
    provider_id = str(request.path_params["provider_id"])
    _check_keyed(provider_id)
    await run(services.keys.set, provider_id, None, actor)
    return ok()


# ----------------------------------------------------------------------------- wipe

_WIPE_ORDER: Final = (
    m.PortfolioTarget,
    m.PortfolioPosition,
    m.Portfolio,
    m.ReferencePart,
    m.Reference,
    m.AccountBrokerFee,
    m.AdvanceItem,
    m.Advance,
    m.BudgetMonthLine,
    m.BudgetMonth,
    m.BudgetSpecial,
    m.BudgetLine,
    m.RecurringAnswer,
    m.ObservationDismissal,
    m.AccountUpToDate,
    m.LoanCostMovement,
    m.LoanCost,  # before the disbursement it was taken out of
    m.LoanPaymentLink,
    m.LoanEvent,
    m.LoanRatePeriod,
    m.LoanAsset,
    m.LoanHolder,
    m.Loan,
    m.AssetValuation,
    m.AssetHolder,
    m.Asset,
    m.ValueIndex,
    m.ValueSeries,
    m.MovementMatchLeg,
    m.MovementMatch,
    m.InterestLink,
    m.Deposit,  # before its movements and its account
    m.WithholdingRule,  # only those of an account (_WIPE_ONLY)
    m.PlannedLink,
    m.ForecastDismissal,
    m.DailyFlow,
    m.DailyAccountValue,
    m.Movement,
    m.DeclaredPosition,
    m.PositionSnapshot,
    m.ImportGridRow,
    m.ImportRow,
    m.ImportEditTombstone,
    m.ImportSameRow,
    m.ImportBatch,
    m.PriceReplaced,
    m.Price,
    m.FxRate,
    m.InstrumentPriceSource,
    m.InstrumentAlias,
    m.AccountAlias,
    m.PlannedItem,
    m.CategoryRule,
    m.CounterpartyGroupKey,
    m.CounterpartyGroup,
    m.CounterpartyDismissal,
    m.AccountHolder,
    m.Account,
    m.Instrument,
    m.Holder,
    m.Institution,
    m.ImportProfile,
)
# Of these only part is deleted: the rules of a country are settings and stay.
_WIPE_ONLY: Final = {m.WithholdingRule: m.WithholdingRule.account_id.is_not(None)}
# What the total deletion leaves, on purpose: users, settings (categories and the country rules
# of the settings page among them), the audit log, shipped reference data and a usage counter
# (tests/api/test_rc3_round4.py keeps this and _WIPE_ORDER covering every model).
WIPE_KEPT: Final = frozenset(
    {
        "AppUser",
        "UserSession",
        "HaUser",
        "HaGrant",
        "Setting",
        "Category",
        "AuditLog",
        "DepreciationTableRow",
        "ProviderUsage",
    }
)


@route("POST", "/settings/wipe", ARC)
async def settings_wipe(request: Request) -> Response:
    """Total deletion of the financial data (ASVS 8.3.2). Users, settings and the audit stay."""
    await read_body(request)
    services, actor = sv(request), actor_of(request)

    def work() -> None:
        require_admin(actor)
        with services.factory.begin() as session:
            conn = session.connection()
            # an account another one settles in cannot be deleted before it
            conn.execute(update(m.Account).values(settlement_account_id=None))
            for model in _WIPE_ORDER:
                statement = delete(model)
                if model in _WIPE_ONLY:
                    statement = statement.where(_WIPE_ONLY[model])
                conn.execute(statement)
            write_audit(conn, AuditAction.DATA_WIPE, actor=actor)
        wiped_at = time.time_ns()
        wal_left = False
        try:
            # the deleted rows do not stay in the -wal either; a busy database keeps them
            wal_left = not truncate_wal(services.factory)
        except (OSError, sqlite3.Error, SQLAlchemyError) as exc:
            log_event(_log, logging.ERROR, "E_WIPE_COPIES", error_type=type(exc).__name__)
            wal_left = True
        failed = remove_copies(services.paths.db)  # no copy of the deleted data stays in /data
        if failed or wal_left:  # the data is deleted; say that a copy may remain, keep trying
            seen = left_behind(services.paths.db, failed)
            try:
                note_pending_removal(services.factory, failed, wiped_at, seen)
            except SQLAlchemyError as exc:
                log_event(_log, logging.ERROR, "E_WIPE_COPIES", error_type=type(exc).__name__)
            services.data_changed()  # an error answer does not run the hook of the route
            raise ApiError(409, "E_WIPE_COPIES")

    def discard_copies() -> None:
        """An encrypted copy, or one waiting to be restored: after the data, never before."""
        try:
            services.backups.discard()
        except BackupError as exc:
            raise ApiError(exc.status, exc.code) from None

    require_admin(actor)
    if services.backups.working():  # a copy of what is being deleted would stay
        raise ApiError(409, "E_BACKUP_BUSY")
    try:
        await run(work)
    except ApiError as exc:
        if exc.code == "E_WIPE_COPIES":  # the data is deleted
            await run(discard_copies)
        raise
    await run(discard_copies)
    return ok()
