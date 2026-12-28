"""Security invariants over the whole route table (audit). Invented data only.

The routes are read from `app.api.routing.ROUTES`, so a new route is covered without editing this
module: authorisation with real ids, CSRF, the Ingress identity gate, security headers, and the
exports (formula injection and file names).
"""

from __future__ import annotations

import csv
import io
import itertools
import json
import os
import re
import threading
import tracemalloc
import unicodedata
import zipfile
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlencode

import httpx
import pytest
from alembic import command
from defusedxml import ElementTree
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.testclient import TestClient

from app.api.app import create_app
from app.api.config import AppConfig
from app.api.edge import body_limit
from app.api.errors import FORBIDDEN_BODY
from app.api.render import free_text
from app.api.routes import instruments, load_all, movements, system
from app.api.routes.common import EXPORT_GATE
from app.api.routing import ROUTES, RouteDef
from app.auth.csrf import CSRF_TTL_SECONDS, HmacCsrfTokens
from app.auth.ha import HaRoleError
from app.auth.modes import AddonOptions, Mode, ha_name_key, is_plain_name, load_addon_options
from app.cashflow.service import CashflowService
from app.core.calc.cashflow import add_months, month_start
from app.core.calc.flags import CalcError, NegativeUnits
from app.core.textcheck import is_invisible
from app.core.types import ROLE_RANK, Actor, MovementType, Role
from app.db import models as m
from app.db.engine import alembic_config
from app.imports.sandbox import is_sensitive_env
from app.imports.values import clean_text
from app.reports.export import ReportTable, export_table, protect
from app.reports.ods_writer import write_ods
from app.reports.service import EXPORT_REPORTS
from app.reports.xlsx_writer import CHUNK_ROWS, write_xlsx
from tests.api.conftest import (
    HA_IDS,
    PROXY,
    Harness,
    build_harness,
    fast_hasher,
    ha_headers,
)
from tests.api.test_matrix import FILL, concrete

load_all()

MODES = (Mode.INGRESS, Mode.STANDALONE)
TODAY = datetime.now(UTC).date()
LAST = add_months(month_start(TODAY), -1)
MARK = "Qzx~Vkw"  # inside every seeded text, never reaching a guest (a tilde: no token has one)
JSON = {"Accept": "application/json"}
SAFE = ("GET", "HEAD", "OPTIONS")
PREFIXES = ("=", "+", "-", "@", "\t", "\r", "\n")
HOSTILE = (f"={MARK}1+1", f"+{MARK}", f"-{MARK}", f"@{MARK}(A1)", f"\t={MARK}", f"\r={MARK}",
           f"\n={MARK}", f"  ={MARK}", f'={MARK}";"=2')  # fmt: skip
FORMATS = ("csv", "xlsx", "ods")

# Unsafe routes open below `admin`. Adding one is a security decision: it must be listed here.
SELF_SERVICE = {  # any signed-in person, only over their own session or password
    ("POST", "/logout"),
    ("POST", "/reauth"),
    ("POST", "/me/password"),
    ("POST", "/me/sessions/{public_id}/revoke"),
}
PUBLIC_UNSAFE = {("POST", "/setup"), ("POST", "/login")}
VIEWER_PREVIEWS = {
    ("POST", "/loans/preview"),
    ("POST", "/loans/{id:int}/rates/preview"),
    ("POST", "/loans/{id:int}/events/preview"),
    ("POST", "/portfolios/reports/sale"),
    ("POST", "/portfolios/{id:int}/buy"),
}

GET_EXPORTS = sorted(
    d.path
    for d in ROUTES
    if d.method == "GET" and d.path.endswith("/export") and d.path != "/export"
)  # `/export` is the HTML page
UNSAFE = [d for d in ROUTES if d.method not in SAFE]


def _key(d: RouteDef) -> tuple[str, str]:
    return d.method, d.path


def _route_id(value: Any) -> str | None:
    if isinstance(value, RouteDef):
        return f"{value.method}-{value.path}"
    if isinstance(value, Mode):
        return value.value
    return None


def _cases(routes: list[RouteDef]) -> list[tuple[Mode, RouteDef]]:
    return [(mode, d) for mode in MODES for d in routes if d.exists_in(mode)]


def _above(d: RouteDef, role: Role) -> bool:
    return d.access.role is not None and ROLE_RANK[d.access.role] > ROLE_RANK[role]


# ----------------------------------------------------------------------------- seeded book


def _seed(h: Harness) -> None:
    with h.services.factory.begin() as s:
        bank = m.Institution(name=HOSTILE[0])
        s.add(bank)
        s.flush()
        savings = m.Account(institution_id=bank.id, name=HOSTILE[1], type=m.AccountType.SAVINGS,
                            currency="EUR", cash_tracking=True, counts_as_liquidity=True,
                            track_cashflow=True)  # fmt: skip
        s.add(savings)
        s.flush()
        for i, name in enumerate(HOSTILE):
            funds = m.Account(institution_id=bank.id, name=f"{name}{i}",
                              type=m.AccountType.FUND_ACCOUNT, currency="EUR",
                              cash_tracking=False, counts_as_liquidity=False)  # fmt: skip
            fund = m.Instrument(other_code=f"QZ-{i}", name=f"{name}{i}", kind="fund",
                                asset_class="equity", currency="EUR")  # fmt: skip
            s.add_all([funds, fund])
            s.flush()
            s.add(m.Movement(account_id=funds.id, instrument_id=fund.id, type=MovementType.BUY,
                             trade_date=TODAY - timedelta(days=40), units=Decimal(3),
                             amount=Decimal("-7919.31"), currency="EUR",
                             origin=m.MovementOrigin.MANUAL, description=name))  # fmt: skip
            s.add(m.Price(instrument_id=fund.id, on_date=TODAY - timedelta(days=1),
                          price=Decimal("2000.5"), currency="EUR", source="manual"))  # fmt: skip
            category = m.Category(kind=m.CategoryKindEnum.EXPENSE, name=f"{name}{i}"[:60])
            s.add(category)
            s.flush()
            for back in (1, 2, 3):
                s.add(m.Movement(account_id=savings.id, type=MovementType.WITHDRAWAL,
                                 trade_date=add_months(month_start(TODAY), -back).replace(day=5),
                                 seq=10 * back + i, amount=Decimal("-12.50"), currency="EUR",
                                 origin=m.MovementOrigin.MANUAL, description=name,
                                 counterparty=name, category_id=category.id,
                                 category_source=m.CategorySource.MANUAL))  # fmt: skip
        opening = m.Movement(account_id=savings.id, type=MovementType.WITHDRAWAL,
                             trade_date=date(TODAY.year, 1, 1), amount=Decimal("-500"),
                             currency="EUR", origin=m.MovementOrigin.MANUAL)  # fmt: skip
        closing = m.Movement(account_id=savings.id, type=MovementType.CONTRIBUTION,
                             trade_date=date(TODAY.year, 1, 20), amount=Decimal("510"),
                             currency="EUR", origin=m.MovementOrigin.MANUAL)  # fmt: skip
        s.add_all([opening, closing])
        s.flush()
        s.add(m.Deposit(account_id=savings.id, open_movement_id=opening.id,
                        close_movement_id=closing.id, currency="EUR", principal=Decimal(500),
                        opened_on=opening.trade_date,
                        matures_on=date(TODAY.year, 1, 20), created_by="1"))  # fmt: skip
        given = m.Movement(account_id=savings.id, type=MovementType.CONTRIBUTION,
                           trade_date=TODAY - timedelta(days=9), amount=Decimal(300),
                           currency="EUR", origin=m.MovementOrigin.MANUAL,
                           description=HOSTILE[0])  # fmt: skip
        s.add_all([given, m.Advance(id=1, name=HOSTILE[0], entity=HOSTILE[1], currency="EUR")])
        s.flush()
        s.add(m.AdvanceItem(movement_id=given.id, advance_id=1, own_amount=Decimal(0)))
    first = month_start(TODAY)
    loan = h.call(
        "admin",
        "POST",
        "/loans",
        headers=JSON,
        json_body={
            "name": f"={MARK} loan",
            "purpose": "personal",
            "currency": "EUR",
            "principal": "12000",
            "signed_on": str(add_months(first, -2)),
            "first_payment_on": str(add_months(first, -1)),
            "n_payments": 24,
            "frequency": "monthly",
            "system": "french",
            "rate_type": "fixed",
            "initial_rate_pct": "3",
        },
    )
    assert loan.status_code == 201, loan.text
    own = {"name": f"={MARK} portfolio"}
    r = h.call("admin", "POST", "/portfolios", headers=JSON, json_body=own)
    assert r.status_code == 200, r.text


