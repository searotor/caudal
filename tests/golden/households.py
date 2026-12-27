"""The two invented households of the figures snapshot, and how they get into a database.

The small one is the seed 42 demo (`demo/generate.py`) plus a deposit pair, a loan, two assets and
some planned items, which its files do not carry. The large one is `demo/large.py`. Both are
written straight from their canonical document (`demo/LEDGER_FORMAT.md`), without importers: the
importers have snapshots of their own. All data is invented.
"""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import insert, select, update
from sqlalchemy.orm import Session

from app.core.textnorm import normalize_text
from app.core.types import Actor, MovementType, Role
from app.db import models as m
from app.db.audit import acting_as
from app.db.engine import create_db_engine, make_session_factory, upgrade_to_head
from app.forecast.service import ForecastService
from app.imports.match_original import MatchOriginal, MatchOriginalGroupLeg
from app.imports.transfer_groups import legs_key
from app.wealth.links import LoanLinksService

REPO = Path(__file__).resolve().parents[2]
ADMIN = Actor(kind="user", id="1", role=Role.ADMIN)
SECRET = b"k" * 32
SMALL_TODAY = date(2025, 12, 31)
WRITTEN_AT = "2026-01-01T00:00:00.000Z"
Document = dict[str, Any]


def _module(name: str) -> Any:
    """A module of `demo/`: scripts that import each other by name, not a package."""
    path = str(REPO / "demo")
    if path not in sys.path:
        sys.path.insert(0, path)
    return __import__(name)


def large_document(**size: int) -> tuple[Document, date]:
    large = _module("large")
    return large.build(**size), large.END


def small_document(out: Path) -> tuple[Document, date]:
    """The demo generated in `out`, with its rules applied and its declared positions."""
    subprocess.run(  # noqa: S603 - trusted: this interpreter and the repository's own script
        [sys.executable, str(REPO / "demo" / "generate.py"), "--out", str(out), "--seed", "42"],
        check=True,
        capture_output=True,
    )
    doc: Document = json.loads((out / "ledger" / "demo-ledger.json").read_text("utf-8"))
    assigned = json.loads((out / "expected" / "cashflow_monthly.json").read_text("utf-8"))
    for movement in doc["movements"]:
        movement["category"] = assigned["assignments"].get(str(movement["id"]))
    doc["rules"] = yaml.safe_load((REPO / "demo" / "rules.yaml").read_text("utf-8"))["rules"]
    doc["snapshots"] = _declared(doc, out)
    _add_wealth(doc)
    return doc, SMALL_TODAY


def _declared(doc: Document, out: Path) -> list[dict[str, Any]]:
    accounts = {a["name"]: a["id"] for a in doc["accounts"]}
    instruments = {i["isin"]: i["id"] for i in doc["instruments"]}
    found = []
    for day in ("2024-12-31", "2025-12-31"):
        path = out / "expected" / "imports" / f"posiciones_{day}.xlsx.json"
        sheets = json.loads(path.read_text("utf-8"))
        for cash in sheets["cash"]:
            lines = [
                {
                    "instrument_id": instruments[p["isin"]],
                    "units": p["units"],
                    "price": None,
                    "value": p["value"],
                }
                for p in sheets["positions"]
                if p["sheet"] == cash["sheet"]
            ]
            found.append(
                {
                    "account_id": accounts[cash["sheet"]],
                    "as_of": day,
                    "positions": lines,
                    "cash": cash["value"],
                }
            )
    # one that does not match, in the account with the wealth movements
    found.append({"account_id": 7, "as_of": "2025-06-30", "positions": [], "cash": "1.0000"})
    return found


