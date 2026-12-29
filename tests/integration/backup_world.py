"""A data directory with something in every table, and the backups that are taken of it.

Invented data only. The base is the demo database; users, sessions and the provider key are made
through the running application; the features the demo files do not cover are written with the ORM
(so every constraint of the schema applies). ``supervisor_backup`` archives ``/data`` as the Home
Assistant Supervisor does: the ``backup_exclude`` patterns are matched with ``PurePath.match``
against the **full** path, which anchors them at the right: ``caudal.db`` also matches
``snapshot/caudal.db``.
"""

from __future__ import annotations

import hashlib
import os
import signal
import sqlite3
import subprocess
import sys
import tarfile
import threading
import time
from contextlib import closing
from datetime import date
from decimal import Decimal
from pathlib import Path, PurePath

import httpx
import yaml
from sqlalchemy import select

from app.core.types import SYSTEM_ACTOR
from app.db import models as m
from app.db.audit import acting_as
from app.db.engine import create_db_engine, make_session_factory
from tests.deploy.support import REPO, _csrf, create_first_admin, http, login

ADDON_CONFIG = yaml.safe_load((REPO / "addon" / "config.yaml").read_text("utf-8"))
SETUP_TOKEN = "".join(["Invented", "Setup", "Token", "0" * 8])  # invented, [A-Za-z0-9]{24,}
PROVIDER_KEY = "".join(["inv", "ented", "-provider-", "1" * 12])  # invented
HA_VIEWER_ID = "b" * 32
NOW = "2026-03-01T10:00:00.000000Z"
DAY = date(2026, 3, 1)


# -------------------------------------------------------------------------- the running app


class App:
    """``python -m app`` (standalone, loopback) on one data directory."""

    def __init__(self, data: Path, port: int, log: Path) -> None:
        self.data, self.port, self.log = data, port, log
        self.process: subprocess.Popen[bytes] | None = None

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> App:
        env = {
            "PATH": os.environ.get("PATH", ""),
            "PYTHONPATH": str(REPO),
            "CAUDAL_DATA_DIR": str(self.data),
            "CAUDAL_HOST": "127.0.0.1",
            "CAUDAL_PORT": str(self.port),
            "CAUDAL_TLS": "off",
            "CAUDAL_SETUP_TOKEN": SETUP_TOKEN,
        }
        with self.log.open("ab") as out:
            self.process = subprocess.Popen(  # this interpreter and the repository's app
                [sys.executable, "-m", "app"], cwd=REPO, env=env, stdout=out, stderr=out
            )
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            assert self.process.poll() is None, self.log.read_text("utf-8")[-3000:]
            try:
                httpx.get(f"{self.base}/login", trust_env=False, timeout=2)
                return self
            except httpx.TransportError:
                time.sleep(0.2)
        raise AssertionError("the application did not start")

    def stop(self, sig: signal.Signals = signal.SIGTERM) -> None:
        if self.process is not None and self.process.poll() is None:
            self.process.send_signal(sig)
            self.process.wait(timeout=60)
        self.process = None


def csrf_headers(app: App, cookie: str) -> dict[str, str]:
    page = http(f"{app.base}/settings", headers={"Accept": "text/html", "Cookie": cookie})
    assert page.status == 200, page.status
    return {"Cookie": cookie, "X-CSRF-Token": _csrf(page.body)}


class Writer:
    """Creates holders through the API, one after another, until stopped or the app goes."""

    def __init__(self, app: App, headers: dict[str, str]) -> None:
        self.app, self.headers = app, headers
        self.done: list[str] = []  # names the application confirmed (committed)
        self._halt = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        n = 0
        while not self._halt.is_set():
            n += 1
            name = f"Writer {os.urandom(3).hex()} {n}"
            try:
                reply = http(
                    f"{self.app.base}/holders",
                    method="POST",
                    body={"display_name": name},
                    headers=self.headers,
                )
            except httpx.TransportError:
                return
            assert reply.status < 300, (reply.status, reply.body[:200])
            self.done.append(name)

    def start(self) -> Writer:
        self._thread.start()
        deadline = time.monotonic() + 30
        while len(self.done) < 5:
            assert self._thread.is_alive(), "the writer stopped"
            assert time.monotonic() < deadline, "no writes"
            time.sleep(0.01)
        return self

    def join(self) -> None:
        self._halt.set()
        self._thread.join(timeout=60)


# ------------------------------------------------------------------------------ the content