def _build(tmp: Any, mode: Mode) -> Harness:
    h = build_harness(tmp, mode)
    _seed(h)
    return h


@pytest.fixture(scope="module")
def books(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[Mode, Harness]]:
    out = {mode: _build(tmp_path_factory.mktemp(f"audit-{mode.value}"), mode) for mode in MODES}
    yield out
    for h in out.values():
        h.services.engine.dispose()


def _snapshot(h: Harness) -> dict[str, list[tuple[Any, ...]]]:
    """Every table but the audit log (denials and reads may be noted there), without the times
    that any request of a live session renews once a minute (seen on slow machines)."""
    renewed = ("last_seen_at", "idle_expires_at")
    out: dict[str, list[tuple[Any, ...]]] = {}
    with h.services.factory() as s:
        for table in m.Base.metadata.sorted_tables:
            if table.name == "audit_log":
                continue
            columns = [c for c in table.columns if c.name not in renewed]
            out[table.name] = sorted((tuple(r) for r in s.execute(select(*columns))), key=repr)
    return out


def _real(h: Harness, d: RouteDef) -> str:
    """The path with ids that exist (the first row of each seeded table)."""
    values = {**FILL, "month": f"{LAST:%Y-%m}", "scope_kind": "account", "ref": "1"}
    if "{public_id}" in d.path and h.mode is Mode.STANDALONE:
        values["public_id"] = h.csrf_identity["admin"]  # somebody else's session

    def fill(match: re.Match[str]) -> str:
        name, _, kind = match.group(1).partition(":")
        return "1" if kind == "int" else values.get(name, "x")

    return re.sub(r"\{([^}]+)\}", fill, d.path)


def _export_url(path: str, fmt: str, **extra: Any) -> str:
    """A working URL of a GET export (ids are 1; `/reports/export` needs the report)."""
    query: dict[str, Any] = {"format": fmt}
    if path == "/reports/export":
        query.update(report="breakdown", period="month", ref=f"{LAST:%Y-%m}")
    query.update(extra)
    return path.replace("{id:int}", "1") + "?" + urlencode(query)


def _exports(h: Harness, fmt: str) -> list[str]:
    """Every GET export, and every report of `/reports/export`."""
    with h.services.factory() as s:
        category = s.scalar(select(m.Category.id).where(m.Category.name.like(f"%{MARK}%")).limit(1))
    assert category is not None
    urls = [_export_url(p, fmt) for p in GET_EXPORTS if p != "/reports/export"]
    for report in EXPORT_REPORTS:
        extra = {"category_id": category} if report == "category" else {}
        urls.append(_export_url("/reports/export", fmt, report=report, **extra))
    return urls


# ------------------------------------------------------------------ 1. authorisation matrix


def test_the_low_level_unsafe_routes_are_the_known_ones() -> None:
    below_admin = {_key(d) for d in UNSAFE if not _above(d, Role.VIEWER)}
    assert below_admin == SELF_SERVICE | PUBLIC_UNSAFE | VIEWER_PREVIEWS
    # signing in and out change no figure either; the whole `writes=False` list is in test_ingress
    assert {_key(d) for d in ROUTES if not d.writes and not _above(d, Role.VIEWER)} == (
        VIEWER_PREVIEWS | SELF_SERVICE | {("POST", "/login")}
    )
    public = {_key(d) for d in ROUTES if d.access.role is None}
    assert public == PUBLIC_UNSAFE | {
        ("GET", "/setup"),
        ("GET", "/login"),
        ("GET", "/healthz"),
        ("GET", "/static/{path:path}"),
    }
    guest = {d.path for d in ROUTES if d.method == "GET" and d.access.role is Role.GUEST}
    assert guest == {"/", "/reauth", "/me/password", "/me/sessions"}


def test_the_export_routes_are_viewer_or_admin() -> None:
    assert {
        "/movements/export",
        "/instruments/export",
        "/deposits/export",
        "/interest/export",
        "/loans/{id:int}/schedule/export",
        "/reports/export",
    } <= set(GET_EXPORTS)
    for d in ROUTES:
        if "export" in d.path:
            assert _above(d, Role.GUEST), d.path


@pytest.mark.parametrize(
    ("mode", "definition"), _cases([d for d in ROUTES if d.method == "GET"]), ids=_route_id
)
def test_a_guest_reads_no_data(
    mode: Mode, definition: RouteDef, books: dict[Mode, Harness]
) -> None:
    h = books[mode]
    path = _real(h, definition)
    if definition.path.endswith("/export"):
        path = _export_url(definition.path, "csv")
    for accept in ({"Accept": "application/json"}, {"Accept": "text/html"}, {"HX-Request": "true"}):
        r = h.call("guest", "GET", path, headers=accept)
        assert r.status_code < 500
        assert MARK.encode() not in r.content, (definition.path, accept)
        for amount in (b"7919.31", b"7.919,31", b"7,919.31"):  # 7919 alone is in some tokens
            assert amount not in r.content, (definition.path, accept)
        if _above(definition, Role.GUEST):
            assert r.status_code == 403, (definition.path, accept)
            if accept == {"Accept": "application/json"}:  # a browser gets the 403 page
                assert r.content == FORBIDDEN_BODY, definition.path


def _attempt(h: Harness, who: str, d: RouteDef) -> Any:
    """An unsafe request with everything right but the level: CSRF, confirmation, real ids."""
    return h.call(who, d.method, _real(h, d), json_body={"confirmation": "confirmar"}, headers=JSON)


@pytest.mark.parametrize(
    ("mode", "definition"),
    _cases([d for d in UNSAFE if _key(d) != ("POST", "/logout")]),
    ids=_route_id,
)
def test_no_unsafe_method_succeeds_for_a_guest(
    mode: Mode, definition: RouteDef, books: dict[Mode, Harness]
) -> None:
    h = books[mode]
    before = _snapshot(h)
    r = _attempt(h, "guest", definition)
    assert 400 <= r.status_code < 500, (definition.path, r.status_code, r.text[:200])
    if _above(definition, Role.GUEST):
        assert r.status_code == 403 and r.content == FORBIDDEN_BODY, definition.path
    assert _snapshot(h) == before, definition.path


@pytest.mark.parametrize(
    ("mode", "definition"),
    _cases([d for d in ROUTES if _above(d, Role.VIEWER) or (d in UNSAFE and d.access.role)]),
    ids=_route_id,
)
def test_a_viewer_changes_nothing_and_reaches_no_admin_route(
    mode: Mode, definition: RouteDef, books: dict[Mode, Harness]
) -> None:
    h = books[mode]
    if _key(definition) == ("POST", "/logout"):
        pytest.skip("closing its own session is allowed; tests/api/test_standalone.py")
    before = _snapshot(h)
    if definition.method == "GET":
        r = h.call("viewer", "GET", _real(h, definition), headers=JSON)
    else:
        r = _attempt(h, "viewer", definition)
    if _above(definition, Role.VIEWER):
        assert r.status_code == 403 and r.content == FORBIDDEN_BODY, definition.path
    else:  # previews (they write nothing) and the person's own session or password
        assert _key(definition) in SELF_SERVICE | VIEWER_PREVIEWS
        assert 400 <= r.status_code < 500, (definition.path, r.status_code)
    assert _snapshot(h) == before, definition.path


# ----------------------------------------------------------------------------- 2. CSRF


@pytest.mark.parametrize(("mode", "definition"), _cases(UNSAFE), ids=_route_id)
def test_every_unsafe_method_needs_its_csrf_token(
    mode: Mode, definition: RouteDef, books: dict[Mode, Harness]
) -> None:
    h = books[mode]
    who = "anon" if definition.access.role is None else "admin"
    if who == "anon" and mode is Mode.INGRESS:
        pytest.skip("public unsafe routes exist only in standalone mode")
    path = _real(h, definition)
    identity = h.csrf_identity.get(who, "anonymous")
    old = HmacCsrfTokens(
        h.services.secret, clock=lambda: datetime.now(UTC).timestamp() - CSRF_TTL_SECONDS - 60
    ).issue(identity)
    good = h.token(who)
    bad: list[dict[str, str]] = [
        {},
        {"X-CSRF-Token": ""},
        {"X-CSRF-Token": "1.deadbeef"},
        {"X-CSRF-Token": good[:-1] + ("0" if good[-1] != "0" else "1")},
        {"X-CSRF-Token": h.services.csrf.issue("somebody-else")},
        {"X-CSRF-Token": old},
        {"X-CSRF-Token": good, "Sec-Fetch-Site": "cross-site"},
        {"X-CSRF-Token": good, "Sec-Fetch-Site": "same-site"},
    ]
    before = _snapshot(h)
    for headers in bad:
        r = h.call(
            who,
            definition.method,
            path,
            json_body={"confirmation": "confirmar"},
            headers={**JSON, **headers},
            csrf=False,
        )
        assert r.status_code == 403 and r.content == FORBIDDEN_BODY, (definition.path, headers)
    assert _snapshot(h) == before, definition.path


