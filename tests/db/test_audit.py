from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date
from decimal import Decimal as D
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.types import SYSTEM_ACTOR, Actor, MovementType, Role
from app.db import models as m
from app.db.audit import AuditAction, acting_as, write_audit
from tests.db import factories as f

SENTINEL = "SENTINEL-Zq9"
AMOUNT = D("7777.7777")

EXCLUDED = {
    "import_grid_row",  # working copy of a preview; its edits are audited as import.grid_edit
    "import_edit_tombstone",  # written and removed by import.commit / import.rollback
    "import_same_row",  # the same
    "counterparty_group_key",  # audited as counterparty.merge / counterparty.split
    "counterparty_dismissal",  # audited as counterparty.dismiss
    "audit_log",
    "import_row",
    "price_replaced",
    "user_session",
    "daily_account_value",
    "daily_flow",
    "provider_usage",
    # the plan of a finished month, written once by the daily job
    "budget_month",
    "budget_month_line",
    # phase 8c: index points (like the price cache history) and shipped reference data
    "value_index",
    "depreciation_table",
}


def rows(s: Session) -> list[m.AuditLog]:
    return list(s.scalars(select(m.AuditLog).order_by(m.AuditLog.id)))


def test_every_table_is_audited_or_explicitly_excluded() -> None:
    audited = {c.__tablename__ for c in m.AUDITED_TABLES}
    assert audited | EXCLUDED == set(m.Base.metadata.tables)
    assert not audited & EXCLUDED
    for table in audited:
        for op in ("create", "update", "delete"):
            assert AuditAction(f"{table}.{op}")


