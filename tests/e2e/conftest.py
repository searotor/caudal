"""Browser tests (Playwright + Chromium) against the real application served by uvicorn.

The application runs in standalone mode on the loopback interface over a copy of the demo
database (invented data only). Every page watches the console, uncaught exceptions, failed
requests, HTTP errors and CSP violations; the ``watch`` fixture fails the test on any of them.
Everything skips cleanly when Playwright or its Chromium build is not installed, except when
the environment variable CI is set: there a missing browser is a test failure.
"""

from __future__ import annotations

import os
import socket
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from app.auth.modes import Mode
from tests.api.conftest import PASSWORD, Harness, build_harness
from tests.e2e import grid_file
from tests.integration.conftest import baseline, phase4_demo  # noqa: F401 - fixtures

TODAY = date(2026, 1, 15)
USER = "alice"

_WATCH_JS = """
window.__csp = [];
document.addEventListener('securitypolicyviolation', (e) => {
  window.__csp.push(e.violatedDirective + ' ' + e.blockedURI);
});
"""


@dataclass
class Server:
    harness: Harness
    url: str
    demo_dir: Path
    ids: dict[str, int] = field(default_factory=dict)

    def set_locale(self, locale: str) -> None:
        from app.db import models as m

        with self.harness.services.factory.begin() as session:
            for user in session.query(m.AppUser):
                user.locale = m.Locale(locale)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _entity_ids(h: Harness) -> dict[str, int]:
    from sqlalchemy import select

    from app.db import models as m

    ids: dict[str, int] = {}
    with h.services.factory() as s:
        for key, model in (
            ("account", m.Account),
            ("instrument", m.Instrument),
            ("institution", m.Institution),
            ("holder", m.Holder),
            ("planned", m.PlannedItem),
            ("category", m.Category),
            ("snapshot", m.PositionSnapshot),
            ("movement", m.Movement),
            ("profile", m.ImportProfile),
        ):
            ids[key] = int(s.scalar(select(model.id).order_by(model.id).limit(1)) or 1)
    return ids


def _seed_wealth(h: Harness) -> dict[str, int]:
    """Invented series, asset and loan for the phase 8c pages."""

    def post(path: str, body: dict[str, Any], status: int = 201) -> Any:
        r = h.call("admin", "POST", path, json_body=body)
        assert r.status_code == status, (path, r.text)
        return r.json()

    series = post("/indices", {"name": "Own index", "code": "own_index", "frequency": "quarterly"})
    for day, value in (("2023-01-01", "100"), ("2024-01-01", "104"), ("2025-01-01", "109")):
        post(f"/indices/{series['id']}/points", {"date": day, "value": value}, 200)
    asset = post(
        "/assets",
        {
            "name": "Sample flat",
            "asset_class": "real_estate",
            "subtype": "home",
            "currency": "EUR",
            "acquired_on": "2023-02-01",
            "acquisition_price": "200000",
            "model": "index",
            "series_id": series["id"],
        },
    )
    post(
        f"/assets/{asset['id']}/valuations",
        {"on_date": "2024-06-01", "value": "215000", "origin": "appraisal"},
    )
    loan = post(
        "/loans",
        {
            "name": "Sample mortgage",
            "purpose": "mortgage",
            "currency": "EUR",
            "principal": "150000",
            "signed_on": "2023-02-01",
            "first_payment_on": "2023-03-01",
            "n_payments": 240,
            "frequency": "monthly",
            "system": "french",
            "rate_type": "variable",
            "initial_rate_pct": "3",
            "spread_pct": "1",
            "fixed_months": 0,
            "review_months": 12,
            "charge_account_id": 1,
            "review_notice_days": 60,
        },
    )
    base = f"/loans/{loan['id']}"
    post(f"{base}/assets", {"assets": [{"asset_id": asset["id"]}]}, 200)
    post(f"{base}/rates", {"effective_from": "2024-02-01", "kind": "index", "value_pct": "2.5"})
    post(
        f"{base}/events",
        {
            "kind": "prepayment",
            "on_date": "2025-06-01",
            "amount": "5000",
            "fee": "25",
            "mode": "reduce_term",
        },
    )
    schedule = h.call("admin", "GET", f"{base}/schedule.json").json()  # always JSON
    due = [x for x in schedule["installments"] if x["due"] <= TODAY.isoformat()][-2:]
    for x in due:
        post(
            "/movements",
            {
                "account_id": 1,
                "type": "withdrawal",
                "trade_date": x["due"],
                "amount": "-" + x["payment"],
                "currency": "EUR",
                "description": "Sample loan payment",
            },
        )
    first = due[0]
    links = h.call("admin", "GET", "/loans/links", headers={"Accept": "application/json"}).json()
    row = next(r for r in links["rows"] if r["seq"] == first["seq"])
    post(
        "/loans/links/apply",
        {"links": [{k: row[k] for k in ("loan_id", "kind", "seq", "movement_id")}]},
        200,
    )
    return {"asset": asset["id"], "loan": loan["id"], "series": series["id"]}