# ----------------------------------------------------------------------------- 6. Ingress


@pytest.mark.parametrize(
    "definition", [d for d in ROUTES if d.exists_in(Mode.INGRESS)], ids=_route_id
)
def test_ingress_refuses_requests_without_the_proxy_identity(
    definition: RouteDef, books: dict[Mode, Harness]
) -> None:
    if definition.path == "/healthz":
        pytest.skip("health check: no data, answered to the proxy and loopback")
    h = books[Mode.INGRESS]
    path = concrete(definition.path)
    identity = ha_headers("admin")
    token = h.token("admin")
    proxy = h.clients["anon"]
    twice = [*identity.items(), ("X-Remote-User-Id", HA_IDS["viewer"])]
    attempts: list[tuple[TestClient, Any]] = [
        (proxy, {}),
        (proxy, {"X-Remote-User-Name": "alice"}),
        (proxy, {"X-Remote-User-Id": "not-an-id"}),
        (proxy, twice),
        (h.clients["direct"], identity),
    ]
    for peer in ("127.0.0.1", "172.30.32.1", "::ffff:172.30.32.2"):
        client = TestClient(h.app, client=(peer, PROXY[1]), raise_server_exceptions=False)
        attempts.append((client, identity))
    for client, headers in attempts:
        sent = [*(headers.items() if isinstance(headers, dict) else headers)]
        sent.append(("X-CSRF-Token", token))
        r = client.request(definition.method, path, headers=sent)
        assert r.status_code == 403 and r.content == b"", (definition.path, headers)


# ----------------------------------------------------------------------------- 3. headers


def _check_headers(r: Any, mode: Mode) -> None:
    where = (str(r.request.url), r.status_code)
    policy = r.headers["content-security-policy"]
    assert "unsafe-inline" not in policy and "unsafe-eval" not in policy, where
    directives = dict(p.strip().split(" ", 1) for p in policy.split(";") if " " in p.strip())
    assert directives["default-src"] == "'none'", where
    assert directives["object-src"] == "'none'" and directives["base-uri"] == "'none'", where
    assert directives["script-src"].startswith("'nonce-"), where
    ingress = mode is Mode.INGRESS
    assert directives["frame-ancestors"] == ("'self'" if ingress else "'none'"), where
    assert r.headers["x-frame-options"] == ("SAMEORIGIN" if ingress else "DENY"), where
    assert r.headers["x-content-type-options"] == "nosniff", where
    assert r.headers["referrer-policy"] == "no-referrer", where
    assert r.headers["cross-origin-resource-policy"] == "same-origin", where
    assert "server" not in r.headers, where


@pytest.mark.parametrize("mode", MODES, ids=_route_id)
def test_headers_of_pages_json_and_errors(mode: Mode, books: dict[Mode, Harness]) -> None:
    h = books[mode]
    page = h.call("admin", "GET", "/", headers={"Accept": "text/html"})
    data = h.call("admin", "GET", "/accounts", headers=JSON)
    errors = [
        h.call("guest", "GET", "/accounts", headers=JSON),  # 403 level
        h.call("admin", "GET", "/no-such-page", headers={"Accept": "text/html"}),  # 404
        h.call("admin", "GET", "/movements/export?format=exe", headers=JSON),  # validation
        h.call("admin", "POST", "/loans", json_body={}, headers=JSON, csrf=False),  # CSRF
    ]
    if mode is Mode.INGRESS:
        errors.append(h.clients["direct"].get("/"))  # refused by the gate
    else:
        errors.append(h.clients["anon"].get("/accounts", headers=JSON))  # 401
        errors.append(h.clients["anon"].get("/", headers={"Host": "evil.example"}))
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
    assert data.status_code == 200
    assert data.headers["content-disposition"] == 'attachment; filename="api.json"'
    for r in [page, data, *errors]:
        _check_headers(r, mode)
        assert r.headers["cache-control"] == "no-store", str(r.request.url)
    assert all(r.status_code >= 400 for r in errors), [r.status_code for r in errors]


@pytest.mark.parametrize("mode", MODES, ids=_route_id)
def test_headers_of_every_download(mode: Mode, books: dict[Mode, Harness]) -> None:
    h = books[mode]
    downloads = [h.call("admin", "GET", url) for url in _exports(h, "csv")]
    for path in ("/export/data", "/export/profiles"):
        system._last_export[0] = 0.0  # its rate limit
        downloads.append(
            h.call("admin", "POST", path, json_body={"confirmation": "confirmar"}, headers=JSON)
        )
    for r in downloads:
        assert r.status_code in (200, 403), (str(r.request.url), r.text[:200])
        _check_headers(r, mode)
        assert r.headers["cache-control"] == "no-store", str(r.request.url)
    # In standalone mode the two full exports ask for re-authentication (just logged in: fine).
    assert [r.status_code for r in downloads] == [200] * len(downloads)


# ----------------------------------------------------------------------------- 5. file names


_DISPOSITION = re.compile(r'attachment; filename="[A-Za-z0-9][A-Za-z0-9._-]*"\Z')


@pytest.mark.parametrize("locale", ["es", "en"])
def test_download_file_names_are_safe(locale: str, books: dict[Mode, Harness]) -> None:
    h = books[Mode.STANDALONE]
    _set_locale(h, locale)
    answers = [h.call("admin", "GET", url) for fmt in FORMATS for url in _exports(h, fmt)]
    for path in ("/export/data", "/export/profiles"):
        system._last_export[0] = 0.0  # its rate limit
        answers.append(h.call("admin", "POST", path, json_body={}, headers=JSON))
    for r in answers:
        assert r.status_code == 200, (str(r.request.url), r.text[:200])
        assert _DISPOSITION.match(r.headers["content-disposition"]), r.headers[
            "content-disposition"
        ]
    _set_locale(h, "es")


@pytest.mark.parametrize("path", GET_EXPORTS)
def test_a_hostile_format_or_report_never_reaches_the_headers(
    path: str, books: dict[Mode, Harness]
) -> None:
    h = books[Mode.STANDALONE]
    hostile = ('csv"\r\nX-Evil: 1', "../csv", "csv;x=1", "html")
    urls = [_export_url(path, value) for value in hostile]
    if path == "/reports/export":
        urls += [_export_url(path, "csv", report=value) for value in hostile]
    for url in urls:
        r = h.call("admin", "GET", url, headers=JSON)
        assert 400 <= r.status_code < 500, (url, r.status_code)
        assert "x-evil" not in r.headers
        assert r.headers.get("content-disposition", "") in ("", 'attachment; filename="api.json"')


# ----------------------------------------------------------------------------- 4. formulas


def _set_locale(h: Harness, locale: str) -> None:
    with h.services.factory.begin() as s:
        for user in s.scalars(select(m.AppUser)):
            user.locale = m.Locale(locale)


_NUMBER = {"es": re.compile(r"-?\d+(,\d+)?\Z"), "en": re.compile(r"-?\d+(\.\d+)?\Z")}