def seed_database(source: Path, data: Path) -> None:
    data.mkdir(mode=0o700)
    with closing(sqlite3.connect(source)) as src, closing(sqlite3.connect(data / "caudal.db")) as d:
        src.backup(d)


def create_users(app: App) -> list[str]:
    """First administrator, a second session and a viewer, a provider key: all through HTTP."""
    cookie = create_first_admin(app.base, SETUP_TOKEN)
    second = login(app.base)
    headers = csrf_headers(app, cookie)
    made = http(
        f"{app.base}/users",
        method="POST",
        body={"username": "backup-viewer", "role": "viewer"},
        headers=headers,
    )
    assert made.status < 300, (made.status, made.body[:200])
    key = http(
        f"{app.base}/settings/providers/eodhd/key",
        method="POST",
        body={"key": PROVIDER_KEY},
        headers=headers,
    )
    assert key.status < 300, (key.status, key.body[:200])
    return [cookie, second]


def fill_features(data: Path) -> None:
    """One or more rows of every table the demo and the HTTP steps leave empty."""
    engine = create_db_engine(data / "caudal.db")
    factory = make_session_factory(engine)
    try:
        with acting_as(SYSTEM_ACTOR), factory.begin() as s:
            movements = list(s.scalars(select(m.Movement).order_by(m.Movement.id).limit(40)))
            account = movements[0].account_id
            instrument = s.scalars(select(m.Instrument.id).limit(1)).one()
            category = s.scalars(select(m.Category.id).limit(1)).one()
            batch = s.scalars(select(m.ImportBatch.id).limit(1)).one()
            profile = s.scalars(select(m.ImportProfile.id).limit(1)).one()
            holder = m.Holder(display_name="Invented Holder", sensor_slug="invented_holder")
            series = m.ValueSeries(
                source="manual", code="INV-1", name="Invented index", frequency="monthly",
                confirmed_by="test",
            )  # fmt: skip
            s.add_all([holder, series, m.Reference(id=1, name="Mezcla inventada", kind="mix")])
            s.flush()
            asset = m.Asset(
                name="Invented flat", asset_class="real_estate", subtype="home", currency="EUR",
                acquired_on=date(2020, 1, 15), acquisition_price=Decimal("100000"),
                model="index", series_id=series.id,
            )  # fmt: skip
            loan = m.Loan(
                name="Invented loan", purpose="mortgage", currency="EUR",
                principal=Decimal("50000"), signed_on=date(2025, 1, 1),
                first_payment_on=date(2025, 2, 1), n_payments=120, frequency="monthly",
                system="french", day_count="30_360", rate_type="fixed",
                initial_rate_pct=Decimal("2.5"),
            )  # fmt: skip
            item = m.PlannedItem(
                direction="expense", name="Invented charge", amount=Decimal("42.10"),
                currency="EUR", category_id=category, account_id=account, first_due=DAY,
                recurrence="monthly", tracked_from=DAY, active=True, amount_kind="fixed",
                origin="manual",
            )  # fmt: skip
            s.add(m.Portfolio(id=1, name="Cartera inventada", reference_id=1))
            s.add_all([asset, loan, item])
            s.flush()
            match = m.MovementMatch(
                kind="transfer", status="dismissed", first_id=movements[1].id,
                second_id=movements[2].id, created_by="test",
            )  # fmt: skip
            s.add(match)
            s.flush()
            movements[3].category_id = category
            movements[3].category_source = "manual"
            movements[3].category_suggested = True
            s.add_all(
                [
                    m.AccountHolder(
                        account_id=account, holder_id=holder.id, share_pct=Decimal(100)
                    ),
                    m.AssetHolder(asset_id=asset.id, holder_id=holder.id, share_pct=Decimal(100)),
                    m.AssetValuation(
                        asset_id=asset.id, on_date=DAY, value=Decimal("120000"), origin="appraisal"
                    ),
                    m.ValueIndex(
                        series_id=series.id, on_date=DAY, value=Decimal("101.5"), origin="manual"
                    ),
                    m.LoanHolder(loan_id=loan.id, holder_id=holder.id, share_pct=Decimal(100)),
                    m.LoanAsset(loan_id=loan.id, asset_id=asset.id),
                    m.LoanRatePeriod(
                        loan_id=loan.id, effective_from=DAY, kind="rate", value_pct=Decimal("2.5")
                    ),
                    m.LoanEvent(
                        loan_id=loan.id, kind="prepayment", on_date=DAY, amount=Decimal(1000),
                        mode="reduce_term",
                    ),
                    m.LoanPaymentLink(
                        loan_id=loan.id, kind="installment", seq=1, due_on=DAY,
                        movement_id=movements[4].id, status="dismissed", created_by="test",
                    ),
                    m.LoanCost(
                        id=1, loan_id=loan.id, kind="opening_fee", on_date=DAY, amount=Decimal(600)
                    ),
                    m.LoanCostMovement(movement_id=movements[4].id, cost_id=1),
                    m.Advance(id=1, name="Encargo inventado", currency="EUR"),
                    m.AdvanceItem(movement_id=movements[5].id, advance_id=1, own_amount=Decimal(2)),
                    m.BudgetLine(
                        direction="expense", kind="contingency", amount=Decimal(50),
                        origin="proposed", valid_from=DAY.replace(day=1),
                    ),
                    m.BudgetLine(
                        category_id=category, direction="expense", kind="total",
                        amount=Decimal(400), origin="edited", valid_from=DAY.replace(day=1),
                    ),
                    m.BudgetLine(
                        category_id=category, direction="expense", kind="month",
                        amount=Decimal(450), origin="edited", valid_from=DAY.replace(day=1),
                    ),
                    m.BudgetOneOff(
                        id=1, name="Viaje inventado", month=DAY.replace(day=1), amount=Decimal(600)
                    ),
                    m.BudgetOneOffMovement(movement_id=movements[5].id, one_off_id=1),
                    m.BudgetSpecial(
                        category_id=category, direction="expense", month_of_year=12,
                        amount=Decimal(300), state="possible", valid_from=DAY.replace(day=1),
                    ),
                    m.BudgetMonth(month=DAY.replace(day=1)),
                    m.BudgetMonthLine(
                        month=DAY.replace(day=1), kind="category", category_id=category,
                        direction="expense", receipts=Decimal(1), usual=Decimal(2),
                        special=Decimal(3), total=Decimal(6),
                    ),
                    m.RecurringAnswer(
                        direction="expense", group_kind="text", group_key="1" * 64, currency="EUR",
                        answer="keep", amount=Decimal("9.99"), answered_on=DAY,
                    ),
                    m.ObservationDismissal(kind="growth", subject="7", amount=Decimal(40)),
                    m.AccountUpToDate(account_id=account, on_date=DAY),
                    m.ReferencePart(
                        reference_id=1, instrument_id=instrument, weight_pct=Decimal(100)
                    ),
                    m.PortfolioPosition(
                        account_id=account, instrument_id=instrument, portfolio_id=1
                    ),
                    m.PortfolioTarget(
                        portfolio_id=1, instrument_id=instrument, target_pct=Decimal(100)
                    ),
                    m.AccountBrokerFee(account_id=account, fixed=Decimal(3)),
                    m.PlannedLink(
                        item_id=item.id, due_on=DAY, movement_id=movements[5].id,
                        status="dismissed", created_by="test",
                    ),
                    m.ForecastDismissal(
                        direction="expense", group_kind="category", group_key=str(category),
                        created_by="test",
                    ),
                    m.MovementMatchLeg(
                        match_id=match.id, movement_id=movements[1].id, role="out", ordinal=0,
                        weight=Decimal(1), value_source="declared",
                    ),
                    m.Deposit(
                        account_id=account, open_movement_id=movements[6].id, currency="EUR",
                        principal=Decimal("10000"), opened_on=date(2026, 1, 10),
                        matures_on=date(2027, 1, 10), rate_pct=Decimal("3"),
                        gross_interest=Decimal("300"), withholding_pct=Decimal("19"),
                        created_by="test",
                    ),
                    m.InterestLink(
                        interest_movement_id=movements[7].id,
                        charge_movement_id=movements[8].id, created_by="test",
                    ),
                    m.CategoryRule(
                        priority=10, field="description", op="contains", value="invented",
                        category_id=category,
                    ),
                    m.HaUser(
                        ha_user_id=HA_VIEWER_ID, ha_username="invented-ha-viewer",
                        display_name="Invented", assigned_role="viewer", first_seen_at=NOW,
                        last_seen_at=NOW,
                    ),
                    m.HaUser(
                        ha_user_id="a" * 32, ha_username="invented-admin",
                        bound_admin_name="invented-admin", first_seen_at=NOW, last_seen_at=NOW,
                    ),
                    m.HaGrant(ha_username="invented-later", role="viewer", created_by="test"),
                    m.InstrumentAlias(
                        instrument_id=instrument, alias="Invented alias", profile_id=profile
                    ),
                    m.InstrumentPriceSource(
                        instrument_id=instrument, provider="eodhd", provider_symbol="INVENTED.XX",
                        priority=1, enabled=True,
                    ),
                    m.ProviderUsage(provider="eodhd", on_date=DAY, requests=3),
                    m.FxRate(currency="USD", on_date=DAY, per_eur=Decimal("1.0850"), source="ecb"),
                    m.PriceReplaced(
                        batch_id=batch, instrument_id=instrument, on_date=DAY,
                        price=Decimal("10.5"), currency="EUR", source="provider", fetched_at=NOW,
                    ),
                    m.ImportRow(batch_id=batch, sheet_index=1, row_number=1, status="ignored"),
                    m.ImportGridRow(
                        batch_id=batch, sheet_index=1, row_key=1, position=1, origin="inserted",
                        cells='["invented"]',
                    ),
                    m.ImportEditTombstone(
                        batch_id=batch, kind="cash", fp="a" * 64, reason="deleted"
                    ),
                    m.ImportSameRow(
                        batch_id=batch, account_id=account, dedupe_key="b" * 64, kept_key="c" * 64
                    ),
                    m.CounterpartyGroup(id=1, name="Comercio Inventado"),
                    m.CounterpartyGroupKey(text_key="d" * 64, group_id=1),
                    m.CounterpartyDismissal(key_a="e" * 64, key_b="f" * 64),
                    m.DailyAccountValue(
                        account_id=account, on_date=DAY, value_base=Decimal(1),
                        cost_base=Decimal(1), flags=0,
                    ),
                    m.DailyFlow(on_date=DAY, to_account_id=account, value_base=Decimal(5)),
                    # no provider is on: the daily job of a restarted app reaches nobody
                    m.Setting(key="providers_enabled", value="[]"),
                    m.Setting(key="deposit_withholding_pct", value='"19"'),
                    m.Setting(key="category_suggestions", value="true"),
                ]
            )  # fmt: skip
    finally:
        engine.dispose()
    (data / "install_id").write_text("0123456789abcdef", "utf-8")
    (data / "options.json").write_text('{"admins": ["invented-admin"]}', "utf-8")
    (data / "tls").mkdir(mode=0o700, exist_ok=True)
    (data / "tls" / "cert.pem").write_text("invented certificate\n", "utf-8")
    (data / "tls" / "key.pem").write_text("invented key\n", "utf-8")
    (data / "tmp").mkdir(mode=0o700, exist_ok=True)
    (data / "tmp" / "upload.part").write_bytes(b"left over")