# name -> (builder returning the object, mutator touching one non-timestamp column)
def _builders() -> dict[str, tuple[Callable[[Session], Any], Callable[[Any], None]]]:
    def inst(s: Session) -> m.Institution:
        return f.institution(s, SENTINEL)

    def holder(s: Session) -> m.Holder:
        o = m.Holder(display_name=SENTINEL, sensor_slug="sentinel")
        s.add(o)
        return o

    def portfolio(s: Session) -> m.Portfolio:
        o = m.Portfolio(name=SENTINEL, max_sale_cost=AMOUNT)
        s.add(o)
        return o

    def deposit(s: Session) -> m.Deposit:
        a = f.account(s, f.institution(s, "Other"))
        mv = f.movement(s, a, type=MovementType.WITHDRAWAL, amount=-AMOUNT)
        o = m.Deposit(
            account_id=a.id,
            open_movement_id=mv.id,
            currency="EUR",
            principal=AMOUNT,
            opened_on=mv.trade_date,
            matures_on=date(2025, 1, 2),
            created_by="system:",
        )
        s.add(o)
        return o

    def account(s: Session) -> m.Account:
        return f.account(s, f.institution(s, "Other"), name=SENTINEL)

    def acc_holder(s: Session) -> m.AccountHolder:
        a = f.account(s, f.institution(s, "Other"))
        h = m.Holder(display_name="h", sensor_slug="h")
        s.add(h)
        s.flush()
        o = m.AccountHolder(account_id=a.id, holder_id=h.id, share_pct=AMOUNT % 100)
        s.add(o)
        return o

    def instrument(s: Session) -> m.Instrument:
        return f.instrument(s, name=SENTINEL)

    def price_source(s: Session) -> m.InstrumentPriceSource:
        i = f.instrument(s)
        o = m.InstrumentPriceSource(
            instrument_id=i.id, provider="p", provider_symbol=SENTINEL, priority=1, enabled=True
        )
        s.add(o)
        return o

    def instr_alias(s: Session) -> m.InstrumentAlias:
        o = m.InstrumentAlias(instrument_id=f.instrument(s).id, alias=SENTINEL)
        s.add(o)
        return o

    def acc_alias(s: Session) -> m.AccountAlias:
        o = m.AccountAlias(account_id=f.account(s, f.institution(s)).id, alias=SENTINEL)
        s.add(o)
        return o

    def price(s: Session) -> m.Price:
        o = m.Price(
            instrument_id=f.instrument(s).id,
            on_date=date(2024, 1, 2),
            price=AMOUNT,
            currency="EUR",
            source=m.PriceSourceKind.MANUAL,
        )
        s.add(o)
        return o

    def fx(s: Session) -> m.FxRate:
        o = m.FxRate(
            currency="USD", on_date=date(2024, 1, 2), per_eur=D("1.0856"), source=m.FxSource.ECB
        )
        s.add(o)
        return o

    def mov(s: Session) -> m.Movement:
        return f.movement(
            s,
            f.account(s, f.institution(s)),
            amount=AMOUNT,
            description=SENTINEL,
            counterparty=SENTINEL,
            type=MovementType.CONTRIBUTION,
        )

    def snap(s: Session) -> m.PositionSnapshot:
        o = m.PositionSnapshot(
            account_id=f.account(s, f.institution(s)).id, as_of=date(2024, 1, 31), complete=True
        )
        s.add(o)
        return o

    def declared(s: Session) -> m.DeclaredPosition:
        sn = snap(s)
        s.flush()
        o = m.DeclaredPosition(snapshot_id=sn.id, value=AMOUNT, currency="EUR")
        s.add(o)
        return o

    def profile(s: Session) -> m.ImportProfile:
        o = m.ImportProfile(
            name=SENTINEL,
            kind=m.ProfileKind.CASH,
            schema_version=1,
            yaml=f"name: {SENTINEL}",
            sha256="0" * 64,
            status=m.ProfileStatus.UNVERIFIED,
        )
        s.add(o)
        return o

    def batch(s: Session) -> m.ImportBatch:
        o = m.ImportBatch(
            source=m.BatchSource.PROFILE,
            kind=m.BatchKind.CASH,
            file_sha256="1" * 64,
            file_name=f"{SENTINEL}.csv",
            file_size=1,
            status=m.BatchStatus.PREVIEW,
            counts="{}",
            created_by="u",
        )
        s.add(o)
        return o

    def planned(s: Session) -> m.PlannedItem:
        o = m.PlannedItem(
            direction=m.PlannedDirection.EXPENSE,
            name=SENTINEL,
            amount=AMOUNT,
            currency="EUR",
            first_due=date(2025, 1, 1),
            recurrence=m.Recurrence.NONE,
            tracked_from=date(2025, 1, 1),
            active=True,
        )
        s.add(o)
        return o

    def planned_link(s: Session) -> m.PlannedLink:
        item, movement = planned(s), mov(s)
        s.flush()
        o = m.PlannedLink(
            item_id=item.id,
            due_on=date(2025, 1, 1),
            movement_id=movement.id,
            status=m.PlannedLinkStatus.APPLIED,
            created_by="u",
        )
        s.add(o)
        return o

    def dismissal(s: Session) -> m.ForecastDismissal:
        o = m.ForecastDismissal(
            direction=m.PlannedDirection.EXPENSE,
            group_kind=m.GroupKind.COUNTERPARTY,
            group_key="0" * 64,
            created_by="u",
        )
        s.add(o)
        return o

    def category(s: Session) -> m.Category:
        o = m.Category(kind=m.CategoryKindEnum.EXPENSE, name=SENTINEL)
        s.add(o)
        return o

    def counterparty_group(s: Session) -> m.CounterpartyGroup:
        o = m.CounterpartyGroup(name=SENTINEL)
        s.add(o)
        return o

    def category_rule(s: Session) -> m.CategoryRule:
        cat = category(s)
        s.flush()
        o = m.CategoryRule(
            priority=1,
            field=m.RuleField.DESCRIPTION,
            op=m.RuleOp.CONTAINS,
            value=SENTINEL,
            category_id=cat.id,
            active=True,
        )
        s.add(o)
        return o

    def user(s: Session) -> m.AppUser:
        o = m.AppUser(
            username=SENTINEL.lower(),
            password_hash="$argon2id$" + SENTINEL,
            locale=m.Locale.ES,
            must_change_password=False,
            password_changed_at="2024-01-01T00:00:00.000Z",
        )
        s.add(o)
        return o

    def grant(s: Session) -> m.HaGrant:
        o = m.HaGrant(ha_username=SENTINEL.lower(), role=Role.VIEWER, created_by="system:")
        s.add(o)
        return o

    def ha(s: Session) -> m.HaUser:
        o = m.HaUser(
            ha_user_id="a" * 32,
            ha_username=SENTINEL,
            display_name=SENTINEL,
            first_seen_at="t",
            last_seen_at="t",
        )
        s.add(o)
        return o

    def setting(s: Session) -> m.Setting:
        o = m.Setting(key="tolerance_cash", value='"0.01"')
        s.add(o)
        return o

    def set_(attr: str, value: Any) -> Callable[[Any], None]:
        return lambda o: setattr(o, attr, value)

    return {
        "institution": (inst, set_("notes", SENTINEL)),
        "holder": (holder, set_("display_name", SENTINEL + "2")),
        "account": (account, set_("number_hint", SENTINEL[:8])),
        "account_holder": (acc_holder, set_("share_pct", D("50"))),
        "instrument": (instrument, set_("name", SENTINEL + "2")),
        "instrument_price_source": (price_source, set_("priority", 2)),
        "instrument_alias": (instr_alias, set_("alias", SENTINEL + "2")),
        "account_alias": (acc_alias, set_("alias", SENTINEL + "2")),
        "price": (price, set_("price", AMOUNT + 1)),
        "fx_rate": (fx, set_("per_eur", D("2"))),
        "movement": (mov, set_("amount", AMOUNT + 1)),
        "portfolio": (portfolio, set_("max_sale_cost", AMOUNT + 1)),
        "deposit": (deposit, set_("matures_on", date(2025, 2, 3))),
        "position_snapshot": (snap, set_("complete", False)),
        "declared_position": (declared, set_("value", AMOUNT + 1)),
        "import_profile": (profile, set_("name", SENTINEL + "2")),
        "import_batch": (batch, set_("status", m.BatchStatus.COMMITTED)),
        "planned_item": (planned, set_("amount", AMOUNT + 1)),
        "planned_link": (planned_link, set_("status", m.PlannedLinkStatus.DISMISSED)),
        "forecast_dismissal": (dismissal, set_("group_key", "1" * 64)),
        "category": (category, set_("name", SENTINEL + "2")),
        "counterparty_group": (counterparty_group, set_("name", SENTINEL + "2")),
        "category_rule": (category_rule, set_("value", SENTINEL + "2")),
        "app_user": (user, set_("locale", m.Locale.EN)),
        "ha_user": (ha, set_("assigned_role", Role.VIEWER)),
        "ha_grant": (grant, set_("created_by", "x")),
        "setting": (setting, set_("value", '"0.02"')),
    }


