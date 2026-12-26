"""A price jump explained by a registered split is not a jump (decision 8; SPEC 4.2, 5.3, 7.4)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.types import MovementType
from app.db import models as m
from app.db.engine import create_db_engine, make_session_factory, upgrade_to_head
from app.prices.store import (
    WriteOutcome,
    adjust_reference,
    reference_price,
    split_events,
    write_price,
)

D = Decimal
SPLIT_DAY = date(2024, 4, 3)


@pytest.fixture
def factory(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    engine: Engine = create_db_engine(tmp_path / "caudal.db")
    upgrade_to_head(engine)
    yield make_session_factory(engine)
    engine.dispose()


def _seed(factory: sessionmaker[Session], old: int, new: int, accounts: int = 1) -> int:
    with factory.begin() as s:
        inst = m.Institution(name="Test Bank")
        s.add(inst)
        s.flush()
        ins = m.Instrument(
            isin="QZ0000000009", name="Qz Alpha Fund", kind="fund", asset_class="equity",
            currency="EUR",
        )  # fmt: skip
        s.add(ins)
        s.flush()
        for n in range(accounts):
            acc = m.Account(
                institution_id=inst.id, name=f"A{n}", type=m.AccountType.FUND_ACCOUNT,
                currency="EUR", cash_tracking=False, counts_as_liquidity=False,
            )  # fmt: skip
            s.add(acc)
            s.flush()
            s.add(
                m.Movement(
                    account_id=acc.id, instrument_id=ins.id, type=MovementType.SPLIT,
                    trade_date=SPLIT_DAY, seq=0, amount=D(0), currency="EUR",
                    origin=m.MovementOrigin.MANUAL, split_from=old, split_to=new,
                )
            )  # fmt: skip
        return ins.id


def _write(factory: sessionmaker[Session], ins_id: int, on: date, price: str) -> bool:
    with factory.begin() as s:
        ins = s.get(m.Instrument, ins_id)
        assert ins is not None
        result = write_price(s, ins, on, D(price), source=m.PriceSourceKind.IMPORT)
        assert result.outcome is WriteOutcome.NEW
        return result.needs_review


def test_split_one_to_ten_is_not_a_jump(factory: sessionmaker[Session]) -> None:
    ins = _seed(factory, 1, 10, accounts=2)  # two accounts register the same split once
    assert not _write(factory, ins, date(2024, 4, 2), "100")
    assert not _write(factory, ins, SPLIT_DAY, "10.2")
    assert not _write(factory, ins, date(2024, 4, 4), "10.5")


def test_reverse_split_ten_to_one_is_not_a_jump(factory: sessionmaker[Session]) -> None:
    ins = _seed(factory, 10, 1)
    assert not _write(factory, ins, date(2024, 4, 2), "2")
    assert not _write(factory, ins, SPLIT_DAY, "20.5")


def test_a_jump_the_factor_does_not_explain_is_still_flagged(
    factory: sessionmaker[Session],
) -> None:
    ins = _seed(factory, 1, 10)
    assert not _write(factory, ins, date(2024, 4, 2), "100")
    assert _write(factory, ins, SPLIT_DAY, "20")  # x0.2 where the split says x0.1


def test_the_same_jump_on_another_day_or_without_split_is_flagged(
    factory: sessionmaker[Session],
) -> None:
    ins = _seed(factory, 1, 10)
    assert not _write(factory, ins, date(2024, 3, 1), "100")
    assert _write(factory, ins, date(2024, 3, 4), "10")  # before the split date: no explanation
    other = _seed_plain(factory)
    assert not _write(factory, other, date(2024, 3, 1), "100")
    assert _write(factory, other, SPLIT_DAY, "10")


def _seed_plain(factory: sessionmaker[Session]) -> int:
    with factory.begin() as s:
        ins = m.Instrument(
            isin="QZ0000000017", name="Qz Beta Fund", kind="fund", asset_class="equity",
            currency="EUR",
        )  # fmt: skip
        s.add(ins)
        s.flush()
        return ins.id


def test_reference_is_rescaled_and_events_are_exact(factory: sessionmaker[Session]) -> None:
    ins = _seed(factory, 3, 1)
    _write(factory, ins, date(2024, 4, 2), "90")
    with factory() as s:
        assert reference_price(s, ins, SPLIT_DAY) == D(270)
        assert reference_price(s, ins, date(2024, 4, 2)) is None
        events = split_events(s, [ins])[ins]
    assert events == [(SPLIT_DAY, D(3))]
    assert adjust_reference(D(90), date(2024, 4, 2), date(2024, 4, 9), events) == D(270)
    assert adjust_reference(D(270), date(2024, 4, 9), date(2024, 4, 2), events) == D(90)
    assert adjust_reference(D(90), None, SPLIT_DAY, events) == D(90)