def _assert_no_formula(content: bytes, fmt: str, locale: str, where: str) -> str:
    """Every text of the file is inert; returns all the text for the caller's checks."""
    texts: list[str] = []
    if fmt == "csv":
        rows = csv.reader(
            io.StringIO(content.decode("utf-8-sig"), newline=""),
            delimiter=";" if locale == "es" else ",",
        )
        for row in rows:
            for cell in row:
                texts.append(cell)
                if not _NUMBER[locale].match(cell):
                    assert not cell.startswith(PREFIXES), (where, cell)
                    assert not cell.lstrip().startswith(PREFIXES), (where, cell)
        return "\n".join(texts)
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        names = [n for n in archive.namelist() if n.endswith((".xml", ".rels"))]
        assert not [n for n in archive.namelist() if "externalLink" in n or "vba" in n.lower()]
        for name in names:
            root = ElementTree.fromstring(archive.read(name))
            for node in root.iter():
                tag = node.tag.rsplit("}", 1)[-1]
                assert tag not in ("f", "definedName", "script", "a", "hyperlink"), (where, tag)
                assert not [k for k in node.attrib if k.endswith("}formula")], (where, tag)
                if (tag == "t" and name.startswith("xl/")) or (
                    tag == "table-cell" and node.get(_VALUE_TYPE) == "string"
                ):
                    text = "".join(node.itertext())
                    texts.append(text)
                    assert not text.startswith(PREFIXES), (where, text)
                    assert not text.lstrip().startswith(PREFIXES), (where, text)
    return "\n".join(texts)


_VALUE_TYPE = "{urn:oasis:names:tc:opendocument:xmlns:office:1.0}value-type"


@pytest.mark.parametrize("locale", ["es", "en"])
@pytest.mark.parametrize("fmt", FORMATS)
def test_no_export_carries_a_formula(fmt: str, locale: str, books: dict[Mode, Harness]) -> None:
    h = books[Mode.STANDALONE]
    _set_locale(h, locale)
    for url in _exports(h, fmt):
        r = h.call("admin", "GET", url)
        assert r.status_code == 200, (url, r.text[:200])
        text = _assert_no_formula(bytes(r.content), fmt, locale, url)
        seeded = (
            "/movements/",
            "/instruments/",
            "/deposits/",
            "/interest/",
            "/loans/",
            "/advances/",
        )
        if url.startswith(seeded) or "report=breakdown" in url:
            assert MARK in text, url  # the checks are not vacuous
        if url.startswith(("/movements/", "/instruments/")):
            # the hostile texts are really in the file, so the check above is not vacuous
            for hostile in ("=", "+", "-", "@"):
                assert f"'{hostile}{MARK}" in text, (url, hostile)
            for control in ("\t", "\r", "\n"):
                assert f"'{control}={MARK}" in text, (url, control)
    _set_locale(h, "es")


@pytest.mark.parametrize("locale", ["es", "en"])
def test_the_full_export_carries_no_formula(locale: str, books: dict[Mode, Harness]) -> None:
    h = books[Mode.STANDALONE]
    system._last_export[0] = 0.0  # its rate limit
    r = h.call("admin", "POST", "/export/data", json_body={}, headers=JSON)
    assert r.status_code == 200
    with zipfile.ZipFile(io.BytesIO(r.content)) as archive:
        for name in archive.namelist():
            if name.endswith(".csv"):
                _assert_no_formula(archive.read(name), "csv", "en", name)


HIDING = ("\x01=", "\x0b=", "\ufffe=", "\uffff=", "\ud800=", " \x01 =")


@pytest.mark.parametrize("start", HIDING, ids=repr)
@pytest.mark.parametrize("fmt", FORMATS)
def test_a_dropped_character_does_not_uncover_a_formula(fmt: str, start: str) -> None:
    table = ReportTable([start + MARK], [[start + MARK]])
    content, _media = export_table("t", table, fmt, locale="es")
    assert f"={MARK}" in _assert_no_formula(content, fmt, "es", fmt)


@settings(max_examples=150, deadline=None)
@given(
    text=st.text(st.sampled_from("=+-@\t\r\n \x00\x01\x0b\x1c\ufffe\uffff\ud800a'"), max_size=8)
    | st.text(max_size=20),
    fmt=st.sampled_from(("xlsx", "ods")),
)
def test_no_text_starts_like_a_formula(text: str, fmt: Literal["xlsx", "ods"]) -> None:
    content, _media = export_table("t", ReportTable(["h"], [[text]]), fmt, locale="es")
    _assert_no_formula(content, fmt, "es", repr(text))


@pytest.mark.parametrize("rows", [0, 1, CHUNK_ROWS, 2 * CHUNK_ROWS + 1])
def test_the_chunked_writers_keep_every_row(rows: int) -> None:
    data: list[list[str | Decimal | date]] = [["a<b", Decimal("1.50"), date(2026, 1, 2)]] * rows
    for write, entry, row_tag, last in (
        (write_xlsx, "xl/worksheets/sheet1.xml", "row", "worksheet"),
        (write_ods, "content.xml", "table-row", "document-content"),
    ):
        with zipfile.ZipFile(io.BytesIO(write(["A", "B", "C"], data))) as archive:
            assert archive.testzip() is None
            assert archive.getinfo(entry).compress_type == zipfile.ZIP_DEFLATED
            root = ElementTree.fromstring(archive.read(entry))
        assert root.tag.endswith(last)
        assert len([n for n in root.iter() if n.tag.rsplit("}", 1)[-1] == row_tag]) == rows + 1


@pytest.mark.parametrize("write", [write_xlsx, write_ods])
def test_the_writers_do_not_build_the_whole_sheet_in_memory(write: Any) -> None:
    data = [[f"row {i} text", Decimal(i), date(2026, 1, 2)] * 5 for i in range(20_000)]
    tracemalloc.start()
    try:
        write(["h"] * 15, data)
        _now, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak < 20 * 2**20, peak


@pytest.mark.parametrize("mode", MODES, ids=_route_id)
def test_names_refuse_control_characters(mode: Mode, books: dict[Mode, Harness]) -> None:
    h = books[mode]
    before = _snapshot(h)
    bodies = [
        ("/institutions", {"name": "\x01=X"}),
        ("/institutions", {"name": "Fine", "notes": "a\u202eb"}),
        ("/institutions/1", {"name": "a\ufffeb"}),
        ("/holders", {"display_name": "a\tb"}),
        ("/accounts/1", {"name": "\u2066=X"}),
        ("/instruments/1", {"name": "a\nb"}),
        *(("/institutions", {"name": f"Bank{c}x"}) for c in UNSEEN),
        ("/institutions", {"name": "\u0301\u0302"}),  # nothing but combining marks
    ]
    for path, body in bodies:
        r = h.call("admin", "POST", path, json_body=body, headers=JSON)
        assert r.status_code == 400 and r.json()["error"] == "E_TEXT_CHARS", (path, r.text)
    assert _snapshot(h) == before
    ok = h.call(
        "admin",
        "POST",
        "/institutions",
        json_body={"name": f"Bank {mode.value}", "notes": "one\n\ttwo"},
        headers=JSON,
    )
    assert ok.status_code == 201, ok.text


UNSEEN = ("\u200b", "\ufeff", "\u00ad", "\U000e0041", "\ue000", "\u0378", "\u2028",
          "\u034f", "\ufe0f", "\U000e0100", "\u115f", "\u2800")  # fmt: skip


@pytest.mark.parametrize("name", [*(f"a{c}b" for c in UNSEEN), "\u0301", "\x01=X"], ids=repr)
def test_the_institution_of_a_pp_mapping_has_the_same_rule(
    name: str, books: dict[Mode, Harness]
) -> None:
    body = {"pp_accounts": {"k": {"new_institution": name, "account_type": "savings"}}}
    h = books[Mode.STANDALONE]
    r = h.call("admin", "POST", "/import/999999/confirm", json_body=body, headers=JSON)
    assert r.status_code == 400 and r.json()["error"] == "E_TEXT_CHARS", r.text


@settings(max_examples=200, deadline=None)
@given(
    prefix=st.text(
        st.sampled_from(
            "\u200b\ufeff\u00ad\u2060\u200d\U000e0041 \u00a0\u2003\u3000\u202e"
            "\u034f\ufe0f\U000e0100\u115f\u1160\u3164\uffa0\u2800"
        ),
        max_size=6,
    ),
    start=st.sampled_from("=+-@\uff1d\uff0b\uff0d\uff20\ufe62\ufe63\ufe66\ufe6b"),
)
def test_invisible_characters_do_not_hide_a_formula(prefix: str, start: str) -> None:
    assert protect(f"{prefix}{start}x").startswith("'")


def test_a_movement_text_loses_noncharacters() -> None:
    cleaned = clean_text("\ufffe=X\uffff\ufdd0", 80)
    assert cleaned is not None and cleaned.text == "=X"


# ----------------------------------------------------------------------------- H-3 export gate


