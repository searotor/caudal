"""The service container of the application (built once; tests can override pieces)."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from jinja2 import Environment
from sqlalchemy import Engine, exists, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.api.config import AppConfig
from app.api.identity import IdentityResolver, default_locale
from app.api.jobs import BulkJobs, Maintenance
from app.api.render import Translator, make_environment
from app.api.summary import SummaryService
from app.auth.csrf import HmacCsrfTokens
from app.auth.ha import HaRoles
from app.auth.modes import Mode
from app.auth.notices import LoginNotices
from app.auth.passwords import Argon2PasswordHasher
from app.auth.sessions import SessionStore
from app.auth.setup import SetupToken
from app.auth.throttle import LoginThrottle
from app.auth.tls import TlsFiles, prepare_tls
from app.auth.users import UserService
from app.backup.service import Backups
from app.budget.estimates import BudgetEstimates
from app.budget.observations import Observations
from app.budget.recurring import RecurringService
from app.budget.service import BudgetService
from app.budget.upgrade import upgrade_budget
from app.cashflow.categories import Categories
from app.cashflow.counterparties import CounterpartiesService
from app.cashflow.service import CashflowService
from app.cashflow.suggestions import Suggestions
from app.community.catalog import MergedCatalog
from app.community.fetch import CatalogFetcher, catalog_client
from app.core.types import Actor, Role
from app.db import models
from app.db.clock import local_today_factory
from app.db.datadir import (
    DataPaths,
    check_permissions,
    prepare_data_dir,
    record_key_checks,
    repair_key_files,
)
from app.db.engine import (
    create_db_engine,
    make_session_factory,
)
from app.db.premigrate import (
    drop_leftover_snapshot,
    expire_copies,
    migrate,
    retry_pending_removal,
)
from app.db.value_cache import discard_old_values
from app.forecast.service import ForecastService
from app.i18n import translations as catalog_translations
from app.imports.grid_service import GridService
from app.imports.manual import ManualMovements
from app.imports.matches import MatchService
from app.imports.pp.importer import PortfolioPerformanceImporter
from app.imports.reconciliation import Reconciler
from app.imports.sandbox import ReaderSandbox, scrub_environ
from app.imports.service import Importer, Sandbox
from app.imports.tmpfiles import TmpFiles
from app.logging import log_event
from app.mqtt.paho_transport import PahoTransport
from app.mqtt.service import MqttService
from app.mqtt.snapshot import build_snapshot
from app.mqtt.supervisor import SupervisorClient
from app.portfolios.analysis import PortfolioAnalysis
from app.portfolios.planning import PlanningService
from app.portfolios.service import PortfolioService
from app.prices.http import GuardedHttpClient
from app.prices.keys import FileProviderKeyStore
from app.prices.price_csv import PriceCsvImporter
from app.prices.registry import allowed_hosts
from app.prices.scheduler import DailyJob
from app.prices.service import KeySource, SqlPriceService
from app.prices.types import ApiKey
from app.reports.service import ReportsService
from app.wealth.assets import AssetsService
from app.wealth.attention import AttentionService
from app.wealth.deposits import DepositsService
from app.wealth.indices import IndicesService
from app.wealth.links import LoanLinksService
from app.wealth.loans import LoansService
from app.wealth.networth import NetWorthService

_log = logging.getLogger("caudal.api")


@dataclass
class Services:
    config: AppConfig
    paths: DataPaths
    engine: Engine
    factory: sessionmaker[Session]
    csrf: HmacCsrfTokens
    identity: IdentityResolver
    templates: Environment
    translations: Translator
    default_locale: str
    hosts: tuple[str, ...]
    tmp: TmpFiles
    sandbox: Sandbox
    importer: Importer
    grid: GridService
    pp_importer: PortfolioPerformanceImporter
    price_csv: PriceCsvImporter
    manual: ManualMovements
    matches: MatchService
    reconciler: Reconciler
    catalog: MergedCatalog
    catalog_fetch: CatalogFetcher
    categories: Categories
    suggestions: Suggestions
    cashflow: CashflowService
    counterparties: CounterpartiesService
    estimates: BudgetEstimates  # the one the budget, the forecast and the savings share
    recurring: RecurringService
    observations: Observations
    budget: BudgetService
    forecast: ForecastService
    reports: ReportsService
    assets: AssetsService
    indices: IndicesService
    loans: LoansService
    loan_links: LoanLinksService
    deposits: DepositsService
    networth: NetWorthService
    portfolios: PortfolioService
    planning: PlanningService
    analysis: PortfolioAnalysis
    secret: bytes
    prices: SqlPriceService
    keys: FileProviderKeyStore
    summary: SummaryService
    scheduler: AsyncIOScheduler
    bulk: BulkJobs
    maintenance: Maintenance
    today: Callable[[], date]
    hasher: Argon2PasswordHasher
    backups: Backups
    tls_files: TlsFiles | None = None
    mqtt: MqttService | None = None
    sessions: SessionStore | None = None
    users: UserService | None = None
    throttle: LoginThrottle | None = None
    setup: SetupToken | None = None
    ha_roles: HaRoles | None = None
    # Called (synchronously, in the worker thread or the loop) after any successful change of
    # data: the summary cache first; the MQTT publisher joins here (SPEC 11).
    change_hooks: list[Callable[[], None]] = field(default_factory=list)
    login_notices: LoginNotices = field(default_factory=LoginNotices)

    @property
    def mqtt_available(self) -> bool:
        return self.mqtt is not None

    def home_notices(self, actor: Actor, session_public_id: str | None) -> dict[str, Any]:
        """The notices of the summary: promotions to admin not yet dismissed by this admin
        (ING-E4) and the failed sign-ins before this one, once (ASVS 2.2.3)."""
        pending: list[dict[str, Any]] = []
        if actor.role is Role.ADMIN:
            if self.ha_roles is not None:
                pending = self.ha_roles.pending_notices(actor)
            elif self.users is not None:
                pending = self.users.pending_notices(actor)
        failed = self.login_notices.take(session_public_id)
        changes: list[dict[str, str]] = []
        # only on the first page of a new session: "on the next sign-in" (ASVS 2.2.3, 2.5.5)
        if failed is not None and self.users is not None and actor.id is not None:
            changes = self.users.take_credential_changes(int(actor.id))
        return {
            "admin_promotions": pending,
            "previous_failed_logins": failed or None,
            "credential_changes": changes,
        }

    def mqtt_reconfigure(self) -> None:
        if self.mqtt is not None:
            self.mqtt.reconfigure()

    def data_changed(self) -> None:
        for hook in self.change_hooks:
            try:
                hook()
            except Exception as exc:  # noqa: BLE001 - a failing hook never fails the request
                log_event(_log, logging.ERROR, "E_CHANGE_HOOK", exc_type=type(exc).__name__)


class _KeyAdapter(KeySource):
    def __init__(self, store: FileProviderKeyStore) -> None:
        self._store = store

    def get(self, provider: str) -> ApiKey | None:
        return self._store.get(provider)


def _read_key(path: Path) -> bytes:
    return path.read_bytes()


def _setting_hosts(factory: sessionmaker[Session]) -> list[str] | None:
    with factory() as session:
        row = session.get(models.Setting, "allowed_hosts")
    value = None if row is None else json.loads(row.value)
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return [str(v) for v in value]
    return None


def _upgrade_budget(
    factory: sessionmaker[Session], secret: bytes, today: Callable[[], date] | None
) -> None:
    """A budget that cannot be converted now (a missing exchange rate) does not stop the start:
    it is tried again at the next one."""
    try:
        upgrade_budget(factory, secret, today)
    except Exception as exc:  # noqa: BLE001 - logged by its type; never the figures
        log_event(_log, logging.ERROR, "E_BUDGET_UPGRADE", exc_type=type(exc).__name__)


def build_services(
    config: AppConfig,
    *,
    hasher: Argon2PasswordHasher | None = None,
    sandbox: Sandbox | None = None,
    http: GuardedHttpClient | None = None,
    translations: Translator | None = None,
    today: Callable[[], date] | None = None,
    catalog_root: Path | None = None,
    catalog_http: Callable[[], GuardedHttpClient] = catalog_client,
    **overrides: Any,
) -> Services:
    """Prepare ``/data``, migrate and check the database, build every service."""
    paths = prepare_data_dir(config.data_dir, accept_new_keys=config.accept_new_keys)
    engine = create_db_engine(paths.db)
    try:
        migrate(engine, paths.db)
    except BaseException:
        engine.dispose()
        raise
    repair_key_files(paths)
    check_permissions(paths)
    factory = make_session_factory(engine)
    record_key_checks(factory, paths)
    discard_old_values(factory)
    secret = _read_key(paths.secret_key)
    _upgrade_budget(factory, secret, today)
    pepper = _read_key(paths.pepper_key)
    hasher = hasher or Argon2PasswordHasher(pepper)
    hosts = config.effective_hosts(_setting_hosts(factory))
    if config.mode is Mode.STANDALONE:
        tls_files = prepare_tls(config.data_dir, config.tls, hosts)
    else:
        tls_files = None
    tmp = TmpFiles(paths.tmp)
    box = sandbox or ReaderSandbox(paths.tmp)
    estimates = BudgetEstimates(factory, secret=secret, today=today)
    cashflow = CashflowService(factory, today=today, estimates=estimates)
    prices_http = http or GuardedHttpClient(allowed_hosts())
    catalog = MergedCatalog(config.data_dir, catalog_root)
    keys = FileProviderKeyStore(config.data_dir, factory)
    price_service = SqlPriceService(factory, prices_http, _KeyAdapter(keys), today=today)
    importer = Importer(factory, tmp, box, today=today)
    scheduler = AsyncIOScheduler(timezone="UTC")
    categories = Categories(factory)
    suggestions = Suggestions(factory)
    reconciler = Reconciler(factory)
    matches = MatchService(factory, today=today)
    deposits = DepositsService(factory, today=today)
    budget = BudgetService(
        factory, secret=secret, estimates=estimates, categories=categories,
        today=today or local_today_factory(factory),
    )  # fmt: skip
    summary = SummaryService(
        factory,
        cashflow,
        today=today,
        attention=AttentionService(factory, matches, deposits),
        budget=budget,
        pending_reconciliations=lambda: sum(
            1 for status in reconciler.overview() if status.status == "diff"
        ),
    )
    reconciler.household = summary.household
    portfolios = PortfolioService(factory, summary.engine)
    planning = PlanningService(
        factory, summary.engine, portfolios, today or local_today_factory(factory)
    )
    services = Services(
        config=config,
        paths=paths,
        engine=engine,
        factory=factory,
        csrf=HmacCsrfTokens(secret),
        identity=IdentityResolver(config, factory, None, None),
        templates=make_environment(),
        translations=translations or catalog_translations,
        default_locale=default_locale(factory),
        hosts=hosts,
        tmp=tmp,
        sandbox=box,
        importer=importer,
        grid=GridService(factory, box, importer=importer, today=today),
        pp_importer=PortfolioPerformanceImporter(factory, tmp, box, today=today),
        price_csv=PriceCsvImporter(factory, today=today),
        manual=ManualMovements(factory, today=today),
        matches=matches,
        reconciler=reconciler,
        catalog=catalog,
        catalog_fetch=CatalogFetcher(catalog, catalog_http),
        categories=categories,
        suggestions=suggestions,
        cashflow=cashflow,
        counterparties=CounterpartiesService(factory, secret=secret),
        prices=price_service,
        keys=keys,
        summary=summary,
        secret=secret,
        estimates=estimates,
        recurring=RecurringService(factory, estimates, categories, secret=secret, today=today),
        observations=Observations(factory, estimates, secret=secret, today=today),
        budget=budget,
        forecast=ForecastService(
            factory, secret=secret, today=today, suggestions=suggestions, estimates=estimates
        ),
        reports=ReportsService(factory, secret=secret, today=today, engine=summary.engine),
        assets=AssetsService(factory, today=today),
        indices=IndicesService(factory, prices_http, today=today),
        loans=LoansService(factory, today=today),
        loan_links=LoanLinksService(factory, today=today),
        deposits=deposits,
        networth=NetWorthService(factory, summary.engine, today=today),
        portfolios=portfolios,
        planning=planning,
        analysis=PortfolioAnalysis(factory, summary.engine, planning),
        scheduler=scheduler,
        bulk=None,  # type: ignore[arg-type]  # set below (needs the change hook)
        maintenance=None,  # type: ignore[arg-type]
        today=today or local_today_factory(factory),
        hasher=hasher,
        backups=Backups(
            factory,
            paths,
            tmp,
            hasher.slot,
            mode=config.mode,
            version=config.version,
            options=config.addon_options,
            scheduler=scheduler,
        ),
        tls_files=tls_files,
    )
    services.change_hooks.append(services.summary.invalidate)
    services.change_hooks.append(services.cashflow.invalidate)
    if config.mode is Mode.STANDALONE:
        services.sessions = SessionStore(factory)
        services.throttle = LoginThrottle(factory)
        services.setup = SetupToken(factory, env_token=config.setup_token)
        services.users = UserService(
            factory, hasher, services.throttle, services.sessions, services.setup
        )
        services.setup.ensure()
    else:
        assert config.addon_options is not None  # noqa: S101 - checked by AppConfig  # nosec B101
        services.ha_roles = HaRoles(factory, config.addon_options)
        services.mqtt = MqttService(
            factory,
            config.data_dir,
            mode="addon",
            credentials=SupervisorClient().mqtt_credentials,  # reads its token now
            transport_factory=PahoTransport,
            snapshot=lambda f: build_snapshot(
                f, today=services.today, household=services.summary.household
            ),
        )
        services.change_hooks.append(services.mqtt.notify_change)
    scrub_environ()  # every secret of the environment has been read by now
    services.identity = IdentityResolver(config, factory, services.sessions, services.ha_roles)
    services.bulk = BulkJobs(scheduler, categories, services.data_changed)
    services.maintenance = Maintenance(
        factory,
        DailyJob(factory, price_service),
        importer,
        services.sessions,
        services.data_changed,
        refresh_cache=services.summary.refresh_daily_cache,
        indices=services.indices,
        expire_copies=lambda: tidy_copies(),  # defined below
        save_months=services.budget.save_finished_months,
        follow_bills=services.recurring.follow_bills,
    )

    def tidy_copies() -> None:
        """Copies of the database that should not be there any more. Nothing raises."""
        expire_copies(factory, paths.db)
        retry_pending_removal(factory, paths.db)
        if config.mode is Mode.INGRESS:
            drop_leftover_snapshot(paths.db)

    tidy_copies()  # the database is up to date and checked: a clean start
    if config.accept_new_keys:
        log_event(_log, logging.WARNING, "W_ACCEPT_NEW_KEYS_ON")
    for key, value in overrides.items():
        setattr(services, key, value)
    log_event(_log, logging.INFO, "SERVICES_READY", ingress=config.mode is Mode.INGRESS)
    return services


def is_empty_install(factory: sessionmaker[Session]) -> bool:
    """No accounts and no movements yet: the Summary leads to "First steps" instead of charts."""
    with factory() as session:
        return not session.scalar(
            select(exists().select_from(models.Account))
        ) and not session.scalar(select(exists().select_from(models.Movement)))


def first_steps_status(factory: sessionmaker[Session], reconciler: Reconciler) -> dict[str, Any]:
    """The checklist of SPEC 6.3: ``{"steps": {key: {"count": n, "done": bool}}}``.

    Rules: ``institutions``/``holders``/``accounts`` (step 1) are done when there is at least one
    of each; ``movements`` (2) when any movement exists; ``opening`` (3) when a movement with
    ``reconciliation_kind = 'opening'`` exists (``skipped``: the user said it
    is not needed); ``price_sources`` (4) when no active instrument
    with ``pricing = 'auto'`` lacks a confirmed price source and there is at least one
    instrument (count = those pending);
    ``reconciliation`` (5) when at least one account has snapshots and the latest snapshot of
    every such account is ``ok`` or ``reviewed`` (count = accounts with a pending ``diff``).
    Counts only; no names or amounts.
    """
    M = models

    def count(model: Any) -> int:
        return int(session.scalar(select(func.count()).select_from(model)) or 0)

    with factory() as session:
        counts = {
            "institutions": count(M.Institution),
            "holders": count(M.Holder),
            "accounts": count(M.Account),
            "instruments": count(M.Instrument),
            "profiles": count(M.ImportProfile),
            "movements": count(M.Movement),
            "snapshots": count(M.PositionSnapshot),
        }
        openings = int(
            session.scalar(
                select(func.count())
                .select_from(M.Movement)
                .where(M.Movement.reconciliation_kind == "opening")
            )
            or 0
        )
        skipped = session.get(M.Setting, "opening_step_skipped")
        opening_skipped = skipped is not None and skipped.value == "true"
        unconfirmed = int(
            session.scalar(
                select(func.count())
                .select_from(M.Instrument)
                .where(
                    M.Instrument.pricing == M.Pricing.AUTO,
                    M.Instrument.archived_at.is_(None),
                    ~exists().where(
                        M.InstrumentPriceSource.instrument_id == M.Instrument.id,
                        M.InstrumentPriceSource.confirmed_at.is_not(None),
                    ),
                )
            )
            or 0
        )
    pending_recon = sum(1 for st in reconciler.overview() if st.status == "diff")
    steps: dict[str, dict[str, Any]] = {k: {"count": v, "done": v > 0} for k, v in counts.items()}
    steps["opening"] = {"count": openings, "done": openings > 0, "skipped": opening_skipped}
    steps["price_sources"] = {
        "count": unconfirmed,
        "done": counts["instruments"] > 0 and unconfirmed == 0,
    }
    steps["reconciliation"] = {
        "count": pending_recon,
        "done": counts["snapshots"] > 0 and pending_recon == 0,
    }
    return {"steps": steps}
