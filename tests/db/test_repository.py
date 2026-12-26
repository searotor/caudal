from __future__ import annotations

from datetime import date
from decimal import Context
from decimal import Decimal as D

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.calc.model import FxMissing
from app.core.types import MOVEMENT_DAY_ORDER, MovementType
from app.db import models as m
from app.db.repository import (
    DailyAccountValueRow,
    DailyFlowRow,
    SqlLedgerRepository,
)
from tests.db import factories as f

T = MovementType


@pytest.fixture
def repo(factory: sessionmaker[Session]) -> SqlLedgerRepository:
    return SqlLedgerRepository(factory)


def test_empty_ledger(repo: SqlLedgerRepository) -> None:
    ledger = repo.load(date(2024, 12, 31))
    assert ledger.base_currency == "EUR"
    assert not ledger.accounts
    assert not ledger.movements
    assert ledger.prices.last_on_or_before(1, date(2024, 1, 1)) is None


def test_base_currency_setting(factory: sessionmaker[Session], repo: SqlLedgerRepository) -> None:
    with factory.begin() as s:
        s.add(m.Setting(key="base_currency", value='"USD"'))
    assert repo.load(date(2024, 1, 1)).base_currency == "USD"


def test_movement_order_per_spec(factory: sessionmaker[Session], repo: SqlLedgerRepository) -> None:
    d = date(2024, 3, 1)
    with factory.begin() as s:
        acc = f.account(s, f.institution(s))
        ins = f.instrument(s)
        # inserted in the worst order: id order is the reverse of the expected order
        f.movement(s, acc, type=T.WITHDRAWAL, trade_date=d, amount=D("-1"))
        f.movement(s, acc, type=T.FEE, trade_date=d, amount=D("-1"))
        f.movement(
            s, acc, type=T.SELL, trade_date=d, instrument_id=ins.id, units=D("-1"), amount=D("1")
        )
        f.movement(
            s,
            acc,
            type=T.BUY,
            trade_date=d,
            instrument_id=ins.id,
            units=D("1"),
            amount=D("-1"),
            seq=5,
        )
        f.movement(
            s,
            acc,
            type=T.BUY,
            trade_date=d,
            instrument_id=ins.id,
            units=D("2"),
            amount=D("-2"),
            seq=1,
        )
        f.movement(s, acc, type=T.CONTRIBUTION, trade_date=d, amount=D("9"))
        f.movement(s, acc, type=T.CONTRIBUTION, trade_date=date(2024, 2, 1), amount=D("3"))
        f.movement(s, acc, type=T.CONTRIBUTION, trade_date=date(2024, 3, 2), amount=D("4"))
    ledger = repo.load(d)
    got = [(mv.trade_date, mv.type, mv.seq) for mv in ledger.movements]
    assert got == [
        (date(2024, 2, 1), T.CONTRIBUTION, 0),
        (d, T.CONTRIBUTION, 0),
        (d, T.BUY, 1),
        (d, T.BUY, 5),
        (d, T.SELL, 0),
        (d, T.FEE, 0),
        (d, T.WITHDRAWAL, 0),
    ]  # 2024-03-02 is after `until`
    keys = [(mv.trade_date, MOVEMENT_DAY_ORDER[mv.type], mv.seq, mv.id) for mv in ledger.movements]
    assert keys == sorted(keys)
    assert all(isinstance(mv.amount, D) for mv in ledger.movements)


def test_split_loads_ratio_and_goes_first_in_its_day(
    factory: sessionmaker[Session], repo: SqlLedgerRepository
) -> None:
    """SPEC 4.3: a split carries split_from / split_to and is the first movement of its day."""
    d = date(2024, 3, 1)
    with factory.begin() as s:
        acc = f.account(s, f.institution(s))
        ins = f.instrument(s)
        f.movement(s, acc, type=T.CONTRIBUTION, trade_date=d, amount=D("5"))
        f.movement(
            s,
            acc,
            type=T.SPLIT,
            trade_date=d,
            instrument_id=ins.id,
            amount=D("0"),
            split_from=1,
            split_to=10,
            seq=9,
        )
    movements = repo.load(d).movements
    assert [mv.type for mv in movements] == [T.SPLIT, T.CONTRIBUTION]
    assert (movements[0].split_from, movements[0].split_to) == (1, 10)
    assert (movements[1].split_from, movements[1].split_to) == (None, None)