def test_a_user_holds_one_slot_and_never_starves_another(
    books: dict[Mode, Harness], monkeypatch: pytest.MonkeyPatch
) -> None:
    h = books[Mode.STANDALONE]
    inside, release = threading.Event(), threading.Event()
    real = movements.export_table
    now = [1000.0]
    monkeypatch.setattr(EXPORT_GATE, "cooldown", 3.0)
    monkeypatch.setattr(EXPORT_GATE, "_clock", lambda: now[0])
    monkeypatch.setattr(EXPORT_GATE, "_sleep", lambda _seconds: None)  # time does not pass
    monkeypatch.setattr(EXPORT_GATE, "_ended", {})  # ends timed with the real clock

    def slow(*args: Any, **kwargs: Any) -> Any:
        inside.set()
        assert release.wait(20)
        return real(*args, **kwargs)

    monkeypatch.setattr(movements, "export_table", slow)
    first: list[Any] = []
    thread = threading.Thread(
        target=lambda: first.append(h.call("viewer", "GET", "/movements/export"))
    )
    thread.start()
    try:
        assert inside.wait(20)
        for url in _exports(h, "csv"):  # the same user, any export
            r = h.call("viewer", "GET", url, headers=JSON)
            assert r.status_code == 429 and r.json()["error"] == "E_EXPORT_BUSY", (url, r.text)
            assert r.headers["retry-after"] == "5"
        assert h.call("admin", "GET", "/deposits/export").status_code == 200
        # both slots busy: a third export waits
        assert EXPORT_GATE.enter("test:second")
        now[0] += 10
        assert h.call("admin", "GET", "/deposits/export", headers=JSON).status_code == 429
        EXPORT_GATE.leave("test:second")
    finally:
        release.set()
        thread.join(30)
    assert first[0].status_code == 200
    monkeypatch.setattr(movements, "export_table", real)
    slept: list[float] = []

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        now[0] += seconds

    monkeypatch.setattr(EXPORT_GATE, "_sleep", sleep)
    now[0] += 0.2
    assert h.call("viewer", "GET", "/deposits/export").status_code == 200  # waited, not refused
    assert len(slept) == 1 and 0 < slept[0] <= 3.0


def test_the_gate_is_released_after_a_failed_export(books: dict[Mode, Harness]) -> None:
    h = books[Mode.STANDALONE]
    bad = h.call("admin", "GET", "/loans/999999/schedule/export", headers=JSON)
    assert bad.status_code == 404
    assert h.call("admin", "GET", "/movements/export").status_code == 200


# ----------------------------------------------------------------------------- H-2 origin


@pytest.mark.parametrize(
    ("headers", "allowed"),
    [
        ({"Origin": "https://localhost"}, True),
        ({"Origin": "https://evil.example"}, False),
        ({"Origin": "http://localhost"}, False),
        ({"Origin": "null"}, False),
        ({}, False),
        ({"Origin": "https://evil.example", "Sec-Fetch-Site": "same-origin"}, True),
    ],
)
def test_without_fetch_metadata_a_write_needs_its_own_origin(
    headers: dict[str, str], allowed: bool, books: dict[Mode, Harness]
) -> None:
    h = books[Mode.STANDALONE]
    client = TestClient(  # no default Origin
        h.app, base_url="https://localhost", client=("127.0.0.1", 9), raise_server_exceptions=False
    )
    token = {"X-CSRF-Token": h.services.csrf.issue("anonymous"), **JSON}
    for path in ("/login", "/setup"):
        r = client.post(path, json={}, headers={**token, **headers})
        assert (r.content != FORBIDDEN_BODY) is allowed, (path, headers, r.status_code)


@pytest.mark.parametrize(
    ("host", "origin", "allowed"),
    [
        ("localhost:443", "https://localhost", True),
        ("localhost", "https://localhost:443", True),
        ("LocalHost", "https://localhost", True),
        ("[::1]:8443", "https://[::1]:8443", True),
        ("localhost", "https://localhost:8443", False),
        ("localhost:8443", "https://localhost", False),
        ("localhost", "https://localhost.evil.example", False),
        ("localhost", "https://user@localhost", False),
        ("localhost", "https://localhost/", False),
        ("localhost", "https://localhost:x", False),
        ("localhost", "https://[", False),
        ("localhost", "localhost", False),
    ],
)
def test_the_origin_is_compared_by_scheme_host_and_port(
    host: str, origin: str, allowed: bool, books: dict[Mode, Harness]
) -> None:
    h = books[Mode.STANDALONE]
    client = TestClient(
        h.app, base_url="https://localhost", client=("127.0.0.1", 9), raise_server_exceptions=False
    )
    token = h.services.csrf.issue("anonymous")
    headers = {"X-CSRF-Token": token, "Host": host, "Origin": origin, **JSON}
    r = client.post("/login", json={}, headers=headers)
    assert (r.content != FORBIDDEN_BODY) is allowed, (host, origin, r.status_code)


# ----------------------------------------------------------------------------- E-1 other sites


def _foreign(site: str, mode: str, dest: str, accept: str = "text/html") -> dict[str, str]:
    return {
        "Sec-Fetch-Site": site,
        "Sec-Fetch-Mode": mode,
        "Sec-Fetch-Dest": dest,
        "Accept": accept,
    }


@pytest.mark.parametrize("site", ["cross-site", "same-site"])
@pytest.mark.parametrize("mode", MODES, ids=_route_id)
def test_another_site_reads_nothing(mode: Mode, site: str, books: dict[Mode, Harness]) -> None:
    h = books[mode]
    visit = _foreign(site, "navigate", "document")
    paths = [_export_url(p, "ods") for p in GET_EXPORTS]
    paths += ["/charts/household/series.json", "/export"]
    for path in paths:
        for headers in (_foreign(site, "no-cors", "image"), visit):
            r = h.call("admin", "GET", path, headers=headers)
            assert r.status_code == 403 and r.content == b"", (path, headers)
    for headers in (
        _foreign(site, "no-cors", "image"),
        _foreign(site, "navigate", "iframe"),
        _foreign(site, "cors", "empty", "application/json"),
        _foreign(site, "navigate", "document", "application/json"),
    ):
        assert h.call("admin", "GET", "/movements", headers=headers).status_code == 403, headers
    assert h.call("admin", "GET", "/", headers=visit).status_code == 200  # a link to Caudal
    for own in ("same-origin", "none"):
        r = h.call("admin", "GET", "/movements/export", headers={"Sec-Fetch-Site": own})
        assert r.status_code == 200, own


# ----------------------------------------------------------------------------- E-2


def test_the_portfolio_export_answers_a_calculation_error(
    books: dict[Mode, Harness], monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_args: Any) -> Any:
        raise CalcError(1, 1, TODAY, 1)

    monkeypatch.setattr(instruments, "_portfolio_groups", boom)
    r = books[Mode.STANDALONE].call("admin", "GET", "/instruments/export", headers=JSON)
    assert r.status_code == 409 and r.json()["error"] == "E_CALC", r.text


def test_the_portfolio_export_refuses_a_missing_exchange_rate(tmp_path: Path) -> None:
    h = _build(tmp_path / "data", Mode.STANDALONE)
    with h.services.factory.begin() as s:
        account = m.Account(institution_id=1, name="Dollars", type=m.AccountType.FUND_ACCOUNT,
                            currency="USD", cash_tracking=False,
                            counts_as_liquidity=False)  # fmt: skip
        fund = m.Instrument(other_code="QZ-USD", name="Dollar fund", kind="fund",
                            asset_class="equity", currency="USD")  # fmt: skip
        s.add_all([account, fund])
        s.flush()
        s.add(m.Movement(account_id=account.id, instrument_id=fund.id, type=MovementType.BUY,
                         trade_date=TODAY - timedelta(days=9), units=Decimal(1),
                         amount=Decimal(-10), currency="USD",
                         origin=m.MovementOrigin.MANUAL))  # fmt: skip
    r = h.call("admin", "GET", "/instruments/export", headers=JSON)
    assert r.status_code == 409 and r.json()["error"] == "E_FX_MISSING", r.text
    h.services.engine.dispose()


# ----------------------------------------------------------------------------- H-4


def test_secrets_leave_the_environment_at_startup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SUPERVISOR_TOKEN", "sentinel-token")
    monkeypatch.setenv("SOME_API_KEY", "sentinel-key")
    h = build_harness(tmp_path / "data", Mode.INGRESS)
    assert not [name for name in os.environ if is_sensitive_env(name)]
    assert h.services.mqtt is not None
    seen: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["authorization"])
        return httpx.Response(503)

    client = h.services.mqtt._credentials.__self__  # type: ignore[union-attr]
    client._transport = httpx.MockTransport(answer)
    client.mqtt_credentials()
    assert seen == ["Bearer sentinel-token"]
    h.services.engine.dispose()


