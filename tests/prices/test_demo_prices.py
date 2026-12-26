"""Phase 2 on the demo (criteria 1, 2, 6): automatic prices from recorded synthetic responses.

The demo ledger (invented; QZ ISIN and tickers) is loaded into a database without prices or
exchange rates. A fake market answers in the format of each implemented provider (EODHD for
funds, Yahoo for ETF, ETC and stocks, ECB for rates) from the demo's own series. No network.
"""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.calc import Calculator, account_day_rows
from app.core.types import SYSTEM_ACTOR, MovementType
from app.db import models as m
from app.db.repository import DailyAccountValueRow, SqlLedgerRepository
from app.prices import settings as cfg
from app.prices.price_csv import PriceCsvImporter
from app.prices.service import SqlPriceService, business_days
from app.prices.types import ApiKey
from tests.integration.demo_ledger import build_ledger, generate
from tests.prices.fakes import FakeMarket, Series

SEED = 42


class Keys:
    def get(self, provider: str) -> ApiKey | None:
        return ApiKey("demo-key-0123456789") if provider == "eodhd" else None


@pytest.fixture(scope="module")
def demo(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict[str, Any]]:
    out = tmp_path_factory.mktemp("demo")
    ledger, _ = generate(out, SEED)
    return out, ledger


def _date(v: str | None) -> date | None:
    return None if v is None else date.fromisoformat(v)


def _dec(v: str | None) -> Decimal | None:
    return None if v is None else Decimal(v)


def load(factory: sessionmaker[Session], data: dict[str, Any]) -> None:
    """Load the canonical demo ledger (no prices, no rates) with the same ids."""
    with factory.begin() as s:
        s.add(m.Setting(key="base_currency", value=f'"{data["base_currency"]}"'))
        for i in data["institutions"]:
            s.add(m.Institution(id=i["id"], name=i["name"], country=i["country"]))
        for h in data["holders"]:
            s.add(
                m.Holder(id=h["id"], display_name=h["display_name"], sensor_slug=h["sensor_slug"])
            )
        s.flush()
        for a in data["accounts"]:
            s.add(
                m.Account(
                    id=a["id"],
                    institution_id=a["institution_id"],
                    name=a["name"],
                    type=m.AccountType(a["type"]),
                    currency=a["currency"],
                    cash_tracking=a["cash_tracking"],
                    counts_as_liquidity=a["counts_as_liquidity"],
                    maturity_on=_date(a["maturity_on"]),
                )
            )
        s.flush()
        for a in data["accounts"]:
            if a["settlement_account_id"] is not None:
                s.get(m.Account, a["id"]).settlement_account_id = a["settlement_account_id"]  # type: ignore[union-attr]
            for h in a["holders"]:
                s.add(
                    m.AccountHolder(
                        account_id=a["id"],
                        holder_id=h["holder_id"],
                        share_pct=Decimal(h["share_pct"]),
                    )
                )
        for i in data["instruments"]:
            s.add(
                m.Instrument(
                    id=i["id"],
                    isin=i["isin"],
                    ticker=i["ticker"],
                    name=i["name"],
                    kind=i["kind"],
                    asset_class=i["asset_class"],
                    currency=i["currency"],
                )
            )
        s.flush()
        for mv in data["movements"]:
            s.add(
                m.Movement(
                    id=mv["id"],
                    account_id=mv["account_id"],
                    instrument_id=mv["instrument_id"],
                    type=MovementType(mv["type"]),
                    trade_date=date.fromisoformat(mv["trade_date"]),
                    seq=mv["seq"],
                    units=_dec(mv["units"]),
                    price=_dec(mv["price"]),
                    amount=Decimal(mv["amount"]),
                    currency=mv["currency"],
                    amount_base=_dec(mv["amount_base"]),
                    cash_account_id=mv["cash_account_id"],
                    fee=_dec(mv["fee"]),
                    tax=_dec(mv["tax"]),
                    cost_override=_dec(mv["cost_override"]),
                    split_from=mv.get("split_from"),
                    split_to=mv.get("split_to"),
                    origin=m.MovementOrigin.MANUAL,
                )
            )
        s.flush()
        for mv in data["movements"]:
            if mv["transfer_peer_id"] is not None:
                s.get(m.Movement, mv["id"]).transfer_peer_id = mv["transfer_peer_id"]  # type: ignore[union-attr]


def provider_for(kind: str) -> str:
    return "eodhd" if kind == "fund" else "yahoo"


def market(data: dict[str, Any]) -> FakeMarket:
    mk = FakeMarket(today=date.fromisoformat(data["period"]["end"]))
    for i in data["instruments"]:
        series = Series(
            i["currency"],
            {date.fromisoformat(d): Decimal(p) for d, p in data["prices"][str(i["id"])]},
            name=i["name"],
            isin=i["isin"],
            ticker=i["ticker"],
        )
        if provider_for(i["kind"]) == "eodhd":
            mk.eodhd[f"{i['isin']}.EUFUND"] = series
        else:
            mk.yahoo[i["ticker"] or f"{i['isin']}.DE"] = series
    mk.fx = {
        c: {date.fromisoformat(d): Decimal(r) for d, r in rows}
        for c, rows in data["fx_rates"].items()
    }
    return mk