def test_same_key_orders_by_id(factory: sessionmaker[Session], repo: SqlLedgerRepository) -> None:
    with factory.begin() as s:
        acc = f.account(s, f.institution(s))
        ids = [f.movement(s, acc, amount=D(i + 1)).id for i in range(4)]
    assert [mv.id for mv in repo.load(date(2024, 1, 2)).movements] == ids


def test_accounts_instruments_shares(
    factory: sessionmaker[Session], repo: SqlLedgerRepository
) -> None:
    with factory.begin() as s:
        inst = f.institution(s)
        a = f.account(s, inst, maturity_on=None)
        h1 = m.Holder(display_name="h1", sensor_slug="h1")
        h2 = m.Holder(display_name="h2", sensor_slug="h2")
        s.add_all([h1, h2])
        s.flush()
        s.add_all(
            [
                m.AccountHolder(account_id=a.id, holder_id=h1.id, share_pct=D("33.3333")),
                m.AccountHolder(account_id=a.id, holder_id=h2.id, share_pct=D("66.6667")),
            ]
        )
        ins = f.instrument(s, kind="etf", asset_class="fixed_income")
        aid, hid1, hid2, iid = a.id, h1.id, h2.id, ins.id
    ledger = repo.load(date(2024, 1, 1))
    acc = ledger.accounts[aid]
    assert acc.shares == {hid1: D("33.3333"), hid2: D("66.6667")}
    assert acc.type == "current"
    assert acc.cash_tracking is True
    assert acc.counts_as_liquidity is True
    assert ledger.instruments[iid].kind == "etf"
    assert ledger.instruments[iid].asset_class == "fixed_income"


def test_price_series_excludes_needs_review_and_future(
    factory: sessionmaker[Session], repo: SqlLedgerRepository
) -> None:
    with factory.begin() as s:
        acc = f.account(s, f.institution(s))
        ins = f.instrument(s)
        f.movement(s, acc, instrument_id=ins.id, type=T.BUY, units=D("1"), amount=D("-1"))
        for day, price, review in [
            (date(2024, 1, 2), "10", False),
            (date(2024, 1, 5), "11", False),
            (date(2024, 1, 8), "99", True),
            (date(2024, 2, 1), "12", False),
        ]:
            s.add(
                m.Price(
                    instrument_id=ins.id,
                    on_date=day,
                    price=D(price),
                    currency="EUR",
                    source=m.PriceSourceKind.MANUAL,
                    needs_review=review,
                )
            )
        iid = ins.id
    prices = repo.load(date(2024, 1, 31)).prices
    assert prices.last_on_or_before(iid, date(2024, 1, 1)) is None
    assert prices.last_on_or_before(iid, date(2024, 1, 2)) == (date(2024, 1, 2), D("10"))
    assert prices.last_on_or_before(iid, date(2024, 1, 4)) == (date(2024, 1, 2), D("10"))
    assert prices.last_on_or_before(iid, date(2024, 1, 9)) == (date(2024, 1, 5), D("11.00000000"))
    assert prices.last_on_or_before(iid, date(2024, 6, 1)) == (
        date(2024, 1, 5),
        D("11"),
    )  # no future
    assert prices.last_on_or_before(iid + 99, date(2024, 6, 1)) is None


def _fx(s: Session, cur: str, day: date, rate: str) -> None:
    s.add(m.FxRate(currency=cur, on_date=day, per_eur=D(rate), source=m.FxSource.ECB))


def test_fx_series_eur_base(factory: sessionmaker[Session], repo: SqlLedgerRepository) -> None:
    with factory.begin() as s:
        _fx(s, "USD", date(2024, 1, 5), "1.25")  # a Friday
        _fx(s, "USD", date(2024, 1, 2), "1.00")
    fx = repo.load(date(2024, 1, 31)).fx
    assert fx.to_base("EUR", date(2024, 1, 3)) == (date(2024, 1, 3), D(1))
    assert fx.to_base("USD", date(2024, 1, 7)) == (date(2024, 1, 5), D("0.8"))
    assert fx.to_base("USD", date(2024, 1, 3)) == (date(2024, 1, 2), D(1))
    with pytest.raises(FxMissing):
        fx.to_base("USD", date(2024, 1, 1))
    with pytest.raises(FxMissing):
        fx.to_base("GBP", date(2024, 1, 7))