# ----------------------------------------------------------------------------- H-1


def _ha(h: Harness, user: str, name: str) -> Callable[[str], int]:
    """The status of a GET by the Home Assistant user `user`, who presents `name` (UTF-8)."""
    client = TestClient(h.app, client=PROXY, raise_server_exceptions=False)
    headers: Any = {
        "X-Remote-User-Id": user * 32,
        "X-Remote-User-Name": name.encode("utf-8"),
        **JSON,
    }
    return lambda path: client.get(path, headers=headers).status_code


def _conflicts(h: Harness) -> int:
    with h.services.factory() as s:
        return len(
            list(
                s.scalars(select(m.AuditLog).where(m.AuditLog.action == "role.admin_name_conflict"))
            )
        )


def _fresh_ingress(tmp: Path) -> Harness:
    config = AppConfig(
        mode=Mode.INGRESS, data_dir=tmp, addon_options=AddonOptions(admins=("alice",))
    )
    app = create_app(config, hasher=fast_hasher())
    return Harness(Mode.INGRESS, app, app.state.services)


WIDE = "\uff41\uff4c\uff49\uff43\uff45"  # «alice» in full-width letters


def _lookalikes(name: str) -> dict[str, str]:
    """Other Home Assistant usernames that look like `name` (which holds an accent or not)."""
    head, tail = name[:2], name[2:]
    out = {
        "zwsp": f"{head}\u200b{tail}",
        "soft-hyphen": f"{head}\u00ad{tail}",
        "zwj": f"{head}\u200d{tail}",
        "bom": f"{name}\ufeff",
        "tag": f"{name}\U000e0041",
        "full-width": "".join(chr(ord(c) + 0xFEE0) if "a" <= c <= "z" else c for c in name),
        "cgj": f"{head}\u034f{tail}",
        "variation-selector": f"{name}\ufe0f",
        "supplement-selector": f"{name}\U000e0100",
        "hangul-filler": f"{head}\u115f{tail}",
        "braille-blank": f"{name}\u2800",
        # outside Default_Ignorable, yet blank or easy to miss (H4-3)
        "khitan-filler": f"{name}\U00016fe4",
        "null-notehead": f"{name}\U0001d159",
        "signwriting-fill": f"{name}\U0001da9b",
        "ogham-space": f"{head}\u1680{tail}",
        "emoji": f"{name}\U0001f600",
        # padding that pushes the name out of the shortened text shown (H4-1)
        "padded-zwsp": "\u200b" * 10 + name,
        "padded-tag": "\U000e0041" * 6 + name,
    }
    if unicodedata.normalize("NFD", name) != name:
        out["nfd"] = unicodedata.normalize("NFD", name)
    return out


LOOKALIKES = [(who, kind) for who in ("alice", "jos\u00e9") for kind in _lookalikes(who)]


def _flags(h: Harness) -> dict[str, bool]:
    """`name_conflict` of each user in the list of `/ha-users`."""
    assert h.services.ha_roles is not None
    listed = h.services.ha_roles.list_users(Actor("system", None, Role.ADMIN))
    with h.services.factory() as s:
        ids = dict(s.execute(select(m.HaUser.id, m.HaUser.ha_user_id)).tuples().all())
    return {ids[u.id]: u.name_conflict for u in listed}


def _ingress_with_admin(tmp: Path, admin: str) -> Harness:
    config = AppConfig(mode=Mode.INGRESS, data_dir=tmp, addon_options=AddonOptions(admins=(admin,)))
    app = create_app(config, hasher=fast_hasher())
    return Harness(Mode.INGRESS, app, app.state.services)


@pytest.mark.parametrize(("name", "kind"), LOOKALIKES)
def test_a_lookalike_never_binds_the_option_admin(name: str, kind: str, tmp_path: Path) -> None:
    h = _ingress_with_admin(tmp_path / "data", name)
    lookalike = _ha(h, "e", _lookalikes(name)[kind])
    assert lookalike("/audit") == 403
    assert _conflicts(h) == 1
    with h.services.factory() as s:
        stored = s.scalar(select(m.HaUser.ha_username).where(m.HaUser.ha_user_id == "e" * 32))
    assert stored != name  # the list does not show it as the name it imitates
    with h.services.factory() as s:
        row = s.scalar(select(m.HaUser).where(m.HaUser.ha_user_id == "e" * 32))
        assert row is not None
        assert (row.plain, row.looks_like, row.assigned_role) == (False, name, Role.GUEST)
    assert _ha(h, "a", name.title())("/audit") == 200
    assert _flags(h) == {"e" * 32: True, "a" * 32: False}
    assert lookalike("/audit") == 403
    h.services.engine.dispose()


@pytest.mark.parametrize(("name", "kind"), LOOKALIKES)
def test_a_lookalike_never_uses_up_a_grant(name: str, kind: str, tmp_path: Path) -> None:
    h = _ingress_with_admin(tmp_path / "data", "root")
    assert _ha(h, "a", "root")("/audit") == 200
    assert h.services.ha_roles is not None
    by = Actor("system", None, Role.ADMIN)
    with pytest.raises(HaRoleError) as refused:
        h.services.ha_roles.grant(_lookalikes(name)[kind], by, "confirm")
    assert refused.value.code == "E_NAME_FORM"
    h.services.ha_roles.grant(name.title(), by, "confirm")
    assert _ha(h, "e", _lookalikes(name)[kind])("/accounts") == 403
    assert _conflicts(h) == 1
    assert _ha(h, "b", name)("/accounts") == 200
    h.services.engine.dispose()


@pytest.mark.parametrize("kind", [*_lookalikes("jos\u00e9")])
def test_an_option_name_that_is_not_plain_binds_nobody(kind: str, tmp_path: Path) -> None:
    """It stops the start only if dev14 refused it too (a control or format character)."""
    entry = _lookalikes("jos\u00e9")[kind]
    path = tmp_path / "options.json"
    path.write_text(json.dumps({"admins": [entry]}), "utf-8")
    folded = unicodedata.normalize("NFKC", entry).strip().casefold()
    if any(unicodedata.category(c)[0] == "C" for c in folded):
        with pytest.raises(ValueError, match="E_ADDON_OPTIONS"):
            load_addon_options(path)
    else:
        options = load_addon_options(path)
        assert options == AddonOptions(admins=(), refused=((1, folded),))


def test_rows_from_before_the_update_keep_their_warning(tmp_path: Path) -> None:
    """H5-1: no visit is needed after migration 0017."""
    h = _ingress_with_admin(tmp_path / "data", "alice")
    assert _ha(h, "a", "alice")("/audit") == 200
    imitator, plain = _ha(h, "e", "ali\u200bce"), _ha(h, "b", "Bob")
    assert imitator("/audit") == 403 and plain("/accounts") == 403
    config = alembic_config(h.services.engine)
    command.downgrade(config, "0016")
    command.upgrade(config, "head")
    assert _flags(h) == {"a" * 32: False, "e" * 32: True, "b" * 32: False}
    assert h.services.ha_roles is not None
    by = Actor("system", None, Role.ADMIN)
    with pytest.raises(HaRoleError) as seen:
        h.services.ha_roles.grant("BOB", by, "confirm")
    assert seen.value.code == "E_HA_USER_SEEN"
    h.services.engine.dispose()


@pytest.mark.parametrize("renamed", ["alice\u200b", "al\u200bice", "\uff41lice", "alice\U0001f600"])
def test_the_bound_admin_is_never_its_own_imitator(renamed: str, tmp_path: Path) -> None:
    h = _ingress_with_admin(tmp_path / "data", "alice")
    assert _ha(h, "a", "alice")("/audit") == 200
    assert _ha(h, "a", renamed)("/audit") == 200
    assert _flags(h) == {"a" * 32: False}
    assert _conflicts(h) == 0
    assert _ha(h, "e", renamed)("/audit") == 403  # the same text from another id is one
    assert _flags(h) == {"a" * 32: False, "e" * 32: True}
    h.services.engine.dispose()


