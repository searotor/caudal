"""Manual entry of movements: one test per type and per SPEC 4.3 validation (criterion 8)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import select

from app.core.types import MovementType
from app.db import models as m
from app.imports.manual import ManualMovements, MovementError, MovementInput
from tests.imports.service_support import ADMIN, TODAY, VIEWER, Env, count, seed
from tests.imports.test_personal import make_iban

D = Decimal
MT = MovementType
DAY = date(2024, 3, 1)


@pytest.fixture
def ids(env: Env) -> dict[str, int]:
    out = seed(env)
    with env.factory.begin() as s:
        inst = s.scalars(select(m.Institution)).one()
        cash2 = m.Account(
            institution_id=inst.id, name="Cash 2", type=m.AccountType.SAVINGS, currency="EUR",
            cash_tracking=True, counts_as_liquidity=True,
        )  # fmt: skip
        broker = m.Account(
            institution_id=inst.id, name="Broker", type=m.AccountType.BROKERAGE, currency="EUR",
            cash_tracking=False, settlement_account_id=out["cash"], counts_as_liquidity=False,
        )  # fmt: skip
        s.add_all([cash2, broker])
        s.flush()
        out["cash2"], out["broker"] = cash2.id, broker.id
    return out


@pytest.fixture
def svc(env: Env) -> ManualMovements:
    return ManualMovements(env.factory, today=lambda: TODAY)


def mv(ids: dict[str, int], account: str = "cash", **kw: Any) -> MovementInput:
    kw.setdefault("trade_date", DAY)
    if "instrument" in kw:
        kw["instrument_id"] = ids[kw.pop("instrument")]
    if "cash_account" in kw:
        kw["cash_account_id"] = ids[kw.pop("cash_account")]
    return MovementInput(account_id=ids[account], **kw)


def stored(env: Env, movement_id: int) -> m.Movement:
    with env.factory() as s:
        row = s.get(m.Movement, movement_id)
        assert row is not None
        s.expunge(row)
        return row


def bad(svc: ManualMovements, data: MovementInput) -> tuple[str, str | None]:
    with pytest.raises(MovementError) as exc:
        svc.create(data, ADMIN)
    return exc.value.code, exc.value.field


def buy(svc: ManualMovements, ids: dict[str, int], units: str = "10") -> int:
    return svc.create(
        mv(ids, "funds", type=MT.BUY, instrument="fa", units=D(units), price=D("5"),
           amount=-D(units) * 5, trade_date=date(2024, 1, 10)),
        ADMIN,
    )  # fmt: skip


# ------------------------------------------------------------------ one test per type


def test_contribution_and_withdrawal(env: Env, svc: ManualMovements, ids: dict[str, int]) -> None:
    a = svc.create(mv(ids, type=MT.CONTRIBUTION, amount=D("100")), ADMIN)
    b = svc.create(mv(ids, type=MT.WITHDRAWAL, amount=D("-40.25")), ADMIN)
    row = stored(env, a)
    assert (row.origin, row.currency, row.seq) == (m.MovementOrigin.MANUAL, "EUR", 0)
    assert row.import_batch_id is None and row.dedupe_key is None
    assert stored(env, b).seq == 1  # order of entry within the day


def test_buy_and_sell(env: Env, svc: ManualMovements, ids: dict[str, int]) -> None:
    buy(svc, ids)
    sell = svc.create(
        mv(ids, "funds", type=MT.SELL, instrument="fa", units=D("-4"), price=D("6"),
           amount=D("24")),
        ADMIN,
    )  # fmt: skip
    assert stored(env, sell).units == D("-4")


def test_buy_on_account_settled_in_another_one(svc: ManualMovements, ids: dict[str, int]) -> None:
    svc.create(mv(ids, "broker", type=MT.BUY, instrument="fa", units=D("1"), amount=D("-5")), ADMIN)


def test_securities_transfer_pair(env: Env, svc: ManualMovements, ids: dict[str, int]) -> None:
    buy(svc, ids)
    out, inn = svc.create_transfer(
        mv(ids, "funds", type=MT.TRANSFER_OUT, instrument="fa", units=D("-10"), price=D("6"),
           trade_date=date(2024, 2, 1)),
        mv(ids, "funds", type=MT.TRANSFER_IN, instrument="fb", units=D("10"), price=D("6"),
           trade_date=date(2024, 2, 2)),
        ADMIN,
    )  # fmt: skip
    a, b = stored(env, out), stored(env, inn)
    assert a.transfer_peer_id == b.id and b.transfer_peer_id == a.id
    assert a.amount == 0 and b.origin is m.MovementOrigin.MANUAL


def test_cash_transfer_pair(env: Env, svc: ManualMovements, ids: dict[str, int]) -> None:
    out, inn = svc.create_transfer(
        mv(ids, "cash", type=MT.TRANSFER_OUT, amount=D("-300")),
        mv(ids, "cash2", type=MT.TRANSFER_IN, amount=D("300"), trade_date=date(2024, 3, 2)),
        ADMIN,
    )
    assert stored(env, out).transfer_peer_id == inn


def test_unpaired_transfer_legs(svc: ManualMovements, ids: dict[str, int]) -> None:
    svc.create(mv(ids, type=MT.TRANSFER_OUT, amount=D("-10")), ADMIN)
    svc.create(mv(ids, "funds", type=MT.TRANSFER_IN, instrument="fb", units=D("2")), ADMIN)


def test_dividend_interest(svc: ManualMovements, ids: dict[str, int]) -> None:
    svc.create(
        mv(ids, "funds", type=MT.DIVIDEND, instrument="fa", amount=D("2.7"), tax=D("0.3")), ADMIN
    )
    svc.create(mv(ids, type=MT.INTEREST, amount=D("1.5")), ADMIN)
    svc.create(mv(ids, "funds", type=MT.INTEREST, instrument="fa", amount=D("1")), ADMIN)


def test_fee_and_tax(svc: ManualMovements, ids: dict[str, int]) -> None:
    buy(svc, ids)
    svc.create(mv(ids, type=MT.FEE, amount=D("-2")), ADMIN)
    svc.create(mv(ids, type=MT.FEE, amount=D("1")), ADMIN)  # refund
    svc.create(mv(ids, type=MT.TAX, amount=D("-3")), ADMIN)
    svc.create(mv(ids, type=MT.TAX, amount=D("3")), ADMIN)  # refund
    svc.create(mv(ids, "funds", type=MT.FEE, instrument="fa", units=D("-0.5")), ADMIN)
    svc.create(mv(ids, "funds", type=MT.TAX, instrument="fa", units=D("-0.1")), ADMIN)


def test_adjustment(env: Env, svc: ManualMovements, ids: dict[str, int]) -> None:
    cash = svc.create(
        mv(ids, type=MT.ADJUSTMENT, amount=D("250"), description="saldo inicial"), ADMIN
    )
    units = svc.create(
        mv(ids, "funds", type=MT.ADJUSTMENT, instrument="fa", units=D("5"),
           cost_override=D("20"), description="opening position", trade_date=date(2024, 1, 1)),
        ADMIN,
    )  # fmt: skip
    assert stored(env, cash).description == "saldo inicial"
    assert stored(env, units).cost_override == D("20")
    svc.create(  # removing units takes the cost away
        mv(ids, "funds", type=MT.ADJUSTMENT, instrument="fa", units=D("-1"), description="fix"),
        ADMIN,
    )


def test_split_and_reverse_split(env: Env, svc: ManualMovements, ids: dict[str, int]) -> None:
    buy(svc, ids)
    sid = svc.create(
        mv(ids, "funds", type=MT.SPLIT, instrument="fa", split_from=1, split_to=10), ADMIN
    )
    row = stored(env, sid)
    assert (row.split_from, row.split_to, row.units, row.amount) == (1, 10, None, D("0"))
    # After 1:10 the account holds 100 units: a sale of 100 is fine, 101 is not.
    with pytest.raises(MovementError) as exc:
        svc.create(
            mv(ids, "funds", type=MT.SELL, instrument="fa", units=D("-101"), amount=D("1")),
            ADMIN,
        )
    assert exc.value.code == "E_NEGATIVE_UNITS"
    svc.create(
        mv(ids, "funds", type=MT.SELL, instrument="fa", units=D("-100"), amount=D("1")), ADMIN
    )
    buy(svc, ids, "30")  # before the split: becomes 300 units
    svc.create(
        mv(ids, "funds", type=MT.SPLIT, instrument="fa", split_from=10, split_to=1,
           trade_date=date(2024, 6, 1)),
        ADMIN,
    )  # fmt: skip


# ------------------------------------------------------------------ SPEC 4.3 validations


@pytest.mark.parametrize(
    ("kw", "expected"),
    [
        (dict(type=MT.CONTRIBUTION, amount=D("-1")), ("E_SIGN", "amount")),
        (dict(type=MT.CONTRIBUTION, amount=D("0")), ("E_ZERO_AMOUNT", "amount")),
        (
            dict(type=MT.CONTRIBUTION, amount=D("1"), instrument="fa"),
            ("E_FIELD_NOT_ALLOWED", "instrument"),
        ),
        (dict(type=MT.CONTRIBUTION, amount=D("1"), units=D("1")), ("E_FIELD_NOT_ALLOWED", "units")),
        (dict(type=MT.WITHDRAWAL, amount=D("1")), ("E_SIGN", "amount")),
        (dict(type=MT.WITHDRAWAL, amount=D("0")), ("E_ZERO_AMOUNT", "amount")),
        (dict(type=MT.BUY, units=D("1"), amount=D("-1")), ("E_REQUIRED", "instrument")),
        (dict(type=MT.BUY, instrument="fa", amount=D("-1")), ("E_REQUIRED", "units")),
        (dict(type=MT.BUY, instrument="fa", units=D("-1"), amount=D("-1")), ("E_SIGN", "units")),
        (dict(type=MT.BUY, instrument="fa", units=D("0"), amount=D("-1")), ("E_SIGN", "units")),
        (dict(type=MT.BUY, instrument="fa", units=D("1"), amount=D("1")), ("E_SIGN", "amount")),
        (dict(type=MT.SELL, instrument="fa", units=D("1"), amount=D("1")), ("E_SIGN", "units")),
        (dict(type=MT.SELL, instrument="fa", units=D("-1"), amount=D("-1")), ("E_SIGN", "amount")),
        (
            dict(type=MT.TRANSFER_OUT, instrument="fa", units=D("-1"), amount=D("5")),
            ("E_RANGE", "amount"),
        ),
        (dict(type=MT.TRANSFER_IN, instrument="fa", units=D("-1")), ("E_SIGN", "units")),
        (dict(type=MT.TRANSFER_OUT, instrument="fa"), ("E_REQUIRED", "units")),
        (dict(type=MT.TRANSFER_OUT, amount=D("5")), ("E_SIGN", "amount")),
        (dict(type=MT.TRANSFER_IN, amount=D("-5")), ("E_SIGN", "amount")),
        (dict(type=MT.TRANSFER_IN, amount=D("5"), units=D("1")), ("E_FIELD_NOT_ALLOWED", "units")),
        (dict(type=MT.DIVIDEND, amount=D("1")), ("E_REQUIRED", "instrument")),
        (dict(type=MT.DIVIDEND, instrument="fa", amount=D("-1")), ("E_SIGN", "amount")),
        (
            dict(type=MT.DIVIDEND, instrument="fa", amount=D("1"), units=D("1")),
            ("E_FIELD_NOT_ALLOWED", "units"),
        ),
        (dict(type=MT.INTEREST, amount=D("-1")), ("E_SIGN", "amount")),
        (dict(type=MT.INTEREST, amount=D("1"), units=D("1")), ("E_FIELD_NOT_ALLOWED", "units")),
        (dict(type=MT.FEE, amount=D("0")), ("E_ZERO_AMOUNT", "amount")),
        (dict(type=MT.TAX, amount=D("0")), ("E_ZERO_AMOUNT", "amount")),
        (dict(type=MT.FEE, instrument="fa", units=D("1")), ("E_SIGN", "units")),
        (dict(type=MT.FEE, instrument="fa", units=D("-1"), amount=D("1")), ("E_SIGN", "amount")),
        (dict(type=MT.TAX, units=D("-1")), ("E_REQUIRED", "instrument")),
        (dict(type=MT.ADJUSTMENT, amount=D("5")), ("E_REQUIRED", "description")),
        (dict(type=MT.ADJUSTMENT, amount=D("5"), description="  "), ("E_REQUIRED", "description")),
        (
            dict(type=MT.ADJUSTMENT, instrument="fa", units=D("0"), description="x"),
            ("E_ZERO_AMOUNT", "units"),
        ),
        (dict(type=MT.ADJUSTMENT, units=D("1"), description="x"), ("E_REQUIRED", "instrument")),
        (
            dict(
                type=MT.ADJUSTMENT,
                instrument="fa",
                units=D("-1"),
                cost_override=D("1"),
                description="x",
            ),
            ("E_FIELD_NOT_ALLOWED", "cost_override"),
        ),
        (
            dict(type=MT.BUY, instrument="fa", units=D("1"), amount=D("-1"), cost_override=D("1")),
            ("E_FIELD_NOT_ALLOWED", "cost_override"),
        ),
        (dict(type=MT.SPLIT, instrument="fa", split_to=10), ("E_REQUIRED", "split_from")),
        (dict(type=MT.SPLIT, instrument="fa", split_from=1), ("E_REQUIRED", "split_to")),
        (
            dict(type=MT.SPLIT, instrument="fa", split_from=2, split_to=2),
            ("E_SPLIT_RATIO", "split_to"),
        ),
        (
            dict(type=MT.SPLIT, instrument="fa", split_from=0, split_to=2),
            ("E_SPLIT_RATIO", "split_from"),
        ),
        (
            dict(type=MT.SPLIT, instrument="fa", split_from=1, split_to=1_000_001),
            ("E_SPLIT_RATIO", "split_to"),
        ),
        (
            dict(type=MT.SPLIT, instrument="fa", split_from=True, split_to=2),
            ("E_SPLIT_RATIO", "split_from"),
        ),
        (dict(type=MT.SPLIT, split_from=1, split_to=2), ("E_REQUIRED", "instrument")),
        (
            dict(type=MT.SPLIT, instrument="fa", split_from=1, split_to=2, units=D("1")),
            ("E_FIELD_NOT_ALLOWED", "units"),
        ),
        (
            dict(type=MT.SPLIT, instrument="fa", split_from=1, split_to=2, price=D("1")),
            ("E_FIELD_NOT_ALLOWED", "price"),
        ),
        (
            dict(type=MT.SPLIT, instrument="fa", split_from=1, split_to=2, fee=D("1")),
            ("E_FIELD_NOT_ALLOWED", "fee"),
        ),
        (
            dict(type=MT.SPLIT, instrument="fa", split_from=1, split_to=2, tax=D("1")),
            ("E_FIELD_NOT_ALLOWED", "tax"),
        ),
        (
            dict(type=MT.SPLIT, instrument="fa", split_from=1, split_to=2, cost_override=D("1")),
            ("E_FIELD_NOT_ALLOWED", "cost_override"),
        ),
        (
            dict(type=MT.SPLIT, instrument="fa", split_from=1, split_to=2, cash_account="cash"),
            ("E_FIELD_NOT_ALLOWED", "cash_account_id"),
        ),
        (
            dict(type=MT.SPLIT, instrument="fa", split_from=1, split_to=2, amount=D("1")),
            ("E_RANGE", "amount"),
        ),
        (
            dict(type=MT.SPLIT, instrument="fa", split_from=1, split_to=2, amount_base=D("1")),
            ("E_RANGE", "amount_base"),
        ),
        (
            dict(
                type=MT.BUY, instrument="fa", units=D("1"), amount=D("-1"), split_from=1, split_to=2
            ),
            ("E_FIELD_NOT_ALLOWED", "split_from"),
        ),
    ],
)
def test_validation_per_type(
    svc: ManualMovements, ids: dict[str, int], kw: dict[str, Any], expected: tuple[str, str]
) -> None:
    account = "funds" if kw.get("instrument") else "cash"
    assert bad(svc, mv(ids, account, **kw)) == expected


def test_cash_pocket_cannot_be_exterior(svc: ManualMovements, ids: dict[str, int]) -> None:
    # A fund account without cash and without settlement account has an EXTERIOR pocket.
    assert bad(svc, mv(ids, "funds", type=MT.CONTRIBUTION, amount=D("5"))) == (
        "E_CASH_EXTERNAL",
        "account_id",
    )
    assert bad(svc, mv(ids, "funds", type=MT.WITHDRAWAL, amount=D("-5")))[0] == "E_CASH_EXTERNAL"
    assert bad(svc, mv(ids, "funds", type=MT.TRANSFER_OUT, amount=D("-5")))[0] == "E_CASH_EXTERNAL"
    assert bad(svc, mv(ids, "funds", type=MT.TRANSFER_IN, amount=D("5")))[0] == "E_CASH_EXTERNAL"
    # A settlement account or an explicit cash account provides the pocket.
    svc.create(mv(ids, "broker", type=MT.CONTRIBUTION, amount=D("5")), ADMIN)
    svc.create(mv(ids, "funds", type=MT.CONTRIBUTION, amount=D("5"), cash_account="cash"), ADMIN)


def test_cash_account_must_track_cash(svc: ManualMovements, ids: dict[str, int]) -> None:
    data = mv(ids, "funds", type=MT.BUY, instrument="fa", units=D("1"), amount=D("-1"),
              cash_account="funds")  # fmt: skip
    assert bad(svc, data) == ("E_CASH_ACCOUNT", "cash_account_id")


def test_no_negative_units(svc: ManualMovements, ids: dict[str, int]) -> None:
    sell = mv(ids, "funds", type=MT.SELL, instrument="fa", units=D("-1"), amount=D("1"))
    assert bad(svc, sell) == ("E_NEGATIVE_UNITS", "units")  # nothing bought yet
    buy(svc, ids, "5")
    fee = mv(ids, "funds", type=MT.FEE, instrument="fa", units=D("-6"))
    assert bad(svc, fee) == ("E_NEGATIVE_UNITS", "units")
    out = mv(ids, "funds", type=MT.TRANSFER_OUT, instrument="fa", units=D("-6"))
    assert bad(svc, out) == ("E_NEGATIVE_UNITS", "units")
    early = mv(ids, "funds", type=MT.SELL, instrument="fa", units=D("-1"), amount=D("1"),
               trade_date=date(2023, 12, 31))  # fmt: skip
    assert bad(svc, early) == ("E_NEGATIVE_UNITS", "units")  # before the purchase
    svc.create(mv(ids, "funds", type=MT.SELL, instrument="fa", units=D("-5"), amount=D("1")), ADMIN)


def test_sale_that_breaks_a_later_sale_is_refused(
    svc: ManualMovements, ids: dict[str, int]
) -> None:
    buy(svc, ids, "10")
    svc.create(mv(ids, "funds", type=MT.SELL, instrument="fa", units=D("-8"), amount=D("1")), ADMIN)
    # Inserting a sale before the existing one leaves the later sale without units.
    early = mv(ids, "funds", type=MT.SELL, instrument="fa", units=D("-5"), amount=D("1"),
               trade_date=date(2024, 2, 1))  # fmt: skip
    assert bad(svc, early) == ("E_NEGATIVE_UNITS", "units")


def test_split_needs_units_that_day(svc: ManualMovements, ids: dict[str, int]) -> None:
    split = mv(ids, "funds", type=MT.SPLIT, instrument="fa", split_from=1, split_to=2)
    assert bad(svc, split) == ("E_SPLIT_NO_UNITS", "instrument_id")
    buy(svc, ids)  # 2024-01-10
    early = mv(ids, "funds", type=MT.SPLIT, instrument="fa", split_from=1, split_to=2,
               trade_date=date(2024, 1, 9))  # fmt: skip
    assert bad(svc, early) == ("E_SPLIT_NO_UNITS", "instrument_id")
    svc.create(split, ADMIN)
    # Everything sold: no units left on a later day.
    svc.create(mv(ids, "funds", type=MT.SELL, instrument="fa", units=D("-20"), amount=D("1"),
                  trade_date=date(2024, 4, 1)), ADMIN)  # fmt: skip
    late = mv(ids, "funds", type=MT.SPLIT, instrument="fa", split_from=1, split_to=2,
              trade_date=date(2024, 5, 1))  # fmt: skip
    assert bad(svc, late) == ("E_SPLIT_NO_UNITS", "instrument_id")


def test_sale_that_leaves_a_later_split_without_units_is_refused(
    svc: ManualMovements, ids: dict[str, int]
) -> None:
    buy(svc, ids, "10")  # 2024-01-10
    svc.create(mv(ids, "funds", type=MT.SPLIT, instrument="fa", split_from=1, split_to=2), ADMIN)
    everything = mv(ids, "funds", type=MT.SELL, instrument="fa", units=D("-10"), amount=D("1"),
                    trade_date=date(2024, 2, 1))  # fmt: skip
    assert bad(svc, everything) == ("E_SPLIT_NO_UNITS", "units")  # the split would find none
    some = mv(ids, "funds", type=MT.SELL, instrument="fa", units=D("-9"), amount=D("1"),
              trade_date=date(2024, 2, 1))  # fmt: skip
    svc.create(some, ADMIN)


@pytest.mark.parametrize(
    ("kw", "expected"),
    [
        (dict(amount=1.5), ("E_NUMBER", "amount")),
        (dict(amount=D("NaN")), ("E_NUMBER", "amount")),
        (dict(amount=D("1.00001")), ("E_SCALE", "amount")),
        (dict(amount=D("1E15")), ("E_RANGE", "amount")),
        (dict(amount=D("1"), units=D("1.123456789"), type=MT.CONTRIBUTION), ("E_SCALE", "units")),
        (dict(amount=D("1"), price=D("1.123456789")), ("E_SCALE", "price")),
        (dict(amount=D("1"), price=D("0")), ("E_RANGE", "price")),
        (dict(amount=D("1"), fee=D("-1")), ("E_RANGE", "fee")),
        (dict(amount=D("1"), tax=D("-1")), ("E_RANGE", "tax")),
        (dict(amount=D("1"), trade_date=date(2026, 12, 28)), ("E_DATE_RANGE", "trade_date")),
        (dict(amount=D("1"), trade_date=date(1899, 12, 31)), ("E_DATE_RANGE", "trade_date")),
        (dict(amount=D("1"), trade_date=datetime(2024, 1, 1)), ("E_DATE", "trade_date")),
        (dict(amount=D("1"), value_date=date(1800, 1, 1)), ("E_DATE_RANGE", "value_date")),
        (dict(amount=D("1"), currency="eur"), ("E_CURRENCY", "currency")),
        (dict(amount=D("1"), description="x" * 501), ("E_RANGE", "description")),
        (dict(amount=D("1"), counterparty="x" * 121), ("E_RANGE", "counterparty")),
        (dict(amount=D("1"), external_id="x" * 101), ("E_RANGE", "external_id")),
        (dict(amount=D("1"), description=5), ("E_TEXT", "description")),
    ],
)
def test_validation_of_values(
    svc: ManualMovements, ids: dict[str, int], kw: dict[str, Any], expected: tuple[str, str]
) -> None:
    kw.setdefault("type", MT.CONTRIBUTION)
    assert bad(svc, mv(ids, **kw)) == expected


def test_references_must_exist(svc: ManualMovements, ids: dict[str, int]) -> None:
    ghost_account = MovementInput(
        account_id=999, type=MT.CONTRIBUTION, trade_date=DAY, amount=D("1")
    )
    assert bad(svc, ghost_account) == ("E_NOT_FOUND", "account_id")
    ghost_instrument = MovementInput(
        account_id=ids["funds"], type=MT.DIVIDEND, trade_date=DAY, amount=D("1"), instrument_id=999
    )
    assert bad(svc, ghost_instrument) == ("E_NOT_FOUND", "instrument_id")
    ghost_cash = MovementInput(
        account_id=ids["cash"], type=MT.CONTRIBUTION, trade_date=DAY, amount=D("1"),
        cash_account_id=999,
    )  # fmt: skip
    assert bad(svc, ghost_cash) == ("E_NOT_FOUND", "cash_account_id")


def test_iban_in_text_is_masked_and_text_cleaned(
    env: Env, svc: ManualMovements, ids: dict[str, int]
) -> None:
    iban = make_iban("ES", "0" * 19 + "1")  # invented, valid check digits
    movement_id = svc.create(
        mv(ids, type=MT.CONTRIBUTION, amount=D("1"),
           description=f"Transfer from {iban}\u202e\x00 now",
           counterparty=iban),
        ADMIN,
    )  # fmt: skip
    row = stored(env, movement_id)
    assert row.counterparty == f"\u2026{iban[-4:]}"
    assert row.description is not None and iban not in row.description
    assert "\x00" not in row.description


def test_currency_defaults_to_the_account_and_can_be_overridden(
    env: Env, svc: ManualMovements, ids: dict[str, int]
) -> None:
    a = svc.create(mv(ids, type=MT.CONTRIBUTION, amount=D("1")), ADMIN)
    b = svc.create(mv(ids, type=MT.CONTRIBUTION, amount=D("1"), currency="USD"), ADMIN)
    assert (stored(env, a).currency, stored(env, b).currency) == ("EUR", "USD")


# ------------------------------------------------------------------ pairs


def test_transfer_pair_rules(svc: ManualMovements, ids: dict[str, int]) -> None:
    out = mv(ids, "cash", type=MT.TRANSFER_OUT, amount=D("-100"))

    def inn(**kw: Any) -> MovementInput:
        kw.setdefault("amount", D("100"))
        return mv(ids, "cash2", type=MT.TRANSFER_IN, **kw)

    def refused(first: MovementInput, second: MovementInput) -> str:
        with pytest.raises(MovementError) as exc:
            svc.create_transfer(first, second, ADMIN)
        return exc.value.code

    assert refused(out, inn(amount=D("99"))) == "E_PAIR_AMOUNT"
    assert refused(out, inn(trade_date=date(2024, 2, 25))) == "E_PAIR_DATES"  # 4 days before
    assert refused(out, inn(trade_date=date(2024, 4, 2))) == "E_PAIR_DATES"  # 32 days later
    assert refused(out, inn(currency="USD")) == "E_PAIR_CURRENCY"
    assert refused(inn(), out) == "E_PAIR_INVALID"  # legs in the wrong order
    securities = mv(ids, "funds", type=MT.TRANSFER_IN, instrument="fb", units=D("1"))
    assert refused(out, securities) == "E_PAIR_KIND"  # cash with securities
    svc.create_transfer(out, inn(trade_date=date(2024, 4, 1)), ADMIN)  # 31 days: allowed
    # each bank dates its own side: the entry may come up to 3 days before the exit
    svc.create_transfer(out, inn(trade_date=date(2024, 2, 27)), ADMIN)


def test_pair_and_unpair_existing(env: Env, svc: ManualMovements, ids: dict[str, int]) -> None:
    a = svc.create(mv(ids, "cash", type=MT.TRANSFER_OUT, amount=D("-10")), ADMIN)
    b = svc.create(mv(ids, "cash2", type=MT.TRANSFER_IN, amount=D("10")), ADMIN)
    svc.pair(a, b, ADMIN)
    assert stored(env, a).transfer_peer_id == b and stored(env, b).transfer_peer_id == a
    with pytest.raises(MovementError) as exc:
        svc.pair(a, b, ADMIN)  # already paired
    assert exc.value.code == "E_PAIR_INVALID"
    svc.unpair(b, ADMIN)
    assert stored(env, a).transfer_peer_id is None and stored(env, b).transfer_peer_id is None
    with pytest.raises(MovementError):
        svc.unpair(a, ADMIN)
    c = svc.create(mv(ids, "cash", type=MT.CONTRIBUTION, amount=D("10")), ADMIN)
    with pytest.raises(MovementError):
        svc.pair(a, c, ADMIN)


# ------------------------------------------------------------------ update / delete


def test_update_and_delete(env: Env, svc: ManualMovements, ids: dict[str, int]) -> None:
    a = svc.create(mv(ids, type=MT.CONTRIBUTION, amount=D("100")), ADMIN)
    svc.update(a, mv(ids, type=MT.WITHDRAWAL, amount=D("-30"), trade_date=date(2024, 3, 5)), ADMIN)
    row = stored(env, a)
    assert (row.type, row.amount, row.trade_date) == (MT.WITHDRAWAL, D("-30"), date(2024, 3, 5))
    with pytest.raises(MovementError) as exc:  # the same validations apply
        svc.update(a, mv(ids, type=MT.WITHDRAWAL, amount=D("30")), ADMIN)
    assert exc.value.code == "E_SIGN"
    assert stored(env, a).amount == D("-30")  # unchanged after the refusal
    with pytest.raises(MovementError) as missing:
        svc.update(999, mv(ids, type=MT.CONTRIBUTION, amount=D("1")), ADMIN)
    assert missing.value.code == "E_NOT_FOUND"
    svc.delete(a, ADMIN)
    assert count(env, m.Movement) == 0
    with pytest.raises(MovementError):
        svc.delete(a, ADMIN)


def test_update_keeps_valid_pair_and_refuses_breaking_it(
    env: Env, svc: ManualMovements, ids: dict[str, int]
) -> None:
    out, inn = svc.create_transfer(
        mv(ids, "cash", type=MT.TRANSFER_OUT, amount=D("-100")),
        mv(ids, "cash2", type=MT.TRANSFER_IN, amount=D("100")),
        ADMIN,
    )
    svc.update(out, mv(ids, "cash", type=MT.TRANSFER_OUT, amount=D("-100"), description="x"), ADMIN)
    assert stored(env, out).transfer_peer_id == inn
    with pytest.raises(MovementError) as exc:
        svc.update(out, mv(ids, "cash", type=MT.TRANSFER_OUT, amount=D("-90")), ADMIN)
    assert exc.value.code == "E_PAIR_AMOUNT"
    svc.delete(inn, ADMIN)
    assert stored(env, out).transfer_peer_id is None  # the peer stays, unpaired


def test_update_checks_units(env: Env, svc: ManualMovements, ids: dict[str, int]) -> None:
    buy(svc, ids, "10")
    sell = svc.create(
        mv(ids, "funds", type=MT.SELL, instrument="fa", units=D("-10"), amount=D("1")), ADMIN
    )
    # Reducing the purchase would leave the sale without units.
    with env.factory() as s:  # a read session (deferred BEGIN), closed before the write
        first = s.scalars(select(m.Movement).where(m.Movement.type == MT.BUY)).one().id
    with pytest.raises(MovementError) as exc:
        svc.update(
            first,
            mv(ids, "funds", type=MT.BUY, instrument="fa", units=D("5"), amount=D("-25"),
               trade_date=date(2024, 1, 10)),
            ADMIN,
        )  # fmt: skip
    assert exc.value.code == "E_NEGATIVE_UNITS"
    svc.update(
        sell, mv(ids, "funds", type=MT.SELL, instrument="fa", units=D("-9"), amount=D("1")), ADMIN
    )


# ------------------------------------------------------------------ audit, cache, permissions


def test_audit_and_cache_invalidation(env: Env, svc: ManualMovements, ids: dict[str, int]) -> None:
    with env.factory.begin() as s:
        s.add(m.DailyAccountValue(account_id=ids["cash"], on_date=date(2024, 5, 1),
                                  value_base=D("1"), cost_base=D("1"), flags=0))  # fmt: skip
    a = svc.create(
        mv(ids, type=MT.CONTRIBUTION, amount=D("77.77"), description="secret note"), ADMIN
    )
    assert count(env, m.DailyAccountValue) == 0
    svc.update(a, mv(ids, type=MT.CONTRIBUTION, amount=D("5")), ADMIN)
    svc.delete(a, ADMIN)
    with env.factory() as s:
        actions = [r.action for r in s.scalars(select(m.AuditLog).order_by(m.AuditLog.id))]
        details = " ".join(r.detail or "" for r in s.scalars(select(m.AuditLog)))
    assert actions[-3:] == ["movement.create", "movement.update", "movement.delete"]
    assert "77.77" not in details and "secret" not in details


def test_viewer_cannot_write(svc: ManualMovements, ids: dict[str, int]) -> None:
    with pytest.raises(PermissionError):
        svc.create(mv(ids, type=MT.CONTRIBUTION, amount=D("1")), VIEWER)
    with pytest.raises(PermissionError):
        svc.delete(1, VIEWER)


def test_an_edit_that_makes_a_movement_not_categorizable_clears_its_category(
    env: Env, svc: ManualMovements, ids: dict[str, int]
) -> None:
    """F4b-I1: the category (and its source and rule) goes when the movement stops being an
    income or an expense; an edit that keeps it categorizable leaves it alone."""
    mid = svc.create(mv(ids, type=MT.WITHDRAWAL, amount=D("-9")), ADMIN)
    with env.factory.begin() as s:
        cat = s.scalars(select(m.Category).where(m.Category.system_key == "expense.other")).one()
        row = s.get(m.Movement, mid)
        assert row is not None
        row.category_id, row.category_source = cat.id, m.CategorySource.MANUAL
    svc.update(mid, mv(ids, "cash2", type=MT.FEE, amount=D("-9")), ADMIN)  # still categorizable
    assert stored(env, mid).category_id == cat.id
    svc.update(mid, mv(ids, "cash2", type=MT.TRANSFER_OUT, amount=D("-9")), ADMIN)
    after = stored(env, mid)
    assert (after.category_id, after.category_source, after.category_rule_id) == (None, None, None)