@pytest.fixture(scope="session")
def server(
    baseline: Any,  # noqa: F811
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[Server]:
    import uvicorn

    h = build_harness(
        tmp_path_factory.mktemp("e2e") / "data",
        Mode.STANDALONE,
        db_source=baseline.root / "caudal.db",
        app_options={"today": lambda: TODAY},
    )
    first = h.call("admin", "POST", "/holders", json_body={"display_name": "Holder Alpha"})
    second = h.call("admin", "POST", "/holders", json_body={"display_name": "Holder Beta"})
    shares = h.call(
        "admin",
        "POST",
        "/accounts/1",
        json_body={
            "holders": [
                {"holder_id": first.json()["id"], "share_pct": "60"},
                {"holder_id": second.json()["id"], "share_pct": "40"},
            ]
        },
    )
    assert shares.status_code == 200, shares.text
    created = h.call(
        "admin",
        "POST",
        "/forecast/items",
        json_body={
            "direction": "expense",
            "name": "Home insurance",
            "amount": "120.50",
            "currency": "EUR",
            "first_due": "2026-03-01",
            "recurrence": "yearly",
        },
    )
    assert created.status_code == 201, created.text
    port = _free_port()
    config = uvicorn.Config(
        h.app, host="127.0.0.1", port=port, log_config=None, access_log=False, lifespan="on"
    )
    uvi = uvicorn.Server(config)
    thread = threading.Thread(target=uvi.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 30
    while not uvi.started and time.monotonic() < deadline:
        time.sleep(0.05)
    assert uvi.started, "the server did not start"
    wealth = _seed_wealth(h)
    ids = _entity_ids(h)
    ids.update(wealth)
    ids["preview_batch"] = grid_file.upload(h, baseline.world.out, "P-")
    srv = Server(h, f"http://127.0.0.1:{port}", baseline.world.out, ids)
    yield srv
    uvi.should_exit = True
    thread.join(timeout=10)
    h.services.engine.dispose()


# Module scope: the sync Playwright API keeps an event loop running in this thread until it
# stops, which would break later tests that call asyncio.run().
@pytest.fixture(scope="module")
def chromium() -> Iterator[Any]:
    if os.environ.get("CI"):
        import playwright.sync_api as sync_api  # a missing install is a failure in CI
    else:
        sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
        except Exception as exc:  # noqa: BLE001 - any launch failure means "no browser here"
            if os.environ.get("CI"):
                pytest.fail(f"Chromium is not available in CI: {exc}")
            pytest.skip(f"Chromium is not available: {exc}")
        yield browser
        browser.close()


class Watch:
    """Collects everything that must not happen while a page is used."""

    def __init__(self) -> None:
        self.problems: list[str] = []
        self.expected: list[str] = []  # substrings of URLs whose 4xx/5xx is part of the test

    def add(self, text: str) -> None:
        self.problems.append(text)

    def check(self) -> None:
        assert not self.problems, "\n".join(self.problems)


def attach(page: Any, watch: Watch) -> None:
    page.add_init_script(_WATCH_JS)

    def on_console(msg: Any) -> None:
        if msg.type in ("error", "warning") and not any(
            e in msg.location.get("url", "") for e in watch.expected
        ):
            watch.add(f"console.{msg.type}: {msg.text} @ {msg.location.get('url', '')}")

    def on_response(resp: Any) -> None:
        if resp.status >= 400 and not any(s in resp.url for s in watch.expected):
            watch.add(f"HTTP {resp.status} {resp.request.method} {resp.url}")

    def on_failed(req: Any) -> None:
        if "ERR_ABORTED" in str(req.failure):  # a navigation cancelled an in-flight fetch
            return
        if not any(s in req.url for s in watch.expected):
            watch.add(f"request failed: {req.method} {req.url} {req.failure}")

    page.on("console", on_console)
    page.on("pageerror", lambda exc: watch.add(f"uncaught exception: {exc}"))
    page.on("response", on_response)
    page.on("requestfailed", on_failed)


@pytest.fixture
def watch() -> Watch:
    return Watch()


@pytest.fixture
def context(chromium: Any, server: Server) -> Iterator[Any]:
    ctx = chromium.new_context(base_url=server.url, accept_downloads=True)
    ctx.set_default_timeout(15000)
    yield ctx
    ctx.close()


@pytest.fixture
def page(context: Any, watch: Watch) -> Any:
    page = context.new_page()
    attach(page, watch)
    return page


def sign_in(page: Any, server: Server) -> None:
    page.goto("/login")
    page.fill("input[name=username]", USER)
    page.fill("input[name=password]", PASSWORD)
    page.click("button[type=submit]")
    page.wait_for_url(lambda url: not url.endswith("/login"))


@pytest.fixture
def admin_page(page: Any, server: Server, watch: Watch) -> Any:
    server.set_locale("es")
    sign_in(page, server)
    watch.check()
    return page


def wait_js(page: Any, function: str, arg: Any = None, timeout: float = 15.0) -> None:
    """Poll a JS function until it returns something truthy.

    ``page.wait_for_function`` evaluates a string, which the strict CSP (no ``unsafe-eval``)
    rightly refuses; ``page.evaluate`` runs through the protocol and is not affected.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if page.evaluate(function, arg):
            return
        page.wait_for_timeout(100)
    raise AssertionError(f"timed out waiting for: {function}")