def test_a_casefolded_dot_is_not_dropped(tmp_path: Path) -> None:
    """H5-2: «İİ» does not read as «ii», and an «İlker» admin still has imitators."""
    h = _ingress_with_admin(tmp_path / "ii", "ii")
    assert _ha(h, "a", "ii")("/audit") == 200
    assert _ha(h, "e", "\u0130\u0130")("/audit") == 403
    assert _flags(h) == {"a" * 32: False, "e" * 32: False} and _conflicts(h) == 0
    h.services.engine.dispose()
    h = _ingress_with_admin(tmp_path / "ilker", ha_name_key("\u0130lker"))
    assert _ha(h, "a", "\u0130lker")("/audit") == 200
    assert _ha(h, "e", "\u0130l\u200bker")("/audit") == 403
    assert _ha(h, "b", "ilker")("/audit") == 403
    assert _flags(h) == {"a" * 32: False, "e" * 32: True, "b" * 32: False}
    h.services.engine.dispose()


def _ingress_from_options(tmp: Path, *admins: str) -> Harness:
    path = tmp / "options.json"
    tmp.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"admins": admins}), "utf-8")
    options = load_addon_options(path)
    assert options is not None
    config = AppConfig(mode=Mode.INGRESS, data_dir=tmp / "data", addon_options=options)
    app = create_app(config, hasher=fast_hasher())
    return Harness(Mode.INGRESS, app, app.state.services)


@pytest.mark.parametrize(
    ("entry", "bound"),  # what dev14 accepted and the username it bound (NFKC + casefold)
    [
        ("Ana+Casa", "ana+casa"),
        ("\uff21na", "ana"),
        ("Jose\u0301", "jos\u00e9"),
        ("x\U0001f600", "x\U0001f600"),
    ],
)
def test_an_admin_bound_before_the_update_keeps_working(
    entry: str, bound: str, tmp_path: Path
) -> None:
    h = _ingress_from_options(tmp_path, entry)
    with h.services.factory.begin() as s:  # as dev14 left it
        s.add(m.HaUser(ha_user_id="a" * 32, ha_username=bound, bound_admin_name=bound,
                       first_seen_at="2026-01-01T00:00:00.000Z",
                       last_seen_at="2026-01-01T00:00:00.000Z"))  # fmt: skip
    admin = _ha(h, "a", bound)
    assert admin("/audit") == 200 and admin("/ha-users") == 200
    assert _ha(h, "e", "zed")("/audit") == 403
    assert h.services.ha_roles is not None
    by = Actor("system", None, Role.ADMIN)
    with h.services.factory() as s:
        pk = s.scalar(select(m.HaUser.id).where(m.HaUser.ha_user_id == "a" * 32))
    assert pk is not None
    with pytest.raises(HaRoleError) as fixed:
        h.services.ha_roles.assign(pk, Role.GUEST, by, "confirm")
    assert fixed.value.code == "E_ADMIN_FIXED"
    h.services.engine.dispose()


