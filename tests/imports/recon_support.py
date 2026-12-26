"""Invented ledgers and snapshots for the reconciliation tests (no real data)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from app.core.calc import Calculator
from app.core.types import MovementType
from app.db import models as m
from app.db.repository import SqlLedgerRepository
from tests.imports.service_support import Env, seed

D = Decimal
MT = MovementType
ASOF = date(2024, 3, 1)


def extend_seed(env: Env) -> dict[str, int]:
    """`seed` plus a second cash account, a second fund account and a third fund."""
    ids = seed(env)
    with env.factory.begin() as s:
        inst = s.scalars(select(m.Institution)).one()
        cash2 = m.Account(
            institution_id=inst.id, name="Cash 2", type=m.AccountType.SAVINGS, currency="EUR",
            cash_tracking=True, counts_as_liquidity=True,
        )  # fmt: skip
        funds2 = m.Account(
            institution_id=inst.id, name="Funds 2", type=m.AccountType.FUND_ACCOUNT,
            currency="EUR", cash_tracking=False, counts_as_liquidity=False,
        )  # fmt: skip
        fc = m.Instrument(
            isin="QZ0000000025", name="Qz Gamma Fund", kind="fund", asset_class="equity",
            currency="EUR",
        )  # fmt: skip
        s.add_all([cash2, funds2, fc])
        s.flush()
        ids.update(cash2=cash2.id, funds2=funds2.id, fc=fc.id)
    return ids


def add(env: Env, **kw: Any) -> int:
    """Insert a movement. Keys: account, instrument (ids), type, day, units, amount, seq."""
    with env.factory.begin() as s:
        row = m.Movement(
            account_id=kw["account"],
            instrument_id=kw.get("instrument"),
            type=kw["type"],
            trade_date=kw["day"],
            seq=kw.get("seq", 0),
            units=kw.get("units"),
            amount=kw.get("amount", D(0)),
            currency=kw.get("currency", "EUR"),
            cost_override=kw.get("cost_override"),
            description=kw.get("description"),
            origin=m.MovementOrigin.MANUAL,
        )
        s.add(row)
        s.flush()
        return row.id


def pair(env: Env, first: int, second: int) -> None:
    with env.factory.begin() as s:
        a, b = s.get_one(m.Movement, first), s.get_one(m.Movement, second)
        a.transfer_peer_id = b.id
        s.flush()
        b.transfer_peer_id = a.id


def truthful_ledger(env: Env, ids: dict[str, int]) -> dict[str, int]:
    """A small coherent history. Returns the ids of the movements by name.

    At the close of 2024-03-01: cash 750, cash2 200, funds fa 10, funds2 fa 2.
    """
    out: dict[str, int] = {}
    out["contribution"] = add(env, account=ids["cash"], type=MT.CONTRIBUTION, day=date(2024, 1, 2),
                              amount=D("1000"))  # fmt: skip
    out["withdrawal"] = add(env, account=ids["cash"], type=MT.WITHDRAWAL, day=date(2024, 1, 20),
                            amount=D("-50"))  # fmt: skip
    out["cash_out"] = add(env, account=ids["cash"], type=MT.TRANSFER_OUT, day=date(2024, 1, 25),
                          amount=D("-200"))  # fmt: skip
    out["cash_in"] = add(env, account=ids["cash2"], type=MT.TRANSFER_IN, day=date(2024, 1, 25),
                         amount=D("200"))  # fmt: skip
    pair(env, out["cash_out"], out["cash_in"])
    out["buy1"] = add(env, account=ids["funds"], instrument=ids["fa"], type=MT.BUY,
                      day=date(2024, 1, 10), units=D("10"), amount=D("-50"))  # fmt: skip
    out["buy2"] = add(env, account=ids["funds"], instrument=ids["fa"], type=MT.BUY,
                      day=date(2024, 2, 1), units=D("5"), amount=D("-30"))  # fmt: skip
    out["sell"] = add(env, account=ids["funds"], instrument=ids["fa"], type=MT.SELL,
                      day=date(2024, 2, 10), units=D("-3"), amount=D("20"))  # fmt: skip
    out["sec_out"] = add(env, account=ids["funds"], instrument=ids["fa"], type=MT.TRANSFER_OUT,
                         day=date(2024, 2, 20), units=D("-2"))  # fmt: skip
    out["sec_in"] = add(env, account=ids["funds2"], instrument=ids["fa"], type=MT.TRANSFER_IN,
                        day=date(2024, 2, 20), units=D("2"))  # fmt: skip
    pair(env, out["sec_out"], out["sec_in"])
    return out


def snapshot(
    env: Env,
    account: int,
    lines: list[dict[str, Any]],
    *,
    as_of: date = ASOF,
    complete: bool = True,
) -> int:
    """A manual snapshot. Each line: instrument (id or None for cash), units, value, cost."""
    with env.factory.begin() as s:
        snap = m.PositionSnapshot(account_id=account, as_of=as_of, complete=complete)
        s.add(snap)
        s.flush()
        for line in lines:
            s.add(
                m.DeclaredPosition(
                    snapshot_id=snap.id,
                    instrument_id=line.get("instrument"),
                    units=line.get("units"),
                    price=line.get("price"),
                    value=line.get("value"),
                    cost=line.get("cost"),
                    currency=line.get("currency", "EUR"),
                )
            )
        return snap.id


def truthful_snapshots(env: Env, ids: dict[str, int]) -> dict[str, int]:
    return {
        "cash": snapshot(env, ids["cash"], [{"value": D("750")}]),
        "cash2": snapshot(env, ids["cash2"], [{"value": D("200")}]),
        "funds": snapshot(env, ids["funds"], [{"instrument": ids["fa"], "units": D("10")}]),
        "funds2": snapshot(env, ids["funds2"], [{"instrument": ids["fa"], "units": D("2")}]),
    }


def movements(env: Env, account: int) -> list[m.Movement]:
    with env.factory() as s:
        rows = list(
            s.scalars(
                select(m.Movement).where(m.Movement.account_id == account).order_by(m.Movement.id)
            )
        )
        for r in rows:
            s.expunge(r)
        return rows


def lots(env: Env, account: int, instrument: int, on: date) -> list[tuple[Decimal, Decimal]]:
    calc = Calculator(SqlLedgerRepository(env.factory).load(on))
    return [(x.units, x.cost_base) for x in calc.lots(account, instrument, on)]
