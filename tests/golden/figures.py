"""Everything the application calculates for a household, as text (stage 1 of 1.1.0).

`figures` asks the services and the calculator for each section; `responses` asks for the JSON of
every screen of the menu. Numbers are text with every decimal they have: a snapshot that rounds
would hide the change it is there to find.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import closing, contextmanager
from dataclasses import dataclass, fields, is_dataclass
from datetime import date, timedelta
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import Any

from httpx import Response
from sqlalchemy import select
from starlette.testclient import TestClient

from app.api.app import create_app
from app.api.config import AppConfig
from app.api.services import Services
from app.auth.modes import AddonOptions, Mode
from app.core.calc import Calculator
from app.core.calc.cashflow import add_months, month_start
from app.core.calc.numeric import calc_context
from app.core.calc.periods import period_start
from app.core.types import Scope, ScopeKind
from app.db import models as m
from app.reports.service import ReportQuery, SeriesQuery
from tests.api.conftest import (
    PROXY,
    fast_hasher,
    ha_headers,
    offline_catalog_http,
    offline_http,
)
from tests.golden.households import ADMIN, SECRET

Section = dict[str, Any]
HOUSEHOLD = Scope(ScopeKind.HOUSEHOLD)
SPANS = ("1m", "6m", "ytd", "1y", "5y", "all")


# keys of invented texts: the start is enough to compare, and whole they look like a secret
_HMAC = re.compile(r"\b([0-9a-f]{8})[0-9a-f]{56}\b")


@dataclass(frozen=True)
class Application:
    services: Services
    client: TestClient

    def get(self, url: str, accept: str) -> Response:
        """The answer to the administrator (`build_harness` would open the Summary first)."""
        return self.client.get(url, headers={**ha_headers("admin"), "Accept": accept})


@contextmanager
def application(database: Path, root: Path, today: date) -> Iterator[Application]:
    """The whole application over a copy of `database`, with a fixed day and fixed keys."""
    root.mkdir(mode=0o700)
    for name in ("secret.key", "pepper.key"):
        (root / name).write_bytes(SECRET)
        (root / name).chmod(0o600)
    with (
        closing(sqlite3.connect(database)) as src,
        closing(sqlite3.connect(root / "caudal.db")) as dst,
    ):
        src.backup(dst)
    environment = dict(os.environ)  # the application clears secrets from it when it starts
    umask = os.umask(0o022)  # and it sets its own for the life of the process
    app = create_app(
        AppConfig(mode=Mode.INGRESS, data_dir=root, addon_options=AddonOptions(admins=("alice",))),
        hasher=fast_hasher(),
        http=offline_http(),
        catalog_http=offline_catalog_http,
        today=lambda: today,
    )
    services: Services = app.state.services
    try:
        yield Application(services, TestClient(app, client=PROXY))
    finally:
        services.engine.dispose()
        os.umask(umask)
        os.environ.update(environment)


def plain(value: Any) -> Any:
    """JSON types only; a decimal keeps all its digits."""
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, Enum):
        return plain(value.value)
    if isinstance(value, str):
        return _HMAC.sub(r"\1", value)
    if value is None or isinstance(value, bool | int):
        return value
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {k if isinstance(k, str) else _key(k): plain(v) for k, v in value.items()}
    if isinstance(value, set | frozenset):
        return sorted((plain(v) for v in value), key=str)
    if isinstance(value, list | tuple):
        return [plain(v) for v in value]
    if is_dataclass(value):
        return {f.name: plain(getattr(value, f.name)) for f in fields(value)}
    raise TypeError(f"unexpected {type(value).__name__}")  # a float would be a bug by itself


def _key(value: Any) -> str:
    found = plain(value)
    return found if isinstance(found, str) else json.dumps(found, sort_keys=True)


# --------------------------------------------------------------------------- figures


def figures(services: Services, today: date) -> dict[str, Section]:
    """One section per kind of figure, in the order of the plan."""
    engine = services.summary.engine(ADMIN)
    first = min(d for a in engine.ledger.accounts if (d := engine.calc.first_activity(a)))
    with calc_context():
        found = {
            "summary": services.summary.summary(ADMIN),
            "positions": _positions(engine.calc, today),
            "returns": _returns(services, engine.calc, first, today),
            "lots": _lots(engine.calc, today),
            "realized": _realized(engine.calc, first, today),
            "months": _months(services, first, today),
            "reports": _reports(services, today),
            "forecast": _forecast(services, today),
            "wealth": _wealth(services, first),
            "interest": _interest(services, first, today),
            "reconciliation": _reconciliation(services),
            "transfers": _transfers(services, today),
        }
    return {name: plain(section) for name, section in found.items()}


def _positions(calc: Calculator, today: date) -> Section:
    accounts = {i: calc.holdings(Scope(ScopeKind.ACCOUNT, i), today) for i in calc.account_ids()}
    instruments = {
        i: calc.holdings(Scope(ScopeKind.INSTRUMENT, i), today) for i in calc.instruments
    }
    return {
        "accounts": {
            i: {"value": calc.value(Scope(ScopeKind.ACCOUNT, i), today), "holdings": held}
            for i, held in accounts.items()
        },
        "instruments": instruments,
    }


def _scopes(services: Services, calc: Calculator) -> list[Scope]:
    with services.factory() as s:
        holders = list(s.scalars(select(m.Holder.id).order_by(m.Holder.id)))
        institutions = list(s.scalars(select(m.Institution.id).order_by(m.Institution.id)))
    classes = sorted({i.asset_class for i in calc.instruments.values()})
    return [
        HOUSEHOLD,
        *(Scope(ScopeKind.HOLDER, i) for i in holders),
        *(Scope(ScopeKind.INSTITUTION, i) for i in institutions),
        *(Scope(ScopeKind.ACCOUNT, i) for i in calc.account_ids()),
        *(Scope(ScopeKind.ASSET_CLASS, c) for c in classes),
        *(Scope(ScopeKind.INSTRUMENT, i) for i in sorted(calc.instruments)),
    ]


def _returns(services: Services, calc: Calculator, first: date, today: date) -> Section:
    """Every figure of a period (TWR, XIRR, flows, income, fees...) for every scope."""
    out: Section = {}
    for scope in _scopes(services, calc):
        name = scope.kind.value if scope.ref is None else f"{scope.kind.value}:{scope.ref}"
        out[name] = {
            span: calc.summary(scope, period_start(span, today, first_activity=first), today)
            for span in SPANS
        }
    for year in range(first.year, today.year):
        start = max(first, date(year, 1, 1))
        out["household"][str(year)] = calc.summary(HOUSEHOLD, start, date(year, 12, 31))
    return out


def _lots(calc: Calculator, today: date) -> Section:
    return {
        f"{account}:{instrument}": calc.lots(account, instrument, today)
        for account in calc.account_ids()
        for instrument in calc.position_instruments(account)
    }


def _realized(calc: Calculator, first: date, today: date) -> Section:
    return {"household": calc.realized(HOUSEHOLD, first, today)}


def _months(services: Services, first: date, today: date) -> Section:
    """Income, expenses and savings of every month, and the bridge of the last twelve."""
    months: list[Any] = []
    end = month_start(today)
    while end >= month_start(first):
        months += reversed(services.cashflow.series(ADMIN, end_month=end, months=12))
        end = add_months(end, -12)
    return {
        "months": [x for x in reversed(months) if x.month >= month_start(first)],
        "last": services.cashflow.month(month_start(today), ADMIN),
        "bridge": services.cashflow.bridge_series(ADMIN),
        "projection": services.cashflow.projection(ADMIN),
    }


def _reports(services: Services, today: date) -> Section:
    """The nine reports; the ones with a period, for the last whole year and the last quarter."""
    reports = services.reports
    out: Section = {}
    year = ReportQuery(period="year", ref=str(today.year - 1))
    quarter = ReportQuery(period="quarter")
    with services.factory() as s:
        parent = s.scalars(
            select(m.Category.id).where(m.Category.system_key == "expense.housing")
        ).one()
    for name, query in (("year", year), ("quarter", quarter)):
        out[name] = {
            "breakdown": reports.breakdown(ADMIN, query),
            "category": reports.category(ADMIN, parent, query),
            "compare": reports.compare(ADMIN, query.model_copy(update={"compare": "prev"})),
            "flow": _without_floats(reports.flow(ADMIN, query)),
            "heatmap": [reports.heatmap(ADMIN, query, side) for side in ("income", "expense")],
            "counterparties": [
                reports.counterparties(ADMIN, query, side) for side in ("income", "expense")
            ],
        }
    out["networth"] = [
        reports.networth(ADMIN, span, group)
        for span in ("1y", "5y", "all")
        for group in ("kind", "asset_class")
    ]
    out["savings_rate"] = reports.savings_rate(ADMIN, SeriesQuery(months=36))
    out["fixed_variable"] = reports.fixed_variable(ADMIN, SeriesQuery(months=36))
    return out


def _without_floats(flow: Section) -> Section:
    """`geometry` is the drawing of the chart (pixels), not a figure."""
    return {k: v for k, v in flow.items() if k != "geometry"}


def _forecast(services: Services, today: date) -> Section:
    forecast = services.forecast
    current = month_start(today)
    return {
        "items": forecast.items(ADMIN),
        "scenarios": forecast.scenarios(ADMIN),
        "calendar": forecast.calendar(ADMIN),
        "proposals": forecast.proposals(ADMIN),
        "actual": [forecast.actual(ADMIN, add_months(current, -k)) for k in range(3)],
        "links": forecast.links(ADMIN, add_months(current, -5), today),
    }


def _wealth(services: Services, first: date) -> Section:
    loans, assets = services.loans, services.assets
    with services.factory() as s:
        loan_ids = list(s.scalars(select(m.Loan.id).order_by(m.Loan.id)))
        asset_ids = list(s.scalars(select(m.Asset.id).order_by(m.Asset.id)))
        holder_ids = list(s.scalars(select(m.Holder.id).order_by(m.Holder.id)))
    return {
        "networth": [services.networth.today(ADMIN, holder_id=h) for h in (None, *holder_ids)],
        "series": [services.networth.series(ADMIN, "all", holder_id=h) for h in (None, 1)],
        "loans": loans.list(ADMIN),
        "loan": [loans.detail(ADMIN, i) for i in loan_ids],
        "schedule": [loans.schedule(ADMIN, i) for i in loan_ids],
        "links": services.loan_links.links(ADMIN, first, first + timedelta(days=365), "applied", 1),
        "assets": assets.list(ADMIN),
        "asset": [assets.detail(ADMIN, i) for i in asset_ids],
        "asset_series": [assets.series(ADMIN, i, "all") for i in asset_ids],
    }


def _interest(services: Services, first: date, today: date) -> Section:
    deposits = services.deposits
    years = range(first.year, today.year + 1)
    return {
        "deposits": deposits.page(ADMIN),
        "years": {y: deposits.interest(ADMIN, y) for y in years},
        "entries": {y: deposits.interest_entries(ADMIN, y) for y in years},
        "checks": {y: deposits.interest_checks(ADMIN, y) for y in years},
    }


def _reconciliation(services: Services) -> Section:
    with services.factory() as s:
        ids = list(s.scalars(select(m.PositionSnapshot.id).order_by(m.PositionSnapshot.id)))
    return {
        "overview": services.reconciler.overview(),
        "reports": {i: services.reconciler.report(i) for i in ids},
    }


def _transfers(services: Services, today: date) -> Section:
    page, counts = services.matches.page_with_counts(
        ADMIN, start=today - timedelta(days=365), end=today
    )
    return {"page": page, "counts": counts}


# --------------------------------------------------------------------------- JSON screens

# the menu, its tabs and the JSON the charts ask for; `{...}` is filled from the database
SCREENS: tuple[str, ...] = (
    "/",
    "/accounts",
    "/accounts/{account}",
    "/instruments",
    "/instruments/{instrument}",
    "/movements",
    "/movements?page=5",
    "/movements?search=imaginario",
    "/movements/review",
    "/charts/household/series.json?range=all",
    "/charts/networth/series.json?range=all",
    "/charts/account/{account}/series.json?range=all",
    "/charts/instrument/{instrument}/series.json?range=all",
    "/cashflow",
    "/cashflow/{month}",
    "/cashflow/series.json",
    "/cashflow/bridge.json",
    "/cashflow/projection",
    "/cashflow/projection.json",
    "/reports",
    "/reports/breakdown.json?period=year&ref={year}",
    "/reports/category/{category}.json?period=year&ref={year}",
    "/reports/compare.json?period=year&ref={year}&compare=prev",
    "/reports/flow.json?period=year&ref={year}",
    "/reports/heatmap.json?period=year&ref={year}",
    "/reports/counterparties.json?period=year&ref={year}",
    "/reports/networth.json?range=all",
    "/reports/savings-rate.json?months=36",
    "/reports/fixed-variable.json?months=36",
    "/forecast",
    "/forecast/scenarios.json",
    "/forecast/calendar",
    "/forecast/calendar.json",
    "/forecast/items",
    "/forecast/proposals",
    "/budget",
    "/budget/{month}",
    "/budget/adjust",
    "/forecast/links",
    "/budget/recurring",
    "/categories",
    "/categories/rules",
    "/networth",
    "/assets",
    "/assets/{asset}",
    "/assets/{asset}/series.json?range=all",
    "/loans",
    "/loans/{loan}",
    "/loans/{loan}/schedule.json",
    "/loans/links",
    "/deposits",
    "/deposits/candidates",
    "/interest",
    "/interest/list",
    "/indices",
    "/indices/{index}",
    "/reconciliation",
    "/reconciliation/{snapshot}",
    "/transfers/candidates",
    "/transfers/candidates/pending?from={from}&to={to}",
    "/import",
    "/profiles",
    "/profiles/catalog",
    "/welcome",
    "/institutions",
    "/holders",
    "/settings",
    "/settings/providers",
    "/ha-users",
    "/audit",
    "/export",
)


def screens(services: Services, today: date) -> list[str]:
    """`SCREENS` with the first row of each table (the busiest account and instrument)."""
    with services.factory() as s:
        ids = {
            name: s.scalars(select(model.id).order_by(model.id).limit(1)).one()
            for name, model in (
                ("asset", m.Asset),
                ("loan", m.Loan),
                ("index", m.ValueSeries),
                ("snapshot", m.PositionSnapshot),
            )
        }
        ids["account"] = s.scalars(
            select(m.Movement.account_id)
            .where(m.Movement.instrument_id.is_not(None))
            .order_by(m.Movement.account_id)
            .limit(1)
        ).one()
        ids["instrument"] = s.scalars(
            select(m.Movement.instrument_id)
            .where(m.Movement.instrument_id.is_not(None))
            .order_by(m.Movement.instrument_id)
            .limit(1)
        ).one()
        ids["category"] = s.scalars(
            select(m.Category.id).where(m.Category.system_key == "expense.housing")
        ).one()
    month = add_months(month_start(today), -1)
    filled = {**{k: str(v) for k, v in ids.items()}, "month": f"{month:%Y-%m}", "to": str(today)}
    filled["from"] = str(today - timedelta(days=90))
    return [url.format(**filled, year=today.year - 1) for url in SCREENS]


# written by the clock of the machine, not calculated
_CLOCK = re.compile(r'"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[^"]*"')
# what depends on the version, the catalog or the people who opened the test application
_NOT_FIGURES = ("/settings", "/profiles", "/ha-users", "/audit", "/export", "/import")


def responses(app: Application, today: date) -> dict[str, str]:
    """Address -> digest of its JSON answer, for the screens that show data of the household."""
    out = {}
    for url in screens(app.services, today):
        if url.startswith(_NOT_FIGURES):
            continue
        answer = app.get(url, "application/json")
        assert answer.status_code == 200, (url, answer.text)
        text = _CLOCK.sub('"<clock>"', answer.text)
        out[url] = digest(text)
    return out


# --------------------------------------------------------------------------- the files


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def dump(document: Any) -> str:
    return json.dumps(document, indent=1, sort_keys=True, ensure_ascii=False) + "\n"


def condensed(sections: dict[str, Section]) -> dict[str, Any]:
    """The large household: a digest per part of each section and the totals of the summary."""
    summary = sections["summary"]
    return {
        "digests": {
            name: {part: digest(dump(value)) for part, value in section.items()}
            for name, section in sections.items()
        },
        "totals": {
            "net_worth": summary["net_worth"],
            "wealth": summary["wealth"],
            "liquidity": summary["liquidity"],
            "investments": summary["investments"],
            "savings": summary["savings"],
            "accounts": {
                i: found["value"] for i, found in sections["positions"]["accounts"].items()
            },
            "household": sections["returns"]["household"]["all"],
            "months": len(sections["months"]["months"]),
            "realized": len(sections["realized"]["household"]),
        },
    }


def snapshot(database: Path, root: Path, today: date, *, whole: bool) -> str:
    """The text of the golden file of a household."""
    with application(database, root, today) as app:
        sections = figures(app.services, today)
        answers = responses(app, today)
    return dump({**(sections if whole else condensed(sections)), "responses": answers})
