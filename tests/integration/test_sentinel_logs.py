"""Phase 1, criterion 7 (LCE-I1, LCE-R1): no sentinel value of the demo reaches the logs.

The demo ledger is stored in a real database with sentinel names, descriptions and ISINs, loaded
back through the repository and run through every calculation, with the root logger at DEBUG.
Neither the captured log output nor `audit_log` may contain any sentinel or amount.
"""

from __future__ import annotations

import logging
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.core.calc import Calculator, account_day_rows, flow_rows
from app.core.types import Scope, ScopeKind
from app.db import models as m
from app.db.datadir import prepare_data_dir
from app.db.engine import create_db_engine, make_session_factory, upgrade_to_head
from app.db.repository import DailyAccountValueRow, DailyFlowRow, SqlLedgerRepository
from app.logging import configure_logging
from tests.integration.demo_ledger import generate

SENTINEL = "SENTINELZQX"


def _isin(n: int) -> str:
    # Invented ISIN with the reserved QZ prefix and a valid check digit (demo/generate.py rule).
    body = f"QZSNT{n:06d}"
    digits = "".join(str(ord(c) - 55) if c.isalpha() else c for c in body)
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch) * (2 if i % 2 == 0 else 1)
        total += d - 9 if d > 9 else d
    return body + str((10 - total % 10) % 10)


@pytest.fixture
def restore_logging() -> object:
    root, sql = logging.getLogger(), logging.getLogger("sqlalchemy")
    handlers, level, sql_level = root.handlers[:], root.level, sql.level
    yield None
    root.handlers[:] = handlers
    root.setLevel(level)
    sql.setLevel(sql_level)


