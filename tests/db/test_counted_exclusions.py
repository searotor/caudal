"""SPEC 13 row 8a, criterion 9: what is not a counted movement changes no figure of a report.

Every report and the forecast read their movements from `load_counted`, so the property is
checked there, on the database, with generated noise that is rolled back after each case.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.cashflow.counted import load_counted
from app.core.types import MovementType
from app.db import models as m
from tests.db import factories as f

NOISE = st.lists(
    st.tuples(
        st.sampled_from(
            ["transfer_out", "transfer_in", "adjustment", "instrument", "internal", "untracked"]
        ),
        st.integers(-400, 80),  # days, also long before the first counted movement
        st.integers(1, 100_000),
    ),
    min_size=1,
    max_size=8,
)


def test_noise_changes_no_counted_movement(factory: sessionmaker[Session]) -> None:
    with factory.begin() as s:
        inst = f.institution(s)
        tracked = f.account(s, inst, name="Cur")
        tracked.track_cashflow = True
        untracked = f.account(s, inst, name="Fund", type=m.AccountType.BROKERAGE)
        fund = f.instrument(s)
        internal = s.scalars(
            select(m.Category.id).where(m.Category.system_key == "internal.own_assets")
        ).one()
        s.add(
            m.Movement(
                account_id=tracked.id,
                type=MovementType.WITHDRAWAL,
                trade_date=date(2025, 1, 2),
                seq=0,
                amount=Decimal("-10"),
                currency="EUR",
                origin=m.MovementOrigin.MANUAL,
            )
        )
        s.flush()
        ids = (tracked.id, untracked.id, fund.id, internal)
    with factory() as s:
        before = load_counted(s, b"k" * 32)
    assert len(before.rows) == 1

    @settings(max_examples=1000, deadline=None, suppress_health_check=[HealthCheck.too_slow])
    @given(noise=NOISE)
    def check(noise: list[tuple[str, int, int]]) -> None:
        account, other, instrument, internal_id = ids
        with factory() as s:
            s.begin()
            for seq, (what, days, cents) in enumerate(noise, 1):
                extra: dict[str, object] = {}
                kind = MovementType.WITHDRAWAL
                target = account
                if what in ("transfer_out", "transfer_in", "adjustment"):
                    kind = MovementType(what)
                elif what == "instrument":
                    kind, extra = MovementType.FEE, {"instrument_id": instrument}
                elif what == "internal":
                    extra = {
                        "category_id": internal_id,
                        "category_source": m.CategorySource.MANUAL,
                    }
                else:
                    target = other
                outgoing = kind in (MovementType.TRANSFER_OUT, MovementType.WITHDRAWAL,
                                    MovementType.FEE)  # fmt: skip
                amount = Decimal(cents) / 100
                s.add(
                    m.Movement(
                        account_id=target,
                        type=kind,
                        trade_date=date(2025, 1, 2) + timedelta(days=days),
                        seq=seq,
                        amount=-amount if outgoing else amount,
                        currency="EUR",
                        origin=m.MovementOrigin.MANUAL,
                        **extra,
                    )
                )
            s.flush()
            after = load_counted(s, b"k" * 32)
            s.rollback()
        assert after.rows == before.rows
        assert after.first_month == before.first_month

    check()