# ------------------------------------------------------------------------- what is compared


def digest(db: Path) -> dict[str, tuple[int, str]]:
    """Table -> (row count, digest of every column of every row, in a stable order)."""
    with closing(sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True)) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        names = [
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        ]
        dump = sorted(conn.iterdump())  # one INSERT statement per row, every column
    out = {}
    for name in names:
        rows = [line for line in dump if line.startswith(f'INSERT INTO "{name}" VALUES(')]
        out[name] = (len(rows), hashlib.sha256("\n".join(rows).encode()).hexdigest())
    return out


def files(data: Path) -> dict[str, str]:
    """Every file of ``/data`` except the database and ``tmp/``."""
    out = {}
    for path in sorted(data.rglob("*")):
        rel = path.relative_to(data).as_posix()
        if path.is_file() and not rel.startswith(("caudal.db", "tmp/", "snapshot/")):
            out[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    return out


# --------------------------------------------------------------------------- the Supervisor


def supervisor_backup(data: Path, archive: Path, excludes: list[str] | None = None) -> None:
    patterns = ADDON_CONFIG["backup_exclude"] if excludes is None else excludes

    def keep(info: tarfile.TarInfo) -> tarfile.TarInfo | None:
        full = PurePath(data) / PurePath(info.name).relative_to("data")
        return None if any(full.match(p) for p in patterns) else info

    with tarfile.open(archive, "w:gz") as tar:
        tar.add(data, arcname="data", filter=keep)


def supervisor_restore(archive: Path, root: Path) -> Path:
    """The Supervisor empties ``/data`` and extracts the archive: here, a new directory."""
    root.mkdir()
    with tarfile.open(archive) as tar:
        tar.extractall(root, filter="tar")
    return root / "data"