def test_fx_series_non_eur_base(factory: sessionmaker[Session], repo: SqlLedgerRepository) -> None:
    with factory.begin() as s:
        s.add(m.Setting(key="base_currency", value='"USD"'))
        _fx(s, "USD", date(2024, 1, 2), "1.10")
        _fx(s, "USD", date(2024, 1, 3), "1.20")
        _fx(s, "GBP", date(2024, 1, 2), "0.85")  # no GBP on the 3rd
    fx = repo.load(date(2024, 1, 31)).fx
    # d' must exist for both: the 2nd, not the 3rd
    assert fx.to_base("GBP", date(2024, 1, 3)) == (
        date(2024, 1, 2),
        Context(prec=34).divide(D("1.10"), D("0.85")),
    )
    d, r = fx.to_base("EUR", date(2024, 1, 3))
    assert (d, r) == (date(2024, 1, 3), D("1.20"))
    assert fx.to_base("USD", date(2024, 1, 3)) == (date(2024, 1, 3), D(1))
    # exact division with 34 digits
    _, r = fx.to_base("GBP", date(2024, 1, 3))
    assert len(str(r).replace(".", "")) <= 34


def test_fx_excludes_after_until(factory: sessionmaker[Session], repo: SqlLedgerRepository) -> None:
    with factory.begin() as s:
        _fx(s, "USD", date(2024, 2, 1), "1.2")
    with pytest.raises(FxMissing):
        repo.load(date(2024, 1, 31)).fx.to_base("USD", date(2024, 1, 31))


def _setup_accounts(factory: sessionmaker[Session]) -> dict[str, int]:
    """A, B (settled by S), S, C (peer transfers with A), Z (isolated)."""
    with factory.begin() as s:
        inst = f.institution(s)
        S = f.account(s, inst, name="S")
        A = f.account(
            s,
            inst,
            name="A",
            type=m.AccountType.BROKERAGE,
            cash_tracking=False,
            counts_as_liquidity=False,
            settlement_account_id=S.id,
        )
        B = f.account(
            s,
            inst,
            name="B",
            type=m.AccountType.BROKERAGE,
            cash_tracking=False,
            counts_as_liquidity=False,
            settlement_account_id=S.id,
        )
        C = f.account(
            s,
            inst,
            name="C",
            type=m.AccountType.FUND_ACCOUNT,
            cash_tracking=False,
            counts_as_liquidity=False,
        )
        Z = f.account(s, inst, name="Z")
        ins = f.instrument(s)
        out = f.movement(
            s, A, type=T.TRANSFER_OUT, instrument_id=ins.id, units=D("-1"), amount=D("0")
        )
        inn = f.movement(
            s, C, type=T.TRANSFER_IN, instrument_id=ins.id, units=D("1"), amount=D("0")
        )
        out.transfer_peer_id = inn.id
        inn.transfer_peer_id = out.id
        f.movement(s, Z, amount=D("5"))
        return {"S": S.id, "A": A.id, "B": B.id, "C": C.id, "Z": Z.id}


def test_load_scope_includes_related_accounts(
    factory: sessionmaker[Session], repo: SqlLedgerRepository
) -> None:
    ids = _setup_accounts(factory)
    got = repo.load(date(2024, 12, 31), frozenset({ids["A"]}))
    assert set(got.accounts) == {ids["A"], ids["S"], ids["B"], ids["C"]}  # not Z
    assert {mv.account_id for mv in got.movements} == {ids["A"], ids["C"]}
    assert set(repo.load(date(2024, 12, 31), frozenset({ids["Z"]})).accounts) == {ids["Z"]}
    assert set(repo.load(date(2024, 12, 31)).accounts) == set(ids.values())