def setup(
    factory: sessionmaker[Session], data: dict[str, Any]
) -> tuple[SqlPriceService, FakeMarket]:
    load(factory, data)
    with factory.begin() as s:
        cfg.enable_provider(s, "eodhd", SYSTEM_ACTOR)
        cfg.enable_provider(s, "yahoo", SYSTEM_ACTOR, acknowledged=True)
    mk = market(data)
    end = date.fromisoformat(data["period"]["end"])
    svc = SqlPriceService(factory, mk.client(), Keys(), today=lambda: end)
    for i in data["instruments"]:
        provider = provider_for(i["kind"])
        cands = asyncio.run(svc.resolve_source(i["id"], provider, SYSTEM_ACTOR))
        assert len(cands) == 1, i["id"]
        svc.confirm_source(i["id"], provider, cands[0].provider_symbol, 1, SYSTEM_ACTOR)
    return svc, mk


def test_demo_instruments_get_every_business_day(
    factory: sessionmaker[Session], demo: tuple[Path, dict[str, Any]]
) -> None:
    _, data = demo
    kinds = {i["kind"] for i in data["instruments"]}
    assert {"fund", "etf", "etc", "stock"} <= kinds, "the demo must cover every priced kind"
    svc, mk = setup(factory, data)
    end = date.fromisoformat(data["period"]["end"])
    report = asyncio.run(svc.refresh(end))
    assert report.failures == {}
    first: dict[int, date] = {}
    for mv in data["movements"]:
        if mv["instrument_id"] is not None:
            d = date.fromisoformat(mv["trade_date"])
            first[mv["instrument_id"]] = min(d, first.get(mv["instrument_id"], d))
    with factory() as s:
        for ins_id, start in first.items():
            got = {
                p.on_date: p.price
                for p in s.scalars(select(m.Price).where(m.Price.instrument_id == ins_id))
            }
            expected = {date.fromisoformat(d): Decimal(p) for d, p in data["prices"][str(ins_id)]}
            days = business_days(start, end)
            gap = 0
            for d in days:
                gap = 0 if d in got else gap + 1
                assert gap <= 5, (ins_id, d)
            for d, p in got.items():
                assert p == expected[d]
                assert d >= start
            assert not any(
                pp.needs_review
                for pp in s.scalars(select(m.Price).where(m.Price.instrument_id == ins_id))
            )
        fx = {(r.currency, r.on_date): r.per_eur for r in s.scalars(select(m.FxRate))}
    first_any = min(date.fromisoformat(mv["trade_date"]) for mv in data["movements"])
    for c, rows in data["fx_rates"].items():
        for d, r in rows:
            if date.fromisoformat(d) >= first_any:
                assert fx[(c, date.fromisoformat(d))] == Decimal(r)
    # one request per source plus one for the exchange rates
    assert mk.count("data-api.ecb.europa.eu") == 1

    # criterion 2: a second run adds nothing
    with factory() as s:
        before = s.scalar(select(func.count()).select_from(m.Price))
    asyncio.run(svc.refresh(end))
    with factory() as s:
        assert s.scalar(select(func.count()).select_from(m.Price)) == before


def test_cache_rebuilt_after_refresh_matches_on_the_fly(
    factory: sessionmaker[Session], demo: tuple[Path, dict[str, Any]]
) -> None:
    """Criterion 6, plus: provider prices value the demo exactly as the canonical ledger."""
    _, data = demo
    svc, _ = setup(factory, data)
    end = date.fromisoformat(data["period"]["end"])
    asyncio.run(svc.refresh(end))
    start = end - timedelta(days=60)
    repo = SqlLedgerRepository(factory)
    from_db = account_day_rows(Calculator(repo.load(end)), start, end)
    from_json = account_day_rows(Calculator(build_ledger(data)), start, end)
    assert from_db == from_json

    def store(rows: list[Any]) -> None:
        repo.write_daily_values(
            [
                DailyAccountValueRow(r.account_id, r.on_date, r.value_base, r.cost_base, r.flags)
                for r in rows
            ]
        )

    store(from_db)
    mid = end - timedelta(days=20)
    accounts = frozenset(a["id"] for a in data["accounts"])
    repo.invalidate_cache(accounts, mid)
    store(account_day_rows(Calculator(repo.load(end)), mid, end))
    with factory() as s:
        cached = sorted(
            (r.account_id, r.on_date, r.value_base, r.cost_base, r.flags)
            for r in s.scalars(select(m.DailyAccountValue))
        )
    q = Decimal("0.0001")
    fresh = sorted(
        (r.account_id, r.on_date, r.value_base.quantize(q), r.cost_base.quantize(q), r.flags)
        for r in from_json
    )
    assert cached == fresh


def test_demo_fixed_format_price_csv_imports(
    factory: sessionmaker[Session], demo: tuple[Path, dict[str, Any]]
) -> None:
    out, data = demo
    load(factory, data)
    raw = (out / "precios_diarios.csv").read_bytes()
    imp = PriceCsvImporter(factory)
    pv = imp.preview(raw, "precios_diarios.csv", SYSTEM_ACTOR)
    assert pv.counts["error"] == 0
    assert pv.can_commit
    res = imp.commit(pv.batch_id, SYSTEM_ACTOR)
    assert res["new"] == pv.counts["ok"]