@pytest.mark.parametrize("table", sorted(_builders()))
def test_create_update_delete_leave_rows_without_values(
    factory: sessionmaker[Session], table: str
) -> None:
    build, mutate = _builders()[table]
    with factory.begin() as s:
        obj = build(s)
        s.flush()
        before = len(rows(s))
        # setup rows of dependencies are audited too; look only at this table
    with factory.begin() as s:
        assert [r.action for r in rows(s) if r.object_type == table] == [f"{table}.create"]
    with factory.begin() as s:
        obj = s.merge(obj)
        mutate(obj)
    with factory.begin() as s:
        assert [r.action for r in rows(s) if r.object_type == table][-1] == f"{table}.update"
    with factory.begin() as s:
        s.delete(s.merge(obj))
    with factory.begin() as s:
        got = [r for r in rows(s) if r.object_type == table]
        assert [r.action for r in got] == [f"{table}.{op}" for op in ("create", "update", "delete")]
        assert before > 0
        for r in rows(s):
            assert r.outcome is m.AuditOutcome.OK
            assert r.actor_kind is m.ActorKind.SYSTEM
            assert r.actor_id is None
            dump = json.dumps([r.detail, r.object_type, r.action, r.actor_id])
            assert SENTINEL not in dump
            assert "7777" not in dump
            assert "argon2" not in dump
            if r.detail is not None:
                assert len(r.detail.encode()) <= 2048
                parsed = json.loads(r.detail)
                assert set(parsed) <= {"cols", "pk", "key"}
        upd = got[1]
        assert upd.detail is not None
        assert json.loads(upd.detail)["cols"]


