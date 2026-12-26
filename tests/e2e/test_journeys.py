"""End-to-end journeys with the demo, in both modes (SPEC 13, phase 6, criterion 1).

One fresh database per mode (standalone and Home Assistant Ingress behind a simulated proxy) and
three journeys in order, driven only through the screens with Chromium:

1. initial load (SPEC 6.3): first administrator, structure, profiles (one imported, one from the
   catalog), the history of every account, the opening position, the price provider with its
   recorded answers, the first-steps checklist and the summary;
2. monthly ritual: the month's files (cash, funds and broker), categories in the preview,
   reconciliation until it matches, a deliberately mismatched account settled with an
   adjustment, the term deposit in the liquidity, and the summary against the demo's oracle;
3. monthly expense review: uncategorized movements, a rule from a movement, bulk apply with
   polling, savings bridge and projection with its fixed simulation text;

and then the three levels: ``admin`` (everything above), ``viewer`` (read only) and ``guest`` (the
guest home and nothing else), the last two created through the users screens. Invented data only
(``demo/``); the price providers answer from recorded synthetic responses, never from the network.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest

from app.auth.modes import Mode
from tests.e2e import journey_env as env
from tests.e2e.conftest import Watch, attach, wait_js
from tests.e2e.journey_ui import Ui, cents, json_of, shown_es

pytestmark = [pytest.mark.slow, pytest.mark.e2e]

CUTOFF = date(2022, 12, 30)  # the date of the opening position
AFTER_CUTOFF = date(2022, 12, 31)  # the operations files start the day after it
HISTORY_END = date(2025, 12, 1)  # the initial load ends before this day (exclusive)
MONTH_START = date(2025, 11, 20)  # the monthly statements overlap the history on purpose
OPS_MONTH_START = date(2025, 11, 1)  # the operations of funds and broker are monthly: a month back
CHECK_2024 = "2024-12-31"  # a positions file in the middle of the history
DEMO_PROFILE_FIRST = "cuenta_bancaria_csv.yaml"
CURRENT = "Cuenta corriente conjunta"
SAVINGS = "Cuenta ahorro privativa"
DEPOSIT = "Deposito a plazo privativo"
FUNDS = "Fondos conjunta"
BROKER = "Valores conjunta"
CARD = "Tarjeta de crédito"
ACCOUNTS = [
    # institution, name, type, holders
    ("Banco Ficticio", CURRENT, "current", [("Ana", "50"), ("Luis", "50")]),
    ("Banco Ficticio", SAVINGS, "savings", [("Ana", "100")]),
    ("Banco Ficticio", DEPOSIT, "term_deposit", [("Luis", "100")]),
    ("Gestora Inventada", FUNDS, "fund_account", [("Ana", "50"), ("Luis", "50")]),
    ("Broker Demo", BROKER, "brokerage", [("Ana", "50"), ("Luis", "50")]),
    ("Banco Ficticio", CARD, "credit_card", [("Ana", "50"), ("Luis", "50")]),
]
# what the files call each account, when it is not the account name
FILE_LABELS = {"BR01": BROKER}
FUND_PROFILE = "operaciones de fondos"
BROKER_PROFILE = "operaciones por contrato"
POSITIONS_PROFILE = "a fecha (XLSX"


@pytest.fixture(scope="module", params=[Mode.STANDALONE, Mode.INGRESS], ids=lambda m: m.value)
def dep(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory, ledger: dict[str, Any]
) -> Iterator[Any]:
    root = tmp_path_factory.mktemp("journey")
    ref = env.catalog_tree(root / "catalog")
    deployment = env.start(
        request.param,
        root / "data",
        market=env.market_from_ledger(ledger),
        catalog_root=root / "catalog",
    )
    deployment.notes["catalog_ref"] = ref
    yield deployment
    deployment.stop()


@pytest.fixture(scope="module")
def demo(phase4_demo: Path) -> Path:
    return phase4_demo


@pytest.fixture(scope="module")
def ledger(demo: Path) -> dict[str, Any]:
    return json.loads((demo / "ledger" / "demo-ledger.json").read_text("utf-8"))  # type: ignore[no-any-return]


def _open(chromium: Any, dep: Any, identity: str | None) -> tuple[Any, Ui]:
    headers = {"X-E2E-Identity": identity} if (dep.ingress and identity) else {}
    context = chromium.new_context(accept_downloads=True, extra_http_headers=headers)
    context.set_default_timeout(20000)
    page = context.new_page()
    watch = Watch()
    attach(page, watch)
    return context, Ui(dep, page, watch)


@pytest.fixture(scope="module")
def admin(chromium: Any, dep: Any) -> Iterator[Ui]:
    context, ui = _open(chromium, dep, "admin")
    yield ui
    context.close()


@pytest.fixture(autouse=True)
def _watch_clean(request: pytest.FixtureRequest) -> Iterator[None]:
    yield
    for value in request.node.funcargs.values():
        if isinstance(value, Ui):
            value.watch.check()


def _oracle(demo: Path, ledger: dict[str, Any]) -> dict[str, Any]:
    """What the demo's oracle says at 2025-12-31 for the six accounts of the journey, by name,
    and by holder (each account's value split by its percentages)."""
    raw = json.loads((demo / "expected" / "oracle.json").read_text("utf-8"))
    values = {int(r["account_id"]): Decimal(r["value"]) for r in raw["account_values"]}
    names = {a["id"]: a["name"] for a in ledger["accounts"]}
    holders = {h["id"]: h["display_name"] for h in ledger["holders"]}
    wanted = {a[1] for a in ACCOUNTS}
    by_account = {names[i]: v for i, v in values.items() if names[i] in wanted}
    by_holder: dict[str, Decimal] = defaultdict(Decimal)
    for account in ledger["accounts"]:
        if account["name"] in wanted:
            for h in account["holders"]:
                share = Decimal(h["share_pct"]) / 100
                by_holder[holders[h["holder_id"]]] += by_account[account["name"]] * share
    assert set(by_account) == wanted
    return {"accounts": by_account, "holders": dict(by_holder), "total": sum(by_account.values())}


def _snapshot_id(dep: Any, account_id: int, as_of: date) -> int:
    """The id of the snapshot of an account at a date (a lookup to open its page by URL: the
    reconciliation list shows only the latest snapshot of each account)."""
    from sqlalchemy import select

    from app.db import models as m

    with dep.services.factory() as s:
        found = s.scalar(
            select(m.PositionSnapshot.id).where(
                m.PositionSnapshot.account_id == account_id, m.PositionSnapshot.as_of == as_of
            )
        )
    assert found is not None, (account_id, as_of)
    return int(found)


# ================================================================== journey 1: initial load


def test_1_first_administrator(admin: Ui, dep: Any) -> None:
    page = admin.page
    if dep.ingress:
        # Home Assistant: the first access of the name in the add-on option becomes the admin
        admin.go("/")
        assert page.locator("a[href$='/welcome']").count() >= 1 or "/welcome" in page.url
    else:
        admin.go("/setup")
        page.fill("input[name=token]", env.SETUP_TOKEN)
        page.fill("input[name=username]", "alice")
        page.fill("input[name=password]", env.ADMIN_PASSWORD)
        page.select_option("select[name=locale]", "es")
        with page.expect_navigation():
            page.click("#setup-form button[type=submit]")
        page.wait_for_load_state("networkidle")
        assert "/setup" not in page.url
    admin.go("/welcome")
    assert page.locator("[data-page=first-steps] li").count() == 6
    assert admin.step_state(1) == "Pendiente"
    assert admin.step_state(3) == "Pendiente"  # no opening movement yet
    # an empty book: the summary is zero in the data and on the screen
    summary = json_of(admin, "/")
    assert cents(summary["net_worth"]) == 0
    assert cents(summary["liquidity"]) == 0
    assert summary["allocation"]["holder"] == {}
    admin.go("/")
    assert shown_es(0) == "0,00"
    assert "0,00" in page.locator(".summary-totals .card").first.inner_text()


def test_2_structure(admin: Ui) -> None:
    for name in ("Banco Ficticio", "Gestora Inventada", "Broker Demo"):
        admin.create_institution(name)
    for name in ("Ana Ejemplo", "Luis Muestra"):
        admin.create_holder(name)
    for institution, name, kind, holders in ACCOUNTS:
        admin.create_account(institution, name, kind, holders)
    assert set(admin.accounts()) == {a[1] for a in ACCOUNTS}
    assert admin.step_state(1) == "Hecho"


def test_3_profiles_through_the_interface(admin: Ui, dep: Any, demo: Path) -> None:
    """One profile is imported as a YAML file and verified with a trial; another is added from
    the community catalog. The other eleven are installed in the database (see
    ``install_demo_profiles``: that is a shortcut, not a different path)."""
    page = admin.page
    repo = Path(__file__).resolve().parents[2]
    yaml_bytes = (repo / "demo" / "profiles" / DEMO_PROFILE_FIRST).read_bytes()
    admin.go("/profiles")
    page.set_input_files(
        "#profile-import-file",
        files=[{"name": DEMO_PROFILE_FIRST, "mimeType": "text/yaml", "buffer": yaml_bytes}],
    )
    page.click("[data-submit=profile-import] button[type=submit]")
    page.wait_for_url(re.compile(r"/profiles/\d+"))
    page.wait_for_load_state("networkidle")
    admin.go("/profiles")
    assert page.locator("#profile-list .badge", has_text="Sin verificar").count() == 1
    page.click("#profile-list a:has-text('Verificar')")
    page.wait_for_url(re.compile(r"/profiles/\d+/verify"))
    page.wait_for_load_state("networkidle")
    page.set_input_files(
        "#trial-file",
        files=[
            {
                "name": "trial.csv",
                "mimeType": "text/csv",
                "buffer": env.csv_window(
                    demo, "banco_cuenta_corriente.csv", None, date(2021, 3, 1)
                ),
            }
        ],
    )
    page.click("#trial-submit")
    page.wait_for_selector("#trial-result:not([hidden])")
    assert page.locator("#mark-verified").is_enabled()
    page.click("#mark-verified")
    page.wait_for_url(lambda url: url.rstrip("/").endswith("/profiles"))
    admin.go("/profiles")
    assert page.locator("#profile-list .badge", has_text="Verificado").count() == 1
    # the catalog: add the profile of the community; it comes in not verified
    ref = dep.notes["catalog_ref"]
    admin.go("/profiles/catalog")
    row = page.locator(f"tr[data-ref='{ref}']")
    assert row.count() == 1
    assert page.locator(f"[data-installed-for='{ref}']").is_hidden()
    row.locator("[data-action=catalog-add]").click()
    page.wait_for_selector(f"[data-result-for='{ref}'] a")
    assert "sin verificar" in page.locator(f"[data-result-for='{ref}']").inner_text().lower()
    admin.go("/profiles/catalog")
    wait_js(
        page,
        "(r) => !document.querySelector(`[data-installed-for='${r}']`).hidden",
        ref,
    )
    admin.go("/profiles")
    assert page.locator("#profile-list .badge", has_text="Sin verificar").count() == 1
    assert page.locator("#profile-list .badge", has_text="Verificado").count() == 1
    env.install_demo_profiles(dep, skip={DEMO_PROFILE_FIRST})
    admin.go("/profiles")
    assert page.locator("#profile-list tbody tr").count() == 13


def test_4_history_of_the_cash_accounts(admin: Ui, demo: Path) -> None:
    """Step 2 of 6.3: the statements of the cash accounts, oldest first, up to the end of the
    month before the one the ritual will import."""
    ui = admin
    files = [
        ("banco_cuenta_corriente.csv", "cuenta corriente", None),
        ("banco_cuenta_ahorro.csv", "cuenta de ahorro", SAVINGS),
        ("tarjeta_credito_extracto.csv", "tarjeta de crédito", CARD),
    ]
    assert ui.step_state(2) == "Pendiente"
    for name, profile, account in files:
        data = env.csv_window(demo, name, None, HISTORY_END)
        counts = ui.import_file(name, data, profile, account=account)
        assert counts["ok"] > 100, (name, counts)
    ui.go("/movements")
    assert "movimientos" in ui.page.locator("#movements-results > p.muted").first.inner_text()
    assert ui.step_state(2) == "Hecho"
    assert ui.step_state(3) == "Pendiente"  # the history alone is not an opening position


def test_5_opening_position(admin: Ui, dep: Any, demo: Path) -> None:
    """Step 3 of 6.3: a file of positions at the cutoff, used as the opening position of the
    accounts that have no earlier movements; the one that has them is refused."""
    ui = admin
    page = ui.page
    ids = ui.accounts()
    name = f"posiciones_{CUTOFF}_coste.xlsx"
    counts = ui.import_file(
        name, (demo / name).read_bytes(), "posiciones a fecha con coste", aliases={}
    )
    assert counts["error"] == 0
    ui.go("/instruments")
    assert page.locator("table tbody tr").count() >= 8  # the instruments created in the preview
    assert ui.step_state(3) == "Pendiente"  # a snapshot is not an opening position yet
    for account in (FUNDS, BROKER):
        ui.open_snapshot_of(ids[account])
        ui.submit_and_wait("[data-action=recon-opening]")
        assert page.locator("#recon-summary .badge", has_text="Coincide").count() == 1, account
    assert ui.step_state(3) == "Hecho"
    # the account with a history before the cutoff refuses it with a closed code, and nothing is
    # created: this one 4xx is the point of the test, so it is the only one the watch lets pass
    before = json_of(ui, "/movements")["total"]
    snapshot = _snapshot_id(dep, ids[CURRENT], CUTOFF)
    ui.go(f"/reconciliation/{snapshot}")
    path = f"/reconciliation/{snapshot}/opening"
    ui.watch.expected.append(path)
    with page.expect_response(lambda r: r.url.endswith(path)) as refused:
        page.click("[data-action=recon-opening]")
    assert refused.value.status == 400
    assert refused.value.json()["error"] == "E_OPENING_EARLIER_MOVEMENTS"
    page.wait_for_selector("[role=alert], .toast, .alert-error", timeout=10000)
    ui.watch.expected.remove(path)
    assert json_of(ui, "/movements")["total"] == before, "the refusal created a movement"
    # the instruments came without a price source: step 4 is pending until they are confirmed
    assert ui.step_state(4) == "Pendiente"


def test_6_history_of_funds_and_broker(admin: Ui, dep: Any, demo: Path) -> None:
    """The operations of the fund and broker accounts, after the opening position and up to the
    end of the history."""
    ui = admin
    ids = ui.accounts()
    funds = ui.import_file(
        "fondos_gestora_operaciones.csv",
        env.csv_window(demo, "fondos_gestora_operaciones.csv", AFTER_CUTOFF, HISTORY_END),
        FUND_PROFILE,
        account=FUNDS,
    )
    assert funds["ok"] > 50, funds
    broker = ui.import_file(
        "operaciones_broker.xls",
        env.csv_window(demo, "operaciones_broker.xls", AFTER_CUTOFF, HISTORY_END),
        BROKER_PROFILE,
        aliases=FILE_LABELS,
    )
    assert broker["ok"] > 20, broker
    dep.notes["pairs"] = (funds["pairs"], broker["pairs"])
    # every proposed pair was accepted: those movements have their peer, in the other account
    paired = [
        mv
        for account in (FUNDS, BROKER)
        for mv in ui.movements(account_id=ids[account], type="transfer_in")
        if mv["transfer_peer_id"] is not None
    ]
    assert len(paired) == funds["pairs"] + broker["pairs"]


def test_7_price_provider_and_sources(admin: Ui, dep: Any, ledger: dict[str, Any]) -> None:
    """Step 4 of 6.3: enable a provider, confirm the match of every instrument on screen, and
    download. The provider answers from recorded responses (``FakeMarket``)."""
    ui = admin
    page = ui.page
    ui.go("/settings/providers")
    for provider in ("yahoo", "eodhd"):
        assert page.locator(f"#provider-{provider} .badge", has_text="Desactivado").count() == 1
        page.check(f"#ack-{provider}")
        ui.submit_and_wait(f"#enable-{provider} button[type=submit]")
        assert page.locator(f"#provider-{provider} .badge", has_text="Activado").count() == 1
    # EODHD needs the user's key (an invented one); in Home Assistant it asks the typed word
    page.fill("#key-field-eodhd", "demo-key-0123456789")
    if dep.ingress:
        page.fill("#key-eodhd-confirmation", "confirm")
    ui.submit_and_wait("#key-eodhd button[type=submit]")
    assert page.locator("#provider-eodhd .badge", has_text="Clave guardada").count() == 1
    assert dep.market.count() == 0, "nothing is requested before an instrument is matched"
    by_isin = {i["isin"]: i for i in ledger["instruments"]}
    instruments = {
        row["isin"]: row["id"] for row in json_of(ui, "/instruments")["instruments"] if row["isin"]
    }
    assert len(instruments) >= 8
    for isin, instrument_id in sorted(instruments.items()):
        expected = by_isin[isin]
        ui.go(f"/prices/{instrument_id}")
        page.select_option("#source-provider", env.provider_of(expected))
        page.click("#source-resolve-btn")
        page.wait_for_selector("#source-candidates:not([hidden]) [data-action=source-confirm]")
        rows = page.locator("#source-candidates tbody tr")
        assert rows.count() == 1, isin
        shown = rows.first.inner_text()
        assert env.symbol_of(expected) in shown, (isin, shown)
        assert expected["name"] in shown, (isin, shown)
        assert expected["currency"] in shown
        with page.expect_navigation():
            page.click("#source-candidates [data-action=source-confirm]")
        page.wait_for_load_state("networkidle")
        source = page.locator(f"#price-sources tr[data-provider={env.provider_of(expected)}]")
        assert source.count() == 1
        assert env.symbol_of(expected) in source.inner_text()
        confirmed = json_of(ui, f"/prices/{instrument_id}")["sources"]
        assert [(s["provider"], s["confirmed"]) for s in confirmed] == [
            (env.provider_of(expected), True)
        ]
    assert ui.step_state(4) == "Hecho"
    # the download of every instrument, from the Portfolio page: the series of each instrument
    # starts at its first movement
    ui.go("/instruments")
    with page.expect_response(lambda r: r.url.endswith("/prices/refresh")) as refreshed:
        page.click("[data-action=prices-refresh]")
    assert refreshed.value.status == 200
    page.wait_for_selector("#refresh-all-result p")
    assert "Descarga terminada" in page.inner_text("#refresh-all-result")
    firsts = env.first_movement_dates(dep)
    opening_instruments = 0
    for isin, instrument_id in instruments.items():
        prices = json_of(ui, f"/prices/{instrument_id}?limit=5000")["prices"]
        days = sorted(date.fromisoformat(p["on_date"]) for p in prices)
        assert days, isin
        assert days[0] == firsts[instrument_id], (isin, days[0], firsts[instrument_id])
        opening_instruments += days[0] == CUTOFF
        assert days[-1] == date(2025, 12, 31)
        assert not any(p["needs_review"] for p in prices), (
            isin,
            len([p for p in prices if p["needs_review"]]),
            [(p["on_date"], p["price"], p["source"]) for p in prices if p["source"] != "provider"],
            sorted((p["on_date"], p["price"]) for p in prices if p["needs_review"])[:3],
        )
        wanted = dict(ledger["prices"][str(by_isin[isin]["id"])])
        got = {p["on_date"]: Decimal(p["price"]) for p in prices}
        assert got["2025-12-31"] == Decimal(wanted["2025-12-31"]), isin
    assert opening_instruments >= 5, "the holdings of the opening position are priced from it"
    # only the providers' hosts were contacted, and only with the identifier of an instrument
    hosts = {r.url.host for r in dep.market.requests}
    assert hosts == {"query1.finance.yahoo.com", "eodhd.com"}, hosts


def test_8_positions_in_the_middle_of_the_history_match(admin: Ui, demo: Path) -> None:
    """A positions file at a year end, imported after the history, matches in both accounts. It
    comes after the first download on purpose: a price written by an import before a provider's
    first quote would hold the provider's whole history for review (a design rule, tested in
    the price tests)."""
    ui = admin
    ids = ui.accounts()
    name = f"posiciones_{CHECK_2024}.xlsx"
    got = ui.import_file(name, (demo / name).read_bytes(), POSITIONS_PROFILE)
    assert got["error"] == 0
    for account in (FUNDS, BROKER):
        assert ui.recon_state(ids[account]) == "Coincide", account


def test_8b_first_steps_and_summary_after_the_load(admin: Ui) -> None:
    ui = admin
    for step in (1, 2, 3, 4):
        assert ui.step_state(step) == "Hecho", step
    assert ui.step_state(6) == "Opcional"
    summary = json_of(ui, "/")
    worth = cents(summary["net_worth"])
    assert worth > 0
    # the total, the sum of the accounts and the sum of the holders are the same money
    accounts = sum(cents(a["value"]) for a in summary["accounts"].values())
    assert abs(accounts - worth) <= 5
    assert abs(sum(cents(v) for v in summary["allocation"]["holder"].values()) - worth) <= 5
    ui.go("/")
    assert (
        shown_es(summary["net_worth"])
        in ui.page.locator(".summary-totals .card").first.inner_text()
    )


# ================================================================== journey 2: monthly ritual


def test_9_monthly_files_with_categories_in_the_preview(admin: Ui, demo: Path) -> None:
    """The statements of the month overlap the history: duplicates are recognised and only the
    new rows come in. One category is changed by hand in the preview."""
    ui = admin
    page = ui.page
    name = "banco_cuenta_corriente.csv"
    ui.upload(name, env.csv_window(demo, name, MONTH_START, None), "cuenta corriente")
    ui.resolve()
    counts = ui.counts()
    assert counts["duplicate"] > 0, counts
    assert counts["ok"] > 0, counts
    assert counts["error"] == 0, counts
    assert page.locator("#import-categories table").count() >= 1  # totals by category
    assert page.locator("#uncategorized-count").count() == 1
    override = page.locator(".category-override").first
    wait_js(page, "() => document.querySelectorAll('.category-override')[0].options.length > 2")
    override.select_option(index=2)
    ui.submit_and_wait("[data-action=apply-decisions]")
    assert "A mano" in page.inner_text("#import-categories")
    ui.confirm()
    for name, profile, account in (
        ("banco_cuenta_ahorro.csv", "cuenta de ahorro", SAVINGS),
        ("tarjeta_credito_extracto.csv", "tarjeta de crédito", CARD),
    ):
        got = ui.import_file(
            name, env.csv_window(demo, name, MONTH_START, None), profile, account=account
        )
        assert got["ok"] > 0, (name, got)
    ids = ui.accounts()
    for account in (CURRENT, SAVINGS, CARD):  # the cash statements close with a matching balance
        assert ui.recon_state(ids[account]) == "Coincide", account


def test_10_positions_then_the_month_of_funds_and_broker(admin: Ui, demo: Path) -> None:
    """The positions of the month end arrive first: the investment accounts differ because
    their December operations are not in yet (and the first-steps item says so). Importing the
    month's operation files, which overlap the history, makes them match."""
    ui = admin
    ids = ui.accounts()
    name = "posiciones_2025-12-31.xlsx"
    got = ui.import_file(name, (demo / name).read_bytes(), POSITIONS_PROFILE)
    assert got["error"] == 0
    for account in (FUNDS, BROKER):
        assert ui.recon_state(ids[account]) == "Difiere", account
    assert ui.step_state(5) == "Pendiente"
    for account in (CURRENT, SAVINGS, CARD):
        assert ui.recon_state(ids[account]) == "Coincide", account
    funds = ui.import_file(
        "fondos_gestora_operaciones.csv",
        env.csv_window(demo, "fondos_gestora_operaciones.csv", OPS_MONTH_START, None),
        FUND_PROFILE,
        account=FUNDS,
    )
    assert funds["duplicate"] > 0, funds  # the overlap with the history is recognised
    assert funds["ok"] > 0, funds
    broker = ui.import_file(
        "operaciones_broker.xls",
        env.csv_window(demo, "operaciones_broker.xls", OPS_MONTH_START, None),
        BROKER_PROFILE,
        aliases=FILE_LABELS,
    )
    assert broker["duplicate"] > 0, broker
    assert broker["ok"] > 0, broker
    for account in (FUNDS, BROKER):
        assert ui.recon_state(ids[account]) == "Coincide", account


def test_11_adjustment_on_a_mismatched_account_and_the_deposit(
    admin: Ui, dep: Any, demo: Path
) -> None:
    """The term deposit has no movements (only its balance is known): its snapshot differs by
    design, and an adjustment settles it. Then its maturity, inside the horizon, brings its
    value into the liquidity by exactly that balance."""
    ui = admin
    page = ui.page
    ids = ui.accounts()
    deposit = ids[DEPOSIT]
    balance = Decimal(
        json.loads((demo / "expected" / "oracle.json").read_text("utf-8"))["cash"][2]["balance"]
    )
    assert balance == Decimal("10364.5000")
    assert ui.recon_state(deposit) == "Difiere"
    assert ui.step_state(5) == "Pendiente"
    movements = json_of(ui, "/movements")["total"]
    ui.open_snapshot_of(deposit)
    ui.submit_and_wait("[data-action=recon-adjust]")
    assert page.locator("#recon-summary .badge", has_text="Coincide").count() == 1
    assert ui.recon_state(deposit) == "Coincide"
    assert json_of(ui, "/movements")["total"] == movements + 1  # one adjustment, nothing else
    adjustment = ui.movements(account_id=deposit)[0]
    assert (adjustment["type"], cents(adjustment["amount"])) == ("adjustment", cents(balance))
    assert ui.step_state(5) == "Hecho"
    # the deposit does not count as liquidity until it matures inside the horizon
    before = json_of(ui, "/")
    assert cents(before["accounts"][str(deposit)]["value"]) == cents(balance)
    ui.go(f"/accounts/{deposit}")
    page.fill("#account-edit input[name=maturity_on]", "2026-06-01")
    ui.submit_and_wait("#account-edit button[type=submit]")
    after = json_of(ui, "/")
    assert cents(after["liquidity"]) - cents(before["liquidity"]) == cents(balance)
    dep.notes["liquidity"] = after["liquidity"]


def test_12_summary_against_the_oracle(
    admin: Ui, dep: Any, demo: Path, ledger: dict[str, Any]
) -> None:
    ui = admin
    expected = _oracle(demo, ledger)
    summary = json_of(ui, "/")
    worth = Decimal(summary["net_worth"])
    assert abs(worth - expected["total"]) <= Decimal("0.05"), (worth, expected["total"])
    dep.notes["net_worth"] = summary["net_worth"]
    by_account = {
        a["name"]: Decimal(summary["accounts"][str(a["id"])]["value"]) for a in ui_accounts(ui)
    }
    for name, value in expected["accounts"].items():
        assert abs(by_account[name] - value) <= Decimal("0.02"), name
    holders = {k: Decimal(v) for k, v in summary["allocation"]["holder"].items()}
    assert set(holders) == set(expected["holders"])
    for name, value in expected["holders"].items():
        assert abs(holders[name] - value) <= Decimal("0.05"), name
    # the liquidity: the cash accounts that count plus the deposit that matures in the horizon
    liquid = {a["name"] for a in ui_accounts(ui) if a["counts_as_liquidity"]} | {DEPOSIT}
    assert cents(summary["liquidity"]) == pytest.approx(
        sum(cents(expected["accounts"][n]) for n in liquid), abs=3
    )
    ui.go("/")
    assert (
        shown_es(summary["net_worth"])
        in ui.page.locator(".summary-totals .card").first.inner_text()
    )
    month = json_of(ui, "/cashflow/2025-12")
    assert cents(month["stats"]["income"]) > 0
    assert cents(month["stats"]["expense"]) > 0
    ui.go("/cashflow/2025-12")
    page = ui.page
    wait_js(
        page,
        "() => document.querySelectorAll('#category-rows tr').length > 0 && "
        "document.getElementById('category-rows').textContent.indexOf('Cargando') === -1",
    )
    assert page.locator("#month-compare").count() == 1
    assert page.locator("[data-page=cashflow-month] .stats .stat, .stats > *").count() >= 4
    assert summary["savings"] is not None


def _instrument_by_isin(ui: Ui, isin: str) -> int:
    rows = json_of(ui, "/instruments")["instruments"]
    return int(next(r["id"] for r in rows if r["isin"] == isin))


def ui_accounts(ui: Ui) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = json_of(ui, "/accounts")["accounts"]
    return out


def test_13_prices_by_hand(admin: Ui, dep: Any, ledger: dict[str, Any]) -> None:
    """A manual price on a day with no quote (a Saturday), equal to the previous quote so that
    it neither jumps nor changes any valuation."""
    ui = admin
    page = ui.page
    instrument = next(i for i in ledger["instruments"] if i["isin"] == "QZFIC0000014")
    instrument_id = _instrument_by_isin(ui, instrument["isin"])
    friday = dict(ledger["prices"][str(instrument["id"])])["2025-11-14"]
    saturday = date(2025, 11, 15)
    assert saturday.weekday() == 5
    ui.go(f"/prices/{instrument_id}")
    page.fill("#mp-date", saturday.isoformat())
    page.fill("#mp-price", friday.replace(".", ","))
    ui.submit_and_wait("[data-submit=price-manual] button[type=submit]")
    rows = json_of(ui, f"/prices/{instrument_id}?date_from=2025-11-14&limit=5000")["prices"]
    saved = next(p for p in rows if p["on_date"] == saturday.isoformat())
    assert Decimal(saved["price"]) == Decimal(friday)
    assert (saved["source"], saved["needs_review"]) == ("manual", False)
    assert json_of(ui, "/")["net_worth"] == dep.notes["net_worth"]  # no valuation changed


# ============================================================ journey 3: monthly expense review

UNCATEGORIZED = "/movements?uncategorized=true&date_from=2025-12-01&date_to=2025-12-31"


def test_14_uncategorized_and_manual_categories(admin: Ui, dep: Any) -> None:
    ui = admin
    page = ui.page
    ui.go("/cashflow/2025-12")
    page.click("a:has-text('sin categoría')")
    page.wait_for_url(re.compile(r"uncategorized=true"))
    page.wait_for_load_state("networkidle")
    before = json_of(ui, UNCATEGORIZED)["total"]
    assert before >= 2, before
    dep.notes["uncategorized"] = before
    page.locator("#movements-results input[name='ids[]']").nth(0).check()
    page.locator("#movements-results input[name='ids[]']").nth(1).check()
    page.select_option("#bulk-category", index=2)
    ui.submit_and_wait("#bulk-form button[type=submit]:not([formaction])")
    assert json_of(ui, UNCATEGORIZED)["total"] == before - 2
    ui.go("/movements?date_from=2025-12-01&date_to=2025-12-31")
    assert page.locator("#movements-results td .muted", has_text="manual").count() >= 2


def test_15_rule_from_a_movement_and_bulk_apply(admin: Ui, dep: Any) -> None:
    ui = admin
    page = ui.page
    ui.go(UNCATEGORIZED)
    page.locator("#movements-results a:has-text('Crear regla')").first.click()
    page.wait_for_url(re.compile(r"/categories/rules\?from_movement=\d+"))
    page.wait_for_load_state("networkidle")
    assert page.input_value("#rule-value") != ""
    wait_js(page, "() => document.querySelectorAll('#rule-category option').length > 1")
    page.select_option("#rule-category", index=2)
    page.click("[data-action=rule-test]")
    wait_js(page, "() => document.getElementById('rule-test-result').textContent.length > 0")
    ui.submit_and_wait("#rule-form button[type=submit]")
    assert page.locator("#rules-list tr[data-rule-id]").count() == 1
    # bulk apply over the whole history: preview, confirmation and a job that is polled
    assert page.is_checked("#bulk-only")  # only the movements without a category
    waiting = json_of(ui, "/movements?uncategorized=true")["total"]
    page.click("#bulk-preview-btn")
    page.wait_for_selector("#bulk-preview:not([hidden])")
    summary = page.inner_text("#bulk-summary")
    found = re.match(r"\s*(\d+)", summary)  # "N de M movimientos ..."
    assert found, summary
    changes = int(found.group(1))
    assert changes >= 1, summary
    page.click("#bulk-confirm-btn")
    wait_js(
        page,
        "() => document.getElementById('bulk-status').textContent.indexOf('Hecho') === 0",
        timeout=40,
    )
    assert json_of(ui, "/movements?uncategorized=true")["total"] == waiting - changes
    ui.go("/categories/rules")
    assert page.locator("#rules-list tr[data-rule-id]").count() == 1


def test_16_savings_bridge_and_projection(admin: Ui, dep: Any) -> None:
    from app.cashflow.service import SIMULATION_TEXT

    ui = admin
    page = ui.page
    ui.go("/cashflow/projection")
    assert page.inner_text("#simulation-text").strip() == SIMULATION_TEXT["es"]
    page.fill("#pj-return", "4")
    page.fill("#pj-months", "36")
    ui.submit_and_wait("#projection-card form button[type=submit]")
    assert "months=36" in page.url
    assert page.inner_text("#simulation-text").strip() == SIMULATION_TEXT["es"]
    for canvas_id in ("bridge-chart", "projection-chart"):
        drawn = page.evaluate(
            """(id) => { const c = document.getElementById(id);
              const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
              for (let i = 3; i < d.length; i += 4) { if (d[i]) return true; } return false; }""",
            canvas_id,
        )
        assert drawn, canvas_id
    assert page.locator("#bridge-total:not([hidden])").count() == 1
    out = ui.page.context.request.get(
        ui.dep.url_of("/cashflow/projection.json?r=4&months=36"),
        headers={"Accept": "application/json"},
    )
    assert out.status == 200
    assert SIMULATION_TEXT["es"] in out.text()
    bad = ui.page.context.request.get(
        ui.dep.url_of("/cashflow/projection.json?r=500"), headers={"Accept": "application/json"}
    )
    assert bad.status == 400


# ================================================================== the other two levels


def _sign_in(ui: Ui, username: str, password: str) -> None:
    ui.go("/login")
    ui.page.fill("input[name=username]", username)
    ui.page.fill("input[name=password]", password)
    with ui.page.expect_navigation():
        ui.page.click("button[type=submit]")
    ui.page.wait_for_load_state("networkidle")


def _create_user(admin: Ui, username: str, level: str) -> str:
    """The administrator creates a local user in the users screen; returns the initial password
    the screen shows once."""
    page = admin.page
    admin.go("/users")
    admin.reveal("new-user-panel")
    page.fill("#user-create input[name=username]", username)
    page.select_option("#user-create select[name=role]", level)
    page.click("#user-create button[type=submit]")
    page.wait_for_selector("#initial-password:not([hidden])")
    password = str(page.inner_text("#initial-password-value")).strip()
    assert len(password) >= 12
    admin.go("/users")
    row = page.locator("tr", has_text=username)
    assert row.count() == 1
    assert "Debe cambiar" in row.inner_text()  # "Must change password"
    return password


def _first_sign_in_and_change(ui: Ui, username: str, initial: str, new: str) -> None:
    """The new user signs in with the initial password and is taken to the change of password."""
    page = ui.page
    _sign_in(ui, username, initial)
    assert page.url.rstrip("/").endswith("/me/password"), page.url
    page.fill("input[name=current]", initial)
    page.fill("#f-new", new)
    page.fill("#f-repeat", new)
    with page.expect_navigation():
        page.click("#password-form button[type=submit]")
    page.wait_for_load_state("networkidle")
    assert not page.url.rstrip("/").endswith("/me/password")
    assert page.locator("h1").count() >= 1


@pytest.fixture(scope="module")
def viewer(chromium: Any, dep: Any, admin: Ui) -> Iterator[Ui]:
    context, ui = _open(chromium, dep, "viewer")
    if dep.ingress:
        env.first_access(dep, "viewer")  # appears in the users screen as a guest
        env.first_access(dep, "guest")
        _promote_in_ha(admin, "bob", "viewer")
        ui.go("/")
    else:
        initial = _create_user(admin, "bob", "viewer")
        _first_sign_in_and_change(ui, "bob", initial, env.VIEWER_PASSWORD)
    yield ui
    context.close()


@pytest.fixture(scope="module")
def guest(chromium: Any, dep: Any, admin: Ui, viewer: Ui) -> Iterator[Ui]:
    del viewer  # ordering only: the viewer is created first
    context, ui = _open(chromium, dep, "guest")
    if dep.ingress:
        ui.go("/")  # a first access is a guest: no promotion
    else:
        initial = _create_user(admin, "carol", "guest")
        _first_sign_in_and_change(ui, "carol", initial, env.GUEST_PASSWORD)
    yield ui
    context.close()


def _promote_in_ha(admin: Ui, username: str, level: str) -> None:
    """Home Assistant: the administrator assigns a level in the users screen. The change is
    refused without the typed word and applied with it."""
    page = admin.page
    admin.go("/ha-users")
    row = page.locator("tr", has_text=username)
    assert row.count() == 1
    assert "Invitado" in row.inner_text()
    form = row.locator("form")
    form.locator("select[name=role]").select_option(level)
    form.locator("input[name=confirmation]").fill("nope")
    admin.watch.expected.append("/role")
    with page.expect_response(lambda r: r.url.endswith("/role")) as refused:
        form.locator("button[type=submit]").click()
    assert 400 <= refused.value.status < 500
    page.wait_for_timeout(500)  # the console line of the refused request arrives after it
    admin.watch.expected.remove("/role")
    admin.go("/ha-users")
    assert "Invitado" in page.locator("tr", has_text=username).inner_text()
    form = page.locator("tr", has_text=username).locator("form")
    form.locator("select[name=role]").select_option(level)
    form.locator("input[name=confirmation]").fill("confirm")
    with page.expect_navigation():
        form.locator("button[type=submit]").click()
    page.wait_for_load_state("networkidle")
    assert "Lector" in page.locator("tr", has_text=username).inner_text()


def test_17_the_levels_were_created_through_the_screens(admin: Ui, viewer: Ui, guest: Ui) -> None:
    assert viewer.page.locator("h1").count() >= 1
    assert guest.page.locator("h1").count() >= 1
    if admin.dep.ingress:
        admin.go("/ha-users")
        text = admin.page.locator("table").inner_text()
        assert "Lector" in text
        assert "Invitado" in text
    else:
        admin.go("/users")
        text = admin.page.locator("table").inner_text()
        assert text.count("Activo") == 3  # alice, bob and carol: nobody must change a password


def _csrf(ui: Ui) -> str:
    headers = ui.page.get_attribute("body", "hx-headers") or ui.page.get_attribute(
        "form input[name=csrf_token]", "value"
    )
    assert headers
    return str(json.loads(headers)["X-CSRF-Token"]) if headers.startswith("{") else str(headers)


def _send(ui: Ui, method: str, path: str, token: str, **kw: Any) -> Any:
    url = ui.dep.url_of(path)
    # a request made outside the page carries no Origin of its own (audit H-2)
    origin = "{0.scheme}://{0.netloc}".format(urlsplit(url))
    headers = {
        "Accept": "application/json",
        "Origin": origin,
        "X-CSRF-Token": token,
        **kw.pop("headers", {}),
    }
    request = ui.page.context.request
    return request.fetch(url, method=method, headers=headers, **kw)


def _read_pages(ids: dict[str, int]) -> list[str]:
    return [
        "/",
        "/accounts",
        f"/accounts/{ids['account']}",
        "/institutions",
        f"/institutions/{ids['institution']}",
        "/holders",
        f"/holders/{ids['holder']}",
        "/instruments",
        f"/instruments/{ids['instrument']}",
        f"/prices/{ids['instrument']}",
        "/movements",
        "/cashflow",
        "/cashflow/2025-12",
        "/cashflow/projection",
        "/reports",
        "/forecast",
        "/forecast/items",
        "/forecast/proposals",
        "/forecast/actual",
        "/forecast/calendar",
        "/categories",
        "/categories/rules",
        "/reconciliation",
    ]


def _write_controls(ids: dict[str, int]) -> dict[str, str]:
    return {
        "/institutions": "#institution-create",
        "/holders": "#holder-create",
        "/accounts": "#account-create",
        f"/accounts/{ids['account']}": "#account-edit",
        f"/institutions/{ids['institution']}": "#institution-edit",
        f"/holders/{ids['holder']}": "#holder-edit",
        "/instruments": "#instrument-create",
        "/categories": "#category-new",
        "/categories/rules": "#rule-form",
        "/forecast/items": "#item-form",
        f"/prices/{ids['instrument']}": "#price-manual",
        "/movements": "#movement-form",
    }


def _writes(ids: dict[str, int]) -> list[tuple[str, str]]:
    a, m = ids["account"], ids["movement"]
    return [
        ("POST", "/institutions"),
        ("POST", "/holders"),
        ("POST", "/accounts"),
        ("POST", "/movements"),
        ("POST", f"/movements/{m}/delete"),
        ("POST", "/movements/category"),
        ("POST", "/categories"),
        ("POST", "/categories/rules"),
        ("POST", "/categories/rules/apply/confirm"),
        ("POST", "/prices/manual"),
        ("POST", "/prices/refresh"),
        ("POST", f"/reconciliation/{ids['snapshot']}/adjust"),
        ("POST", f"/reconciliation/{ids['snapshot']}/opening"),
        ("POST", "/import/upload"),
        ("POST", f"/import/{ids['batch']}/confirm"),
        ("POST", "/profiles/import"),
        ("POST", "/forecast/items"),
        ("POST", f"/accounts/{a}"),
    ]


ADMIN_ONLY_PAGES = ("/import", "/welcome", "/profiles", "/settings", "/audit", "/export")
FORBIDDEN = {"error": "E_FORBIDDEN"}


@pytest.fixture(scope="module")
def ids(admin: Ui, viewer: Ui, guest: Ui) -> dict[str, int]:
    """Ids of things that exist, found by name (the numbers depend on the order of creation)."""
    del viewer, guest
    some_snapshot = next(iter(admin.accounts().values()))
    from sqlalchemy import select

    from app.db import models as m

    with admin.dep.services.factory() as s:
        snapshot = s.scalar(select(m.PositionSnapshot.id).order_by(m.PositionSnapshot.id).limit(1))
        batch = s.scalar(select(m.ImportBatch.id).order_by(m.ImportBatch.id).limit(1))
    return {
        "account": admin.accounts()[CURRENT],
        "institution": admin.institutions()["Banco Ficticio"],
        "holder": admin.holders()["Ana Ejemplo"],
        "instrument": _instrument_by_isin(admin, "QZFIC0000014"),
        "movement": admin.movements(account_id=some_snapshot)[0]["id"],
        "snapshot": int(snapshot or 0),
        "batch": int(batch or 0),
    }


def test_18_viewer_sees_everything_and_changes_nothing(
    admin: Ui, viewer: Ui, ids: dict[str, int]
) -> None:
    for path, control in _write_controls(ids).items():
        admin.go(path)
        assert admin.page.locator(control).count() == 1, (path, "admin")
        viewer.go(path)
        assert viewer.page.locator(control).count() == 0, (path, "viewer")
    for path in _read_pages(ids):
        viewer.go(path)
        assert viewer.page.locator("main h1, #main h1, h1").count() >= 1, path
    assert viewer.page.locator("h1").first.inner_text() != ""
    # the numbers are the administrator's, read only
    summary = json_of(viewer, "/")
    assert cents(summary["net_worth"]) == cents(json_of(admin, "/")["net_worth"])
    viewer.go("/movements?date_from=2025-12-01&date_to=2025-12-31")
    page = viewer.page
    assert page.locator("#movements-results tbody tr").count() >= 1
    for selector in (
        "[data-edit-movement]",
        "input[name='ids[]']",
        "#bulk-form",
        "a[href*='from_movement']",
        "form[action$='/delete']",
    ):
        assert page.locator(selector).count() == 0, selector
    viewer.go("/categories/rules")
    assert page.locator("[data-action^=rule-], #bulk-card").count() == 0
    viewer.go("/reconciliation")
    page.click("a[href*='/reconciliation/']")
    page.wait_for_load_state("networkidle")
    assert page.locator("[data-action^=recon-]").count() == 0
    for href in ("/import", "/profiles", "/welcome", "/settings", "/audit", "/export"):
        assert page.locator(f"nav a[href$='{href}']").count() == 0, href
    # every write is refused with the same closed 403, and so is every admin-only page
    token = _csrf(viewer)
    before = json_of(admin, "/movements")["total"]
    for method, path in _writes(ids):
        got = _send(viewer, method, path, token, data={})
        assert (got.status, got.json()) == (403, FORBIDDEN), (path, got.status)
    for path in ADMIN_ONLY_PAGES:
        got = _send(viewer, "GET", path, token)
        assert (got.status, got.json()) == (403, FORBIDDEN), path
    assert json_of(admin, "/movements")["total"] == before, "a refused write changed the book"


def test_19_guest_sees_only_the_home(guest: Ui, dep: Any, ids: dict[str, int]) -> None:
    page = guest.page
    guest.go("/")
    text = page.inner_text("body")
    worth = Decimal(dep.notes["net_worth"])
    sentinels = [
        "Ana Ejemplo",
        "Luis Muestra",
        "Banco Ficticio",
        "Gestora Inventada",
        CURRENT,
        "Fondo Ficticio",
        "EUR",
        "€",
        shown_es(worth),
        f"{int(worth):,}".replace(",", "."),
    ]
    for sentinel in sentinels:
        assert sentinel not in text, sentinel
    assert not re.search(r"\d[\d.]*,\d{2}", text), "an amount on the guest home"
    assert page.locator("h1").count() == 1
    hrefs = [a.get_attribute("href") or "" for a in page.locator("a[href]").all()]
    data_links = [
        h
        for h in hrefs
        if not h.startswith("#") and not re.search(r"/(me/|static/|login)", h) and h.rstrip("/")
    ]
    assert not [h for h in data_links if h.removeprefix(env.INGRESS_PREFIX) not in ("", "/")], (
        data_links
    )
    # every data route gives the same closed 403, whatever the form of the request
    token = _csrf(guest)
    bodies = set()
    for path in (
        *_read_pages(ids)[1:],
        *ADMIN_ONLY_PAGES,
        "/cashflow/series.json",
        "/charts/household/series.json",
        # the users screen of the mode (the other one does not exist in this mode: a 404 of
        # the router, for everyone)
        "/ha-users" if dep.ingress else "/users",
    ):
        for extra in ({}, {"HX-Request": "true"}):
            got = _send(guest, "GET", path, token, headers=extra)
            assert got.status == 403, (path, got.status)
            bodies.add(got.text())
    for method, path in _writes(ids):
        got = _send(guest, method, path, token, data={})
        assert got.status == 403, (path, got.status)
        bodies.add(got.text())
    assert bodies == {json.dumps(FORBIDDEN, separators=(",", ":"))}, bodies
    if dep.ingress:
        # The prefix typed by hand a second time reaches no route at all: the proxy strips it
        # once and the application has nothing under it. That is a 404 of the router before any
        # check of the level, the same answer as for the administrator, so it reveals nothing.
        got = _send(guest, "GET", env.INGRESS_PREFIX + "/accounts", token)
        assert got.status == 404
        assert got.status == _send(guest, "GET", "/no/such/route", token).status
