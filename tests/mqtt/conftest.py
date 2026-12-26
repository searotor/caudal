"""An invented household with sentinel texts, built straight in a temporary database."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy import Engine, update
from sqlalchemy.orm import Session, sessionmaker

from app.core.types import MovementType
from app.db import models as m
from app.db.engine import create_db_engine, make_session_factory, upgrade_to_head
from tests.imports.cashflow_support import add_movements, category_ids

D = Decimal
MT = MovementType
TODAY = date(2025, 4, 10)
# Texts that must never reach MQTT (descriptions, counterparties, categories, rules).
SENTINELS = (
    "SENTINEL_DESC_ALPHA",
    "SENTINEL_CP_BRAVO",
    "SENTINEL_CATEGORY_CHARLIE",
    "SENTINEL_RULE_DELTA",
    "SENTINEL_ACCOUNT_ECHO",
    "SENTINEL_INSTITUTION_FOXTROT",
    "SENTINEL_FUND_GOLF",
    "QZ0000000042",
)


@dataclass
class Message:
    topic: str
    payload: bytes
    qos: int
    retain: bool


@dataclass
class FakeTransport:
    sent: list[Message] = field(default_factory=list)
    subscriptions: list[str] = field(default_factory=list)
    disconnected: bool = False

    def publish(self, topic: str, payload: bytes, *, qos: int, retain: bool) -> None:
        self.sent.append(Message(topic, payload, qos, retain))

    def subscribe(self, topic: str, *, qos: int) -> None:
        self.subscriptions.append(topic)

    def disconnect(self) -> None:
        self.disconnected = True


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    eng = create_db_engine(tmp_path / "caudal.db")
    upgrade_to_head(eng)
    yield eng
    eng.dispose()


@pytest.fixture
def factory(engine: Engine) -> sessionmaker[Session]:
    return make_session_factory(engine)


@pytest.fixture
def world(factory: sessionmaker[Session]) -> sessionmaker[Session]:
    with factory.begin() as s:
        inst = m.Institution(name="SENTINEL_INSTITUTION_FOXTROT")
        s.add(inst)
        ana = m.Holder(display_name="Ana", sensor_slug="ana")
        ben = m.Holder(display_name="Ben", sensor_slug="ben")
        s.add_all([ana, ben])
        s.flush()

        def account(name: str, kind: m.AccountType, cash: bool) -> m.Account:
            row = m.Account(
                institution_id=inst.id, name=name, type=kind, currency="EUR",
                cash_tracking=cash, counts_as_liquidity=cash,
            )  # fmt: skip
            s.add(row)
            s.flush()
            s.add_all(
                [
                    m.AccountHolder(account_id=row.id, holder_id=ana.id, share_pct=D(60)),
                    m.AccountHolder(account_id=row.id, holder_id=ben.id, share_pct=D(40)),
                ]
            )
            return row

        cur = account("SENTINEL_ACCOUNT_ECHO", m.AccountType.CURRENT, True)
        fund_acc = account("Funds", m.AccountType.FUND_ACCOUNT, False)
        fund = m.Instrument(
            isin="QZ0000000042", name="SENTINEL_FUND_GOLF", kind="fund",
            asset_class="equity", currency="EUR",
        )  # fmt: skip
        s.add(fund)
        s.flush()
        s.add(
            m.Price(
                instrument_id=fund.id, on_date=date(2025, 4, 8), price=D("35.50"),
                currency="EUR", source=m.PriceSourceKind.IMPORT, needs_review=False,
                fetched_at="2026-12-20T00:00:00Z",
            )
        )  # fmt: skip
        s.add(
            m.PlannedItem(
                direction=m.PlannedDirection.EXPENSE, name="SENTINEL_PLANNED_HOTEL",
                amount=D("120"), currency="EUR", first_due=date(2025, 6, 1),
                recurrence=m.Recurrence.MONTHLY, tracked_from=date(2025, 1, 1), active=True,
            )
        )  # fmt: skip
        s.add(
            m.Setting(key="timezone", value='"UTC"'),
        )
        ids = {"cur": cur.id, "fund_acc": fund_acc.id, "fund": fund.id}
        s.add(
            m.ImportBatch(
                source=m.BatchSource.PROFILE, kind=m.BatchKind.TRANSACTIONS, file_sha256="0" * 64,
                file_name="x.csv", file_size=1, status=m.BatchStatus.COMMITTED, counts="{}",
                created_by="test", committed_at="2025-04-09T10:00:00.000Z",
            )
        )  # fmt: skip
    cat = category_ids(factory)
    own: Any = {"category_source": m.CategorySource.MANUAL}
    env = cast(Any, type("Env", (), {"factory": factory}))
    rows: list[dict[str, Any]] = []
    for month in ("2025-01", "2025-02", "2025-03"):
        rows.append(
            {"account": ids["cur"], "day": f"{month}-02", "amount": "2500", "type": MT.CONTRIBUTION,
             "description": "SENTINEL_DESC_ALPHA", "counterparty": "SENTINEL_CP_BRAVO",
             "category_id": cat["income.salary"], **own}
        )  # fmt: skip
        rows.append(
            {"account": ids["cur"], "day": f"{month}-03", "amount": "-900", "type": MT.WITHDRAWAL,
             "description": "SENTINEL_DESC_ALPHA", "counterparty": "SENTINEL_CP_BRAVO",
             "category_id": cat["expense.housing"], **own}
        )  # fmt: skip
    rows.append(
        {"account": ids["fund_acc"], "day": "2025-03-05", "amount": "-300", "type": MT.BUY,
         "instrument_id": ids["fund"], "units": D(10), "price": D(30)}
    )  # fmt: skip
    add_movements(env, rows)
    with factory.begin() as s:
        s.execute(
            update(m.Category).where(m.Category.id == cat["expense.other"]).values(
                name="SENTINEL_CATEGORY_CHARLIE"
            )
        )  # fmt: skip
        s.add(
            m.CategoryRule(
                priority=1, field=m.RuleField.DESCRIPTION, op=m.RuleOp.CONTAINS,
                value="SENTINEL_RULE_DELTA", category_id=cat["expense.other"],
            )
        )  # fmt: skip
    return factory