def test_a_refused_entry_binds_nobody_and_is_audited_without_the_name(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    h = _ingress_from_options(tmp_path, "root", "Ana+Casa")
    assert _ha(h, "e", "ana+casa")("/audit") == 403
    assert _ha(h, "a", "root")("/audit") == 200
    with h.services.factory() as s:
        assert (
            s.scalar(select(m.HaUser.bound_admin_name).where(m.HaUser.ha_user_id == "e" * 32))
            is None
        )
        rows = list(
            s.scalars(select(m.AuditLog).where(m.AuditLog.action == "role.admin_name_refused"))
        )
    assert [(r.detail, r.outcome.value) for r in rows] == [('{"entries":[2]}', "denied")]
    assert "ana" not in caplog.text.casefold()
    h.services.engine.dispose()


@settings(max_examples=500, deadline=None)
@given(
    st.text(max_size=8)
    | st.text(
        st.sampled_from("ab\u00e9 .-_@+|\u00a0\u1680\u200b\u3164\U00016fe4\U0001d159\U0001f600"),
        max_size=8,
    )
)
def test_a_plain_name_holds_only_allowed_characters(name: str) -> None:
    if not is_plain_name(name):
        return
    for char in name.strip():
        category = unicodedata.category(char)
        assert char == " " or category[0] == "L" or category in ("Nd", "Pc", "Pd", "Po")
        assert not is_invisible(char)


@pytest.mark.parametrize("name", ["Jos\u00e9 P\u00e9rez", "o'neil.a-b_c@example", "\u5c71\u7530 2"])
def test_ordinary_names_stay_plain(name: str) -> None:
    assert is_plain_name(name)


def test_the_length_limit_counts_the_stored_form(books: dict[Mode, Harness]) -> None:
    h = books[Mode.STANDALONE]
    long = "\ufb2c" * 80  # three code points each after NFC
    r = h.call("admin", "POST", "/institutions", json_body={"name": long}, headers=JSON)
    assert r.status_code == 400, r.text
    assert (r.json()["error"], r.json()["fields"]) == ("E_VALIDATION", ["name"])
    r = h.call(
        "admin", "POST", "/institutions/1", json_body={"notes": "\ufb2c" * 500}, headers=JSON
    )
    assert (r.status_code, r.json()["error"]) == (400, "E_VALIDATION")


@pytest.mark.parametrize("fmt", ["csv", "xlsx", "ods"])
def test_compatibility_forms_of_the_formula_signs_are_prefixed(
    fmt: Literal["csv", "xlsx", "ods"],
) -> None:
    signs = ("\uff1d1", "\ufe621", "\uff0d1", "\uff20A1", " \u200b\uff0b1")
    content, _ = export_table("movements", ReportTable(["a"], [[v] for v in signs]), fmt)
    if fmt == "csv":
        cells = [row[0] for row in csv.reader(io.StringIO(content.decode("utf-8-sig")))]
    else:
        with zipfile.ZipFile(io.BytesIO(content)) as book:
            part = "content.xml" if fmt == "ods" else "xl/worksheets/sheet1.xml"
            cells = [e.text or "" for e in ElementTree.fromstring(book.read(part)).iter()]
    for value in signs:
        assert f"'{value}" in cells and value not in cells


# ----------------------------------------------------------------------------- caches


def test_a_write_during_a_read_does_not_leave_a_stale_cashflow_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """N-1: the reader's snapshot starts, another request writes and runs its hooks, and only
    then is the calculator built."""
    h = _build(tmp_path / "data", Mode.STANDALONE)
    with h.services.factory() as s:
        account = s.scalar(select(m.Account.id).where(m.Account.type == m.AccountType.SAVINGS))
    assert account is not None
    actor = Actor("system", None, Role.ADMIN)
    h.services.data_changed()
    original = CashflowService._check_account
    fired: list[bool] = []

    def racing(session: Session, account_id: int | None) -> None:
        original(session, account_id)
        session.get(m.Account, account_id)
        if not fired:
            fired.append(True)
            with h.services.factory.begin() as other:
                other.add(m.Movement(account_id=account, type=MovementType.WITHDRAWAL,
                                     trade_date=LAST.replace(day=9), seq=99,
                                     amount=Decimal(-1000), currency="EUR",
                                     origin=m.MovementOrigin.MANUAL))  # fmt: skip
            h.services.data_changed()

    monkeypatch.setattr(CashflowService, "_check_account", staticmethod(racing))
    h.services.cashflow.month(LAST, actor, account_id=account)
    monkeypatch.setattr(CashflowService, "_check_account", staticmethod(original))
    cached = h.services.cashflow.month(LAST, actor).stats.expense
    assert cached == CashflowService(h.services.factory).month(LAST, actor).stats.expense
    assert cached >= 1000
    h.services.engine.dispose()


def test_the_summary_engine_sees_a_write_before_the_hooks_run(tmp_path: Path) -> None:
    h = _build(tmp_path / "data", Mode.STANDALONE)
    actor = Actor("system", None, Role.ADMIN)
    h.services.summary.engine(actor)  # may fill the daily values, which is a write
    before = h.services.summary.engine(actor)
    assert h.services.summary.engine(actor) is before
    with h.services.factory.begin() as s:
        s.add(m.Movement(account_id=1, type=MovementType.CONTRIBUTION, trade_date=TODAY,
                         seq=500, amount=Decimal(5), currency="EUR",
                         origin=m.MovementOrigin.MANUAL))  # fmt: skip
    after = h.services.summary.engine(actor)
    assert len(after.ledger.movements) == len(before.ledger.movements) + 1
    h.services.engine.dispose()


@pytest.mark.parametrize("accept", ["application/json", "text/html"])
def test_a_calculation_error_nobody_catches_is_a_409(
    accept: str, books: dict[Mode, Harness], monkeypatch: pytest.MonkeyPatch
) -> None:
    h = books[Mode.STANDALONE]

    def boom(*_args: Any) -> Any:
        raise NegativeUnits(1, 1, TODAY, 1)

    monkeypatch.setattr(h.services.summary, "engine", boom)
    r = h.call("admin", "GET", "/instruments", headers={"Accept": accept})
    assert r.status_code == 409, r.text
    if accept == "application/json":
        assert r.json()["error"] == "E_NEGATIVE_UNITS"
    else:
        assert "negativas" in r.text or "negative units" in r.text


def test_a_literal_backslash_in_a_name_is_not_an_escape(tmp_path: Path) -> None:
    h = _ingress_with_admin(tmp_path / "data", "alice")
    assert _ha(h, "a", "alice")("/audit") == 200
    assert _ha(h, "e", "alice\\u0041")("/audit") == 403
    assert _ha(h, "f", "alic\\u0065")("/audit") == 403  # would read «alice» if decoded as sent
    assert _ha(h, "d", "ali\u200bce")("/audit") == 403
    flags = _flags(h)
    assert flags == {"a" * 32: False, "e" * 32: False, "f" * 32: False, "d" * 32: True}
    assert _conflicts(h) == 1
    h.services.engine.dispose()


@pytest.mark.parametrize("path", ["/institutions", "/holders"])
def test_a_name_is_stored_in_nfc_and_its_decomposed_twin_is_a_conflict(
    path: str, tmp_path: Path
) -> None:
    h = build_harness(tmp_path / "data", Mode.STANDALONE)
    field = "name" if path == "/institutions" else "display_name"
    composed = "Banco Jos\u00e9"
    nfd = unicodedata.normalize("NFD", composed)
    first = h.call("admin", "POST", path, json_body={field: nfd}, headers=JSON)
    assert first.status_code == 201, first.text
    for name in (composed, nfd):
        again = h.call("admin", "POST", path, json_body={field: name}, headers=JSON)
        assert again.status_code == 409, (name, again.text)
        assert again.json()["error"] == "E_NAME_CONFLICT"
    model = m.Institution if path == "/institutions" else m.Holder
    with h.services.factory() as s:
        stored = [getattr(row, field) for row in s.scalars(select(model))]
    assert stored == [composed]
    h.services.engine.dispose()


@pytest.mark.parametrize("name", ["\u115f", "\u3164", "\u2800", "\u0301", "\u200b"], ids=repr)
def test_a_name_needs_something_to_see(name: str, books: dict[Mode, Harness]) -> None:
    h = books[Mode.STANDALONE]
    for path, body in (
        ("/institutions", {"name": name}),
        ("/holders", {"display_name": name}),
        ("/categories", {"name": name, "kind": "expense"}),
    ):
        r = h.call("admin", "POST", path, json_body=body, headers=JSON)
        assert r.status_code == 400 and r.json()["error"] == "E_TEXT_CHARS", (path, r.text)


@pytest.mark.parametrize("hint", ["\x00", "1\u202e2", "12\u200b", "123456789"], ids=repr)
def test_the_account_number_hint_is_a_short_plain_text(
    hint: str, books: dict[Mode, Harness]
) -> None:
    r = books[Mode.STANDALONE].call(
        "admin", "POST", "/accounts/1", json_body={"number_hint": hint}, headers=JSON
    )
    assert r.status_code == 400, r.text


def test_movement_texts_are_isolated_and_their_hidden_characters_marked(tmp_path: Path) -> None:
    h = build_harness(tmp_path / "data", Mode.STANDALONE)
    bank = h.call("admin", "POST", "/institutions", json_body={"name": "Bank"}, headers=JSON)
    account = h.call(
        "admin",
        "POST",
        "/accounts",
        json_body={
            "institution_id": bank.json()["id"],
            "name": "Savings",
            "type": "savings",
            "currency": "EUR",
            "cash_tracking": True,
        },
        headers=JSON,
    )
    with h.services.factory.begin() as s:
        s.add(m.Movement(account_id=account.json()["id"], type=MovementType.WITHDRAWAL,
                         trade_date=TODAY, amount=Decimal(-1), currency="EUR",
                         origin=m.MovementOrigin.MANUAL, description="Pay \u202eLIVE<b>\u202c end",
                         counterparty="Sh\u200bop"))  # fmt: skip
    for path in ("/movements", f"/accounts/{account.json()['id']}"):
        page = h.call("admin", "GET", path, headers={"Accept": "text/html"})
        assert page.status_code == 200
        shown = re.findall(r"<bdi>(.*?)</bdi>", page.text, re.S)
        marked = 'Pay <span class="bidi-char">U+202E</span>LIVE&lt;b&gt;'
        assert any(marked in text for text in shown), (path, shown)
        for text in shown:
            assert "\u202e" not in text and "\u200b" not in text
    assert str(free_text("a\u200dc")) == "<bdi>a\u200dc</bdi>"  # joiners stay
    h.services.engine.dispose()


class _PageText(HTMLParser):
    """The text nodes of a page: attribute values and script blocks are left out."""

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._script = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._script = self._script or tag == "script"

    def handle_endtag(self, tag: str) -> None:
        self._script = self._script and tag != "script"

    def handle_data(self, data: str) -> None:
        if not self._script:
            self.parts.append(data)


def _html_urls(d: RouteDef) -> Iterator[str]:
    names = re.findall(r"\{([^}:]+)[^}]*\}", d.path)
    values = {"month": [f"{LAST:%Y-%m}"], "scope_kind": ["account", "holder"], "path": []}
    for combo in itertools.product(*(values.get(n, ["1", "2"]) for n in names)):
        path = d.path
        for value in combo:
            path = re.sub(r"\{[^}]*\}", value, path, count=1)
        yield path
    if not names:
        for query in ("section=dismissed", "section=applied", "section=ambiguous",
                      "tab=counterparties", "tab=fixed_variable", "tab=flow", "tab=heatmap"):  # fmt: skip
            yield f"{d.path}?{query}"


@pytest.mark.parametrize("mode", MODES, ids=_route_id)
def test_movement_texts_are_isolated_everywhere(mode: Mode, tmp_path: Path) -> None:
    """H4-2: no page shows a raw direction or invisible character from an imported text."""
    h = build_harness(tmp_path / "data", mode)
    description, party = "QZd\u202eRLO<img src=x>\u200bEND", "QZc\u202eX\u200bY"
    with h.services.factory.begin() as s:
        bank = m.Institution(name="Bank")
        s.add(bank)
        s.flush()
        account = m.Account(institution_id=bank.id, name="Savings", type=m.AccountType.SAVINGS,
                            currency="EUR", cash_tracking=True, counts_as_liquidity=True,
                            track_cashflow=True)  # fmt: skip
        s.add(account)
        s.flush()
        for back in range(12):
            day = add_months(month_start(TODAY), -back)
            s.add(m.Movement(account_id=account.id, type=MovementType.WITHDRAWAL,
                             trade_date=day, seq=back + 1, amount=Decimal("-30.00"),
                             currency="EUR", origin=m.MovementOrigin.MANUAL,
                             description=description, counterparty=party))  # fmt: skip
    marked: set[str] = set()
    for d in ROUTES:
        if d.method != "GET" or d.access.role is None or not d.exists_in(mode):
            continue
        for url in _html_urls(d):
            for extra in ({}, {"HX-Request": "true"}):
                r = h.call("admin", "GET", url, headers={"Accept": "text/html", **extra})
                assert r.status_code < 500, url
                if "html" not in r.headers.get("content-type", ""):
                    continue
                reader = _PageText()
                reader.feed(r.text)
                reader.close()
                shown = "".join(reader.parts)
                assert "\u202e" not in shown and "\u200b" not in shown, url
                assert "<img src=x" not in r.text, url
                if '<span class="bidi-char">U+202E</span>' in r.text:
                    marked.add(url)
    assert {
        "/movements",
        "/forecast/proposals",
        "/reports?tab=fixed_variable",
        "/reports?tab=counterparties",
    } <= marked, marked
    h.services.engine.dispose()


def test_a_file_of_past_prices_has_the_limit_of_a_file() -> None:
    assert body_limit("POST", "/prices/7/history") == body_limit("POST", "/prices/upload")
    assert body_limit("POST", "/prices/7/history/x") == body_limit("POST", "/settings")