def test_update_detail_lists_only_column_names(factory: sessionmaker[Session]) -> None:
    with factory.begin() as s:
        acc = f.account(s, f.institution(s))
        mv = f.movement(s, acc, amount=AMOUNT, description=SENTINEL)
        mid = mv.id
    with factory.begin() as s:
        mv2 = s.get_one(m.Movement, mid)
        mv2.amount = D("1")
        mv2.description = "changed"
    with factory() as s:
        last = [r for r in rows(s) if r.action == "movement.update"][-1]
        assert last.object_id == mid
        assert json.loads(last.detail or "{}") == {"cols": ["amount", "description"]}


def test_noop_update_and_telemetry_do_not_audit(factory: sessionmaker[Session]) -> None:
    with factory.begin() as s:
        o = m.HaUser(ha_user_id="a" * 32, first_seen_at="t", last_seen_at="t")
        s.add(o)
    with factory.begin() as s:
        o = s.scalars(select(m.HaUser)).one()
        o.last_seen_at = "t2"  # telemetry only
        o.first_seen_at = "t"  # same value: no change
    with factory() as s:
        assert [r.action for r in rows(s)] == ["ha_user.create"]


def test_composite_key_uses_pk_in_detail(factory: sessionmaker[Session]) -> None:
    with factory.begin() as s:
        a = f.account(s, f.institution(s))
        h = m.Holder(display_name="h", sensor_slug="h")
        s.add(h)
        s.flush()
        s.add(m.AccountHolder(account_id=a.id, holder_id=h.id, share_pct=D("100")))
    with factory() as s:
        r = next(x for x in rows(s) if x.object_type == "account_holder")
        assert r.object_id is None
        assert json.loads(r.detail or "{}")["pk"].keys() == {"account_id", "holder_id"}


def test_actor_comes_from_contextvar(factory: sessionmaker[Session]) -> None:
    with acting_as(Actor(kind="user", id="7", role=Role.ADMIN)), factory.begin() as s:
        f.institution(s)
    with acting_as(Actor(kind="ha", id="3", role=Role.VIEWER)), factory.begin() as s:
        f.institution(s, "Second")
    with factory() as s:
        got = rows(s)
        assert (got[0].actor_kind.value, got[0].actor_id) == ("user", "7")
        assert (got[1].actor_kind.value, got[1].actor_id) == ("ha", "3")
    with factory.begin() as s:
        f.institution(s, "Third")
        assert rows(s)[-1].actor_kind.value == SYSTEM_ACTOR.kind


def test_rollback_discards_audit_rows(factory: sessionmaker[Session]) -> None:
    with factory() as s:
        s.begin()
        f.institution(s)
        s.rollback()
    with factory() as s:
        assert rows(s) == []


def test_write_audit_explicit_and_detail_filter(factory: sessionmaker[Session]) -> None:
    with factory.begin() as s:
        write_audit(
            s.connection(),
            AuditAction.LOGIN_FAIL,
            outcome=m.AuditOutcome.DENIED,
            detail={"reason": "bad_password", "n": 3},
        )
        with pytest.raises(ValueError):
            write_audit(s.connection(), AuditAction.LOGIN_FAIL, detail={"user": "Alice Smith"})
        with pytest.raises(ValueError):
            write_audit(s.connection(), AuditAction.LOGIN_FAIL, detail={"k": "x" * 3000})
        with pytest.raises(ValueError):
            write_audit(s.connection(), AuditAction.LOGIN_FAIL, detail={"k": 1.5})
        with pytest.raises(ValueError):  # free-text keys cannot smuggle values either
            write_audit(s.connection(), AuditAction.LOGIN_FAIL, detail={"Alice Smith 12.34": 1})
        with pytest.raises(ValueError):
            write_audit(s.connection(), AuditAction.LOGIN_FAIL, detail={"pk": {"Alice": 1}})
    with factory() as s:
        (r,) = rows(s)
        assert r.action == "login.fail"
        assert r.outcome is m.AuditOutcome.DENIED


def test_excluded_tables_are_not_audited(factory: sessionmaker[Session]) -> None:
    with factory.begin() as s:
        a = f.account(s, f.institution(s))
        s.add(
            m.DailyAccountValue(
                account_id=a.id,
                on_date=date(2024, 1, 1),
                value_base=D("1"),
                cost_base=D("1"),
                flags=0,
            )
        )
    with factory() as s:
        assert {r.object_type for r in rows(s)} == {"institution", "account"}