def test_sentinels_never_logged(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], restore_logging: object
) -> None:
    ledger_json, oracle = generate(tmp_path / "demo", 42)
    configure_logging(logging.DEBUG)
    logging.getLogger("sqlalchemy").setLevel(logging.DEBUG)  # worst case: SQL echo on

    paths = prepare_data_dir(tmp_path / "data")
    engine = create_db_engine(paths.db)
    upgrade_to_head(engine)
    factory = make_session_factory(engine)

    sentinels: set[str] = {SENTINEL}
    with factory.begin() as s:
        for i in ledger_json["institutions"]:
            s.add(m.Institution(id=i["id"], name=f"{SENTINEL} bank {i['id']}"))
        for h in ledger_json["holders"]:
            s.add(
                m.Holder(
                    id=h["id"], display_name=f"{SENTINEL} {h['id']}", sensor_slug=f"h{h['id']}"
                )
            )
        s.flush()
        for a in ledger_json["accounts"]:
            s.add(
                m.Account(
                    id=a["id"],
                    institution_id=a["institution_id"],
                    name=f"{SENTINEL} acc {a['id']}",
                    type=a["type"],
                    currency=a["currency"],
                    cash_tracking=a["cash_tracking"],
                    settlement_account_id=a["settlement_account_id"],
                    counts_as_liquidity=a["counts_as_liquidity"],
                    maturity_on=date.fromisoformat(a["maturity_on"]) if a["maturity_on"] else None,
                )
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
        for n, ins in enumerate(ledger_json["instruments"], start=1):
            isin = _isin(n)
            sentinels.add(isin)
            s.add(
                m.Instrument(
                    id=ins["id"],
                    isin=isin,
                    name=f"{SENTINEL} fund {n}",
                    kind=ins["kind"],
                    asset_class=ins["asset_class"],
                    currency=ins["currency"],
                )
            )
        s.flush()
        currency = {ins["id"]: ins["currency"] for ins in ledger_json["instruments"]}
        for k, series in ledger_json["prices"].items():
            for d, p in series:
                s.add(
                    m.Price(
                        instrument_id=int(k),
                        on_date=date.fromisoformat(d),
                        price=Decimal(p),
                        currency=currency[int(k)],
                        source=m.PriceSourceKind.MANUAL,
                    )
                )
        for cur, series in ledger_json["fx_rates"].items():
            for d, r in series:
                s.add(
                    m.FxRate(
                        currency=cur,
                        on_date=date.fromisoformat(d),
                        per_eur=Decimal(r),
                        source="ecb",
                    )
                )
        s.flush()
        for mv in ledger_json["movements"]:
            dec = {
                f: (Decimal(mv[f]) if mv[f] is not None else None)
                for f in ("units", "price", "amount_base", "fee", "tax", "cost_override")
            }
            s.add(
                m.Movement(
                    id=mv["id"],
                    account_id=mv["account_id"],
                    instrument_id=mv["instrument_id"],
                    type=mv["type"],
                    trade_date=date.fromisoformat(mv["trade_date"]),
                    seq=mv["seq"],
                    amount=Decimal(mv["amount"]),
                    currency=mv["currency"],
                    description=f"{SENTINEL} {mv['id']}",
                    origin=m.MovementOrigin.MANUAL,
                    **dec,
                    split_from=mv.get("split_from"),
                    split_to=mv.get("split_to"),
                )
            )
        s.flush()
        for mv in ledger_json["movements"]:
            if mv["transfer_peer_id"] is not None:
                s.get_one(m.Movement, mv["id"]).transfer_peer_id = mv["transfer_peer_id"]

    end = date.fromisoformat(oracle["as_of"])
    start = date.fromisoformat(ledger_json["period"]["start"])
    repo = SqlLedgerRepository(factory)
    calc = Calculator(repo.load(end))
    assert calc.errors == []

    scopes = [Scope(ScopeKind.HOUSEHOLD)]
    scopes += [Scope(ScopeKind.ACCOUNT, a["id"]) for a in ledger_json["accounts"]]
    scopes += [Scope(ScopeKind.HOLDER, h["id"]) for h in ledger_json["holders"]]
    scopes += [Scope(ScopeKind.INSTITUTION, i["id"]) for i in ledger_json["institutions"]]
    scopes += [Scope(ScopeKind.INSTRUMENT, i["id"]) for i in ledger_json["instruments"]]
    scopes += [Scope(ScopeKind.ASSET_CLASS, c) for c in ("equity", "fixed_income", "cash")]
    values: set[str] = set()
    for scope in scopes:
        summary = calc.summary(scope, start, end)
        calc.holdings(scope, end)
        calc.realized(scope, start, end)
        for v in (summary.value_end, summary.gain, summary.income_gross):
            if abs(v) >= 100:
                values.add(format(v.quantize(Decimal("0.01")), "f"))
    for a in ledger_json["accounts"]:
        for ins in ledger_json["instruments"]:
            calc.lots(a["id"], ins["id"], end)

    repo.write_daily_values(
        [
            DailyAccountValueRow(r.account_id, r.on_date, r.value_base, r.cost_base, r.flags)
            for r in account_day_rows(calc, start, end)
        ]
    )
    repo.write_daily_flows(
        [
            DailyFlowRow(r.on_date, r.from_account_id, r.to_account_id, r.value_base)
            for r in flow_rows(calc, start, end)
        ]
    )
    repo.invalidate_cache(frozenset({1}), date(2024, 1, 1))
    logging.getLogger("caudal.test").info("free text with %s", f"{SENTINEL} arg")

    assert values
    # Every stored movement amount and price, as they are written in the database.
    values |= {mv["amount"] for mv in ledger_json["movements"] if abs(Decimal(mv["amount"])) >= 100}
    values |= {p for series in ledger_json["prices"].values() for _, p in series}
    out = capsys.readouterr()
    captured = out.out + out.err
    assert captured  # logging was active
    for token in sentinels | values:
        assert token not in captured, "sentinel or amount leaked to logs"

    with factory() as s:
        assert s.scalar(select(func.count()).select_from(m.AuditLog)) > 0
        details = " ".join(d or "" for d in s.scalars(select(m.AuditLog.detail)))
    for token in sentinels | values:
        assert token not in details, "sentinel or amount leaked to audit_log"