def _add_wealth(doc: Document) -> None:
    """Movements and cards in account 7 (a current account of the ledger-only scenario)."""
    ident = max(x["id"] for x in doc["movements"])
    empty = dict.fromkeys(doc["movements"][0])

    def add(kind: str, day: str, amount: str, text: str, category: str | None = None) -> int:
        nonlocal ident
        ident += 1
        doc["movements"].append(
            {
                **empty, "id": ident, "account_id": 7, "type": kind, "trade_date": day, "seq": 50,
                "amount": amount, "currency": "EUR", "description": text, "category": category,
            }
        )  # fmt: skip
        return ident

    # 12,000 at 3 % over 24 French installments: 515.77 each
    for k in range(23):
        day = date(2024 + k // 12, k % 12 + 1, 10).isoformat()
        add("withdrawal", day, "-515.7700", "Cuota prestamo inventado")
    first = add("withdrawal", "2024-02-01", "-3000.0000", "Apertura deposito inventado")
    closed = add("contribution", "2025-02-03", "3072.9000", "Vencimiento deposito inventado")
    second = add("withdrawal", "2025-02-10", "-3000.0000", "Apertura deposito inventado")

    def deposit(opened: int, close: int | None, on: str, until: str) -> dict[str, Any]:
        return {
            "account_id": 7, "open": opened, "close": close, "principal": "3000.0000",
            "opened_on": on, "matures_on": until, "rate_pct": "3.0000",
            "gross_interest": "90.0000", "withholding_pct": "19.0000",
        }  # fmt: skip

    doc["deposits"] = [
        deposit(first, closed, "2024-02-01", "2025-02-03"),
        deposit(second, None, "2025-02-10", "2026-02-10"),
    ]
    doc["loans"] = [
        {
            "name": "Prestamo inventado", "purpose": "vehicle", "currency": "EUR",
            "principal": "12000.0000", "n_payments": 24, "frequency": "monthly",
            "system": "french", "day_count": "30_360", "rate_type": "fixed",
            "initial_rate_pct": "3.0000", "signed_on": "2023-12-10",
            "first_payment_on": "2024-01-10", "charge_account_id": 7, "asset": 1,
        }
    ]  # fmt: skip
    doc["assets"] = [
        {
            "name": "Trastero inventado", "asset_class": "real_estate", "subtype": "storage",
            "acquired_on": "2021-04-01", "acquisition_price": "9000.0000", "model": "index",
            "valuations": [["2023-07-01", "9900.0000"]],
        },
        {
            "name": "Coche inventado", "asset_class": "vehicle", "subtype": "car",
            "acquired_on": "2023-12-10", "acquisition_price": "15000.0000",
            "model": "fixed_rate", "annual_rate_pct": "-15.0000", "valuations": [],
        },
    ]  # fmt: skip
    doc["index"] = [
        [date(2021 + k // 12, k % 12 + 1, 1).isoformat(), f"{100 + k}.500000"] for k in range(60)
    ]
    doc["planned_items"] = [
        {
            "direction": direction, "name": name, "amount": amount, "currency": "EUR",
            "first_due": first_due, "recurrence": recurrence, "months": None,
            "account_id": account, "category": category,
        }
        for direction, name, amount, first_due, recurrence, account, category in (
            ("income", "Nomina prevista", "2000.0000", "2025-01-27", "monthly", 1,
             "income.salary"),
            ("expense", "Seguro previsto", "310.0000", "2026-03-15", "yearly", 1,
             "expense.insurance"),
            ("expense", "Viaje inventado", "900.0000", "2026-07-01", "none", None, None),
        )
    ]  # fmt: skip


# --------------------------------------------------------------------------- writing


def _dec(value: str | None) -> Decimal | None:
    return None if value is None else Decimal(value)


def _day(value: str | None) -> date | None:
    return None if value is None else date.fromisoformat(value)


def write_database(doc: Document, path: Path, today: date) -> None:
    """A migrated database with the whole document in it."""
    engine = create_db_engine(path)
    try:
        upgrade_to_head(engine)
        factory = make_session_factory(engine)
        with acting_as(ADMIN), factory.begin() as s:
            _masters(s, doc)
            _market(s, doc)
            categories: dict[str | None, int] = {
                c.system_key: c.id for c in s.scalars(select(m.Category)) if c.system_key
            }
            _movements(s, doc, lambda code: None if code is None else categories[code])
            _wealth(s, doc, lambda code: None if code is None else categories[code])
        # the links are written by the services themselves, up to the last year: the rest stay as
        # proposals of the screens
        loan_links = LoanLinksService(factory, today=lambda: today)
        for year in range(int(doc["period"]["start"][:4]), today.year):
            loan_links.apply_all(ADMIN, date(year, 1, 1), date(year, 12, 31))
        forecast = ForecastService(factory, secret=SECRET, today=lambda: today)
        forecast.apply_all(date(today.year, 1, 1), date(today.year, 6, 30), ADMIN)
    finally:
        engine.dispose()


def _masters(s: Session, doc: Document) -> None:
    s.add(m.Setting(key="default_country", value='"ES"'))
    for i in doc["institutions"]:
        s.add(m.Institution(id=i["id"], name=i["name"], country=i["country"]))
    for h in doc["holders"]:
        s.add(m.Holder(id=h["id"], display_name=h["display_name"], sensor_slug=h["sensor_slug"]))
    for i in doc["instruments"]:
        s.add(m.Instrument(**i))
    s.flush()
    for a in doc["accounts"]:
        values = {k: v for k, v in a.items() if k not in ("holders", "type", "maturity_on")}
        s.add(
            m.Account(**values, type=m.AccountType(a["type"]), maturity_on=_day(a["maturity_on"]))
        )
        s.flush()
        for h in a["holders"]:
            s.add(
                m.AccountHolder(
                    account_id=a["id"],
                    holder_id=h["holder_id"],
                    share_pct=Decimal(h["share_pct"]),
                )
            )


def _market(s: Session, doc: Document) -> None:
    currency = {i["id"]: i["currency"] for i in doc["instruments"]}
    s.execute(
        insert(m.Price),
        [
            {
                "instrument_id": int(i), "on_date": date.fromisoformat(d), "price": Decimal(p),
                "currency": currency[int(i)], "source": m.PriceSourceKind.MANUAL,
                "fetched_at": WRITTEN_AT,
            }
            for i, series in doc["prices"].items()
            for d, p in series
        ],
    )  # fmt: skip
    s.execute(
        insert(m.FxRate),
        [
            {
                "currency": code, "on_date": date.fromisoformat(d), "per_eur": Decimal(rate),
                "source": m.FxSource.ECB,
            }
            for code, series in doc["fx_rates"].items()
            for d, rate in series
        ],
    )  # fmt: skip


_AMOUNTS = ("units", "price", "amount", "amount_base", "fee", "tax", "cost_override")
_AS_THEY_ARE = (
    "id", "account_id", "instrument_id", "seq", "currency", "cash_account_id", "split_from",
    "split_to", "description", "counterparty",
)  # fmt: skip


def _movements(s: Session, doc: Document, category: Callable[[str | None], int | None]) -> None:
    rows = []
    for x in doc["movements"]:
        category_id = category(x.get("category"))
        rows.append(
            {k: x.get(k) for k in _AS_THEY_ARE}
            | {k: _dec(x.get(k)) for k in _AMOUNTS}
            | {
                "type": MovementType(x["type"]),
                "trade_date": date.fromisoformat(x["trade_date"]),
                "value_date": _day(x.get("value_date")),
                "origin": m.MovementOrigin.MANUAL,
                "category_id": category_id,
                "category_source": None if category_id is None else m.CategorySource.MANUAL,
            }
        )
    s.execute(insert(m.Movement), rows)
    s.execute(
        update(m.Movement),
        [
            {"id": x["id"], "transfer_peer_id": x["transfer_peer_id"]}
            for x in doc["movements"]
            if x["transfer_peer_id"] is not None
        ],
    )
    for group in doc.get("groups", ()):
        _group(s, group)
    codes = {"CC01": 1, "AH01": 2, "TC01": 6, None: None}
    for rule in doc.get("rules", ()):
        s.add(
            m.CategoryRule(
                priority=rule["priority"],
                field=m.RuleField(rule["field"]),
                op=m.RuleOp(rule["op"]),
                value=normalize_text(rule["value"]),
                sign=m.RuleSign(rule["sign"]),
                account_id=codes[rule["account"]],
                category_id=category(rule["category"]),
            )
        )
    for snapshot in doc["snapshots"]:
        _snapshot(s, snapshot, {a["id"]: a["currency"] for a in doc["accounts"]})


def _group(s: Session, group: dict[str, Any]) -> None:
    ids = [group["single"], *(leg for leg, _weight in group["many"])]
    original = MatchOriginal(group=[MatchOriginalGroupLeg(id=i, cost_override=None) for i in ids])
    row = m.MovementMatch(
        kind=m.MatchKind.SECURITY_TRANSFER,
        status=m.MatchStatus.APPLIED,
        first_id=group["single"],
        original=original.model_dump_json(),
        created_by="user:1",
        shape="one_to_many",
        quality="near",
        compare_currency="EUR",
        residual=Decimal(group["residual"]),
        legs_key=legs_key(ids),
    )
    s.add(row)
    s.flush()
    for ordinal, (ident, weight) in enumerate([[group["single"], group["own"]], *group["many"]]):
        s.add(
            m.MovementMatchLeg(
                match_id=row.id,
                movement_id=ident,
                role="in" if ordinal else "out",
                ordinal=ordinal,
                weight=Decimal(weight),
                value_source="estimated",
            )
        )


def _snapshot(s: Session, snapshot: dict[str, Any], currency: dict[int, str]) -> None:
    account_id = snapshot["account_id"]
    row = m.PositionSnapshot(
        account_id=account_id, as_of=date.fromisoformat(snapshot["as_of"]), complete=True
    )
    s.add(row)
    s.flush()
    lines = [*snapshot["positions"], {"instrument_id": None, "value": snapshot["cash"]}]
    for line in lines:
        s.add(
            m.DeclaredPosition(
                snapshot_id=row.id,
                instrument_id=line["instrument_id"],
                units=_dec(line.get("units")),
                price=_dec(line.get("price")),
                value=_dec(line["value"]),
                currency=currency[account_id],
            )
        )


def _wealth(s: Session, doc: Document, category: Callable[[str | None], int | None]) -> None:
    series = m.ValueSeries(
        source=m.IndexSource.MANUAL,
        code="golden",
        name="Indice inventado",
        frequency=m.IndexFrequency.MONTHLY,
        confirmed_by="user:1",
    )
    s.add(series)
    s.flush()
    for day, value in doc["index"]:
        s.add(
            m.ValueIndex(
                series_id=series.id,
                on_date=date.fromisoformat(day),
                value=Decimal(value),
                origin=m.IndexOrigin.MANUAL,
            )
        )
    assets = []
    for a in doc["assets"]:
        row = m.Asset(
            name=a["name"],
            asset_class=m.AssetClass(a["asset_class"]),
            subtype=m.AssetSubtype(a["subtype"]),
            currency="EUR",
            acquired_on=date.fromisoformat(a["acquired_on"]),
            acquisition_price=Decimal(a["acquisition_price"]),
            model=m.ValuationModelKind(a["model"]),
            series_id=series.id if a["model"] == "index" else None,
            annual_rate_pct=_dec(a.get("annual_rate_pct")),
        )
        s.add(row)
        s.flush()
        assets.append(row.id)
        for h in (1, 2):
            s.add(m.AssetHolder(asset_id=row.id, holder_id=h, share_pct=Decimal(50)))
        for day, value in a["valuations"]:
            s.add(
                m.AssetValuation(
                    asset_id=row.id,
                    on_date=date.fromisoformat(day),
                    value=Decimal(value),
                    origin=m.ValuationOrigin.APPRAISAL,
                )
            )
    for x in doc["loans"]:
        loan = m.Loan(
            name=x["name"],
            purpose=m.LoanPurpose(x["purpose"]),
            currency=x["currency"],
            principal=Decimal(x["principal"]),
            signed_on=date.fromisoformat(x["signed_on"]),
            first_payment_on=date.fromisoformat(x["first_payment_on"]),
            n_payments=x["n_payments"],
            frequency=m.LoanFrequency(x["frequency"]),
            system=m.LoanSystem(x["system"]),
            day_count=m.LoanDayCount(x["day_count"]),
            rate_type=m.LoanRateType(x["rate_type"]),
            initial_rate_pct=Decimal(x["initial_rate_pct"]),
            charge_account_id=x["charge_account_id"],
            include_in_forecast=True,
        )
        s.add(loan)
        s.flush()
        s.add(m.LoanAsset(loan_id=loan.id, asset_id=assets[x["asset"]]))
        for h in (1, 2):
            s.add(m.LoanHolder(loan_id=loan.id, holder_id=h, share_pct=Decimal(50)))
    for d in doc["deposits"]:
        s.add(
            m.Deposit(
                account_id=d["account_id"],
                open_movement_id=d["open"],
                close_movement_id=d["close"],
                currency="EUR",
                principal=Decimal(d["principal"]),
                opened_on=date.fromisoformat(d["opened_on"]),
                matures_on=date.fromisoformat(d["matures_on"]),
                rate_pct=Decimal(d["rate_pct"]),
                gross_interest=Decimal(d["gross_interest"]),
                withholding_pct=Decimal(d["withholding_pct"]),
                created_by="user:1",
            )
        )
    for p in doc["planned_items"]:
        due = date.fromisoformat(p["first_due"])
        s.add(
            m.PlannedItem(
                direction=m.PlannedDirection(p["direction"]),
                name=p["name"],
                amount=Decimal(p["amount"]),
                currency=p["currency"],
                category_id=category(p["category"]),
                account_id=p["account_id"],
                first_due=due,
                recurrence=m.Recurrence(p["recurrence"]),
                months=p["months"],
                tracked_from=due,
                active=True,
            )
        )