def test_cash_account_link_is_followed(
    factory: sessionmaker[Session], repo: SqlLedgerRepository
) -> None:
    with factory.begin() as s:
        inst = f.institution(s)
        a = f.account(
            s,
            inst,
            name="A",
            type=m.AccountType.BROKERAGE,
            cash_tracking=False,
            counts_as_liquidity=False,
        )
        cash = f.account(s, inst, name="Cash")
        f.movement(s, a, cash_account_id=cash.id)
        aid, cid = a.id, cash.id
    assert set(repo.load(date(2024, 12, 31), frozenset({cid})).accounts) == {aid, cid}


def _seed_cache(factory: sessionmaker[Session], ids: dict[str, int]) -> None:
    repo = SqlLedgerRepository(factory)
    rows = [
        DailyAccountValueRow(ids[k], date(2024, 1, d), D("10"), D("9"), 0)
        for k in ids
        for d in (1, 10, 20)
    ]
    repo.write_daily_values(rows)
    repo.write_daily_flows(
        [
            DailyFlowRow(date(2024, 1, 10), ids["A"], ids["C"], D("3")),
            DailyFlowRow(date(2024, 1, 20), None, ids["Z"], D("4")),
            DailyFlowRow(date(2024, 1, 20), ids["Z"], None, D("1")),
        ]
    )


def test_invalidate_cache_scope_and_date(
    factory: sessionmaker[Session], repo: SqlLedgerRepository
) -> None:
    ids = _setup_accounts(factory)
    _seed_cache(factory, ids)
    repo.invalidate_cache(frozenset({ids["A"]}), date(2024, 1, 10))
    with factory() as s:
        left = {(r.account_id, r.on_date.day) for r in s.scalars(select(m.DailyAccountValue))}
        flows = {
            (r.on_date.day, r.from_account_id, r.to_account_id)
            for r in s.scalars(select(m.DailyFlow))
        }
    related = {ids["A"], ids["S"], ids["B"], ids["C"]}
    for k, acc in ids.items():
        if acc in related:
            assert {d for a, d in left if a == acc} == {1}, k  # only rows before 10 remain
        else:
            assert {d for a, d in left if a == acc} == {1, 10, 20}, k
    assert flows == {(20, None, ids["Z"]), (20, ids["Z"], None)}


def test_invalidate_cache_follows_flow_counterparties(
    factory: sessionmaker[Session], repo: SqlLedgerRepository
) -> None:
    with factory.begin() as s:
        inst = f.institution(s)
        a, b, c = (f.account(s, inst, name=n) for n in "abc")
        ids = {"a": a.id, "b": b.id, "c": c.id}
    sr = SqlLedgerRepository(factory)
    sr.write_daily_values(
        [DailyAccountValueRow(i, date(2024, 1, 5), D("1"), D("1"), 0) for i in ids.values()]
    )
    sr.write_daily_flows([DailyFlowRow(date(2024, 1, 5), ids["a"], ids["b"], D("1"))])
    repo.invalidate_cache(frozenset({ids["a"]}), date(2024, 1, 1))
    with factory() as s:
        assert {r.account_id for r in s.scalars(select(m.DailyAccountValue))} == {ids["c"]}
        assert s.scalars(select(m.DailyFlow)).all() == []


def test_write_helpers_replace_and_roundtrip(
    factory: sessionmaker[Session], repo: SqlLedgerRepository
) -> None:
    with factory.begin() as s:
        a = f.account(s, f.institution(s))
        aid = a.id
    repo.write_daily_values([DailyAccountValueRow(aid, date(2024, 1, 1), D("1.23456"), D("2"), 3)])
    repo.write_daily_values([DailyAccountValueRow(aid, date(2024, 1, 1), D("5"), D("2"), 4)])
    repo.write_daily_flows([DailyFlowRow(date(2024, 1, 1), None, aid, D("1"))])
    repo.write_daily_flows([DailyFlowRow(date(2024, 1, 1), None, aid, D("2"))])
    repo.write_daily_values([])
    repo.write_daily_flows([])
    with factory() as s:
        (v,) = s.scalars(select(m.DailyAccountValue)).all()
        assert (v.value_base, v.flags) == (D("5"), 4)
        (fl,) = s.scalars(select(m.DailyFlow)).all()
        assert fl.value_base == D("2")
        assert (
            s.scalars(select(m.AuditLog).where(m.AuditLog.object_type.like("daily%"))).all() == []
        )
