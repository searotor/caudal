from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from decimal import Decimal as D
from typing import Any

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.core.types import MovementType
from app.db import models as m
from tests.db import factories as f


@pytest.fixture
def s(factory: sessionmaker[Session]) -> Iterator[Session]:
    session = factory()
    session.begin()  # a write session: the guard refuses writes from a plain read session
    yield session
    session.close()


def bad(s: Session, obj: object) -> None:
    s.add(obj)
    with pytest.raises(IntegrityError):
        s.flush()
    s.rollback()


def test_foreign_keys_enforced(s: Session) -> None:
    bad(
        s,
        m.Account(
            institution_id=999,
            name="x",
            type=m.AccountType.CURRENT,
            currency="EUR",
            cash_tracking=True,
            counts_as_liquidity=True,
        ),
    )


def test_institution_name_unique_case_insensitive(s: Session) -> None:
    f.institution(s, "Alpha")
    s.commit()
    bad(s, m.Institution(name="ALPHA"))
    bad(s, m.Institution(name=""))
    bad(s, m.Institution(name="x" * 81))
    bad(s, m.Institution(name="ok", country="es"))


def test_holder_slug(s: Session) -> None:
    s.add(m.Holder(display_name="A", sensor_slug="a_1"))
    s.commit()
    bad(s, m.Holder(display_name="B", sensor_slug="Bad Slug"))
    bad(s, m.Holder(display_name="C", sensor_slug="a_1"))
    bad(s, m.Holder(display_name="A", sensor_slug="other"))


def test_account_rules(s: Session) -> None:
    inst = f.institution(s)
    acc = f.account(s, inst)
    s.commit()
    kw = dict(institution_id=inst.id, currency="EUR", counts_as_liquidity=True)
    bad(s, m.Account(name="Main", type=m.AccountType.SAVINGS, cash_tracking=True, **kw))  # unique
    bad(s, m.Account(name="n1", type=m.AccountType.SAVINGS, cash_tracking=False, **kw))
    bad(
        s,
        m.Account(
            name="n2",
            type=m.AccountType.CURRENT,
            cash_tracking=True,
            settlement_account_id=acc.id,
            **kw,
        ),
    )
    bad(
        s,
        m.Account(
            name="n3",
            type=m.AccountType.BROKERAGE,
            cash_tracking=False,
            maturity_on=date(2030, 1, 1),
            **kw,
        ),
    )
    bad(
        s,
        m.Account(
            name="n4",
            type=m.AccountType.BROKERAGE,
            cash_tracking=False,
            opened_on=date(2024, 2, 1),
            closed_on=date(2024, 1, 1),
            **kw,
        ),
    )
    bad(
        s,
        m.Account(
            name="n5",
            type=m.AccountType.BROKERAGE,
            cash_tracking=False,
            currency="eur",
            institution_id=inst.id,
            counts_as_liquidity=False,
        ),
    )
    ok = m.Account(
        name="ok",
        type=m.AccountType.BROKERAGE,
        cash_tracking=False,
        settlement_account_id=acc.id,
        institution_id=inst.id,
        currency="EUR",
        counts_as_liquidity=False,
    )
    s.add(ok)
    s.commit()
    ok.settlement_account_id = ok.id
    with pytest.raises(IntegrityError):
        s.commit()
    s.rollback()


def test_restrict_delete(s: Session) -> None:
    inst = f.institution(s)
    acc = f.account(s, inst)
    f.movement(s, acc)
    s.commit()
    s.delete(acc)
    with pytest.raises(IntegrityError):
        s.flush()
    s.rollback()


def test_account_holder_share(s: Session) -> None:
    acc = f.account(s, f.institution(s))
    h = m.Holder(display_name="H", sensor_slug="h")
    s.add(h)
    s.commit()
    bad(s, m.AccountHolder(account_id=acc.id, holder_id=h.id, share_pct=D("0")))
    bad(s, m.AccountHolder(account_id=acc.id, holder_id=h.id, share_pct=D("100.0001")))
    s.add(m.AccountHolder(account_id=acc.id, holder_id=h.id, share_pct=D("100")))
    s.commit()


def test_instrument_rules(s: Session) -> None:
    f.instrument(s, ticker="QZA", exchange_mic="XMAD", isin="QZ0000000001")
    s.commit()
    base = dict(name="x", kind="fund", asset_class="equity", currency="EUR")
    bad(s, m.Instrument(isin="QZ0000000001", **base))  # unique isin
    bad(s, m.Instrument(ticker="QZA", exchange_mic="XMAD", **base))  # partial unique
    bad(s, m.Instrument(name="x", kind="fund", asset_class="equity", currency="EUR"))  # no id
    bad(s, m.Instrument(ticker="bad ticker", **base))
    bad(s, m.Instrument(ticker="QZB", **{**base, "kind": "weird"}))
    bad(s, m.Instrument(ticker="QZB", **{**base, "asset_class": "cash"}))
    # ticker without mic: second partial index
    s.add(m.Instrument(ticker="QZC", **base))
    s.commit()
    bad(s, m.Instrument(ticker="QZC", **base))
    # same ticker on another mic is fine
    s.add(m.Instrument(ticker="QZC", exchange_mic="XPAR", **base))
    s.commit()
    # kind other needs no identifier
    s.add(m.Instrument(name="Flat", kind="other", asset_class="real_estate", currency="EUR"))
    s.commit()


def test_price_rules(s: Session) -> None:
    ins = f.instrument(s)
    s.commit()
    ok = dict(instrument_id=ins.id, currency="EUR", source=m.PriceSourceKind.MANUAL)
    s.add(m.Price(on_date=date(2024, 1, 2), price=D("10"), **ok))
    s.commit()
    bad(s, m.Price(on_date=date(2024, 1, 2), price=D("11"), **ok))  # (instrument, date) unique
    bad(s, m.Price(on_date=date(2024, 1, 3), price=D("0"), **ok))
    bad(s, m.Price(on_date=date(2024, 1, 3), price=D("-1"), **ok))


def test_fx_rate_rules(s: Session) -> None:
    bad(
        s, m.FxRate(currency="USD", on_date=date(2024, 1, 2), per_eur=D("0"), source=m.FxSource.ECB)
    )
    bad(
        s, m.FxRate(currency="usd", on_date=date(2024, 1, 2), per_eur=D("1"), source=m.FxSource.ECB)
    )


def test_alias_unique_with_null_profile(s: Session) -> None:
    ins = f.instrument(s)
    acc = f.account(s, f.institution(s))
    s.commit()
    s.add(m.InstrumentAlias(instrument_id=ins.id, alias="qz fund"))
    s.commit()
    bad(s, m.InstrumentAlias(instrument_id=ins.id, alias="qz fund"))  # partial unique
    s.add(m.AccountAlias(account_id=acc.id, alias="main"))
    s.commit()
    bad(s, m.AccountAlias(account_id=acc.id, alias="main"))


def test_movement_rules(s: Session) -> None:
    acc = f.account(s, f.institution(s))
    ins = f.instrument(s)
    s.commit()
    bad(
        s,
        m.Movement(
            account_id=acc.id,
            type=MovementType.BUY,
            trade_date=date(2024, 1, 1),
            amount=D("-1"),
            currency="EUR",
            origin=m.MovementOrigin.MANUAL,
            instrument_id=ins.id,
            price=D("0"),
        ),
    )
    bad(
        s,
        m.Movement(
            account_id=acc.id,
            type=MovementType.FEE,
            trade_date=date(2024, 1, 1),
            amount=D("-1"),
            currency="EUR",
            origin=m.MovementOrigin.MANUAL,
            fee=D("-1"),
        ),
    )
    bad(
        s,
        m.Movement(
            account_id=acc.id,
            type=MovementType.FEE,
            trade_date=date(2024, 1, 1),
            amount=D("-1"),
            currency="EUR",
            origin=m.MovementOrigin.MANUAL,
            dedupe_key="xyz",
        ),
    )
    bad(
        s,
        m.Movement(
            account_id=acc.id,
            type=MovementType.FEE,
            trade_date=date(2024, 1, 1),
            amount=D("-1"),
            currency="EUR",
            origin=m.MovementOrigin.MANUAL,
            description="x" * 501,
        ),
    )
    key = "a" * 64
    f.movement(s, acc, dedupe_key=key)
    s.commit()
    bad(
        s,
        m.Movement(
            account_id=acc.id,
            type=MovementType.CONTRIBUTION,
            trade_date=date(2024, 1, 1),
            amount=D("1"),
            currency="EUR",
            origin=m.MovementOrigin.MANUAL,
            dedupe_key=key,
        ),
    )
    # NULL dedupe keys never collide; seq defaults to 0
    a = f.movement(s, acc)
    b = f.movement(s, acc)
    s.commit()
    assert a.seq == 0
    assert b.id > a.id


def test_movement_peer_unique_and_set_null(s: Session) -> None:
    acc = f.account(s, f.institution(s))
    a = f.movement(s, acc, type=MovementType.TRANSFER_OUT, amount=D("-5"))
    b = f.movement(s, acc, type=MovementType.TRANSFER_IN, amount=D("5"))
    c = f.movement(s, acc, type=MovementType.TRANSFER_IN, amount=D("5"))
    a.transfer_peer_id = b.id
    s.commit()
    c.transfer_peer_id = b.id
    with pytest.raises(IntegrityError):
        s.commit()
    s.rollback()
    s.delete(s.get_one(m.Movement, b.id))
    s.commit()
    s.expire_all()
    assert s.get_one(m.Movement, a.id).transfer_peer_id is None


def test_movement_ids_not_reused(s: Session) -> None:
    acc = f.account(s, f.institution(s))
    last = f.movement(s, acc)
    last_id = last.id
    s.commit()
    s.delete(last)
    s.commit()
    assert f.movement(s, acc).id > last_id


def test_snapshot_partial_uniques(s: Session) -> None:
    acc = f.account(s, f.institution(s))
    s.commit()
    s.add(m.PositionSnapshot(account_id=acc.id, as_of=date(2024, 1, 31), complete=True))
    s.commit()
    bad(s, m.PositionSnapshot(account_id=acc.id, as_of=date(2024, 1, 31), complete=False))
    s.add(m.PositionSnapshot(account_id=acc.id, as_of=date(2024, 2, 29), complete=True))
    s.commit()


def test_declared_position_rules(s: Session) -> None:
    acc = f.account(s, f.institution(s))
    ins = f.instrument(s)
    snap = m.PositionSnapshot(account_id=acc.id, as_of=date(2024, 1, 31), complete=True)
    s.add(snap)
    s.commit()
    bad(s, m.DeclaredPosition(snapshot_id=snap.id, instrument_id=ins.id, currency="EUR"))
    bad(
        s,
        m.DeclaredPosition(
            snapshot_id=snap.id, instrument_id=ins.id, units=D("-1"), currency="EUR"
        ),
    )
    s.add(m.DeclaredPosition(snapshot_id=snap.id, instrument_id=None, value=D("5"), currency="EUR"))
    s.commit()
    bad(
        s, m.DeclaredPosition(snapshot_id=snap.id, instrument_id=None, value=D("6"), currency="EUR")
    )
    s.add(
        m.DeclaredPosition(snapshot_id=snap.id, instrument_id=ins.id, units=D("1"), currency="EUR")
    )
    s.commit()
    bad(
        s,
        m.DeclaredPosition(snapshot_id=snap.id, instrument_id=ins.id, units=D("2"), currency="EUR"),
    )
    s.delete(s.get_one(m.PositionSnapshot, snap.id))  # cascades to lines
    s.commit()
    assert s.query(m.DeclaredPosition).count() == 0


def test_price_source_rules(s: Session) -> None:
    ins = f.instrument(s)
    s.commit()
    ok = dict(instrument_id=ins.id, provider_symbol="QZ.A", enabled=True)
    s.add(m.InstrumentPriceSource(provider="p1", priority=1, **ok))
    s.commit()
    bad(s, m.InstrumentPriceSource(provider="p2", priority=1, **ok))  # priority unique
    bad(s, m.InstrumentPriceSource(provider="p3", priority=10, **ok))
    bad(
        s,
        m.InstrumentPriceSource(
            provider="p3",
            priority=2,
            instrument_id=ins.id,
            provider_symbol="http://x/y",
            enabled=True,
        ),
    )


def test_import_tables(s: Session) -> None:
    prof = m.ImportProfile(
        name="p",
        kind=m.ProfileKind.TRANSACTIONS,
        schema_version=1,
        yaml="a: 1",
        sha256="0" * 64,
        status=m.ProfileStatus.UNVERIFIED,
    )
    s.add(prof)
    s.commit()
    assert prof.origin is m.ProfileOrigin.USER
    assert prof.revision == 1
    bad(
        s,
        m.ImportProfile(
            name="q",
            kind=m.ProfileKind.CASH,
            schema_version=1,
            yaml="a",
            sha256="zz",
            status=m.ProfileStatus.UNVERIFIED,
        ),
    )
    batch = m.ImportBatch(
        source=m.BatchSource.PROFILE,
        profile_id=prof.id,
        kind=m.BatchKind.TRANSACTIONS,
        file_sha256="1" * 64,
        file_name="f.csv",
        file_size=3,
        status=m.BatchStatus.PREVIEW,
        counts="{}",
        created_by="user:1",
    )
    s.add(batch)
    s.commit()
    bad(
        s,
        m.ImportBatch(
            source=m.BatchSource.PROFILE,
            kind=m.BatchKind.TRANSACTIONS,
            file_sha256="1" * 64,
            file_name="f.csv",
            file_size=3,
            status=m.BatchStatus.PREVIEW,
            counts="not json",
            created_by="u",
        ),
    )
    s.add(
        m.ImportRow(
            batch_id=batch.id, sheet_index=0, row_number=1, status=m.RowStatus.OK, payload="{}"
        )
    )
    s.commit()
    s.delete(batch)
    s.commit()
    assert s.query(m.ImportRow).count() == 0


def test_planned_item_rules(s: Session) -> None:
    base: dict[str, Any] = dict(
        direction=m.PlannedDirection.EXPENSE,
        name="n",
        currency="EUR",
        first_due=date(2025, 1, 1),
        recurrence=m.Recurrence.NONE,
        tracked_from=date(2025, 1, 1),
        active=True,
    )
    five = D("5")
    bad(s, m.PlannedItem(amount=D("0"), **base))
    bad(s, m.PlannedItem(amount=five, until=date(2024, 1, 1), **base))
    bad(s, m.PlannedItem(amount=five, amount_min=D("1"), **base))  # a range on a fixed one
    bad(s, m.PlannedItem(amount=five, months="6,12", **base))
    for text_ in ("6;12", "a", ",6", "6,", "6,,12", "0", "13", "6,13", "6,6", "12,6", "06", "1,1"):
        yearly = {**base, "recurrence": m.Recurrence.MONTHS}
        bad(s, m.PlannedItem(amount=five, months=text_, **yearly))
    bad(s, m.PlannedItem(amount=five, **{**base, "recurrence": m.Recurrence.MONTHS}))
    bad(s, m.PlannedItem(amount=five, counterparty_key="x" * 64, **base))
    s.add(m.PlannedItem(amount=five, until=date(2026, 1, 1), **base))
    s.add(
        m.PlannedItem(
            amount=five,
            amount_kind=m.AmountKind.VARIABLE,
            amount_min=D("0"),
            amount_max=D("9"),
            months="6,12",
            **{**base, "recurrence": m.Recurrence.MONTHS},
        )
    )
    s.commit()


def test_one_applied_link_per_movement_and_per_occurrence(s: Session) -> None:
    account = f.account(s, f.institution(s), name="Cur")
    moves = [
        m.Movement(
            account_id=account.id,
            type=MovementType.WITHDRAWAL,
            trade_date=date(2025, 1, 1),
            seq=n,
            amount=D("-5"),
            currency="EUR",
            origin=m.MovementOrigin.MANUAL,
        )
        for n in (1, 2)
    ]
    items = [
        m.PlannedItem(
            direction=m.PlannedDirection.EXPENSE,
            name=f"Item {n}",
            amount=D("5"),
            currency="EUR",
            first_due=date(2025, 1, 1),
            recurrence=m.Recurrence.MONTHLY,
            tracked_from=date(2025, 1, 1),
            active=True,
        )
        for n in (1, 2)
    ]
    s.add_all([*moves, *items])
    s.commit()

    def link(item: int, due: date, movement: int) -> m.PlannedLink:
        return m.PlannedLink(
            item_id=items[item].id,
            due_on=due,
            movement_id=moves[movement].id,
            status=m.PlannedLinkStatus.APPLIED,
            created_by="u",
        )

    january, february = date(2025, 1, 1), date(2025, 2, 1)
    s.add(link(0, january, 0))
    s.commit()
    bad(s, link(1, february, 0))  # the same movement
    bad(s, link(0, january, 1))  # the same occurrence
    s.add(link(0, february, 1))
    s.commit()


def test_users_and_sessions(s: Session) -> None:
    u = m.AppUser(
        username="alice",
        password_hash="$argon2id$x",
        locale=m.Locale.EN,
        must_change_password=False,
        password_changed_at="2024-01-01T00:00:00.000Z",
    )
    s.add(u)
    s.commit()
    assert u.role.value == "guest"
    assert u.failed_logins == 0
    assert u.disabled is False
    bad(
        s,
        m.AppUser(
            username="alice",
            password_hash="x",
            locale=m.Locale.EN,
            must_change_password=False,
            password_changed_at="t",
        ),
    )
    bad(
        s,
        m.AppUser(
            username="ab",
            password_hash="x",
            locale=m.Locale.EN,
            must_change_password=False,
            password_changed_at="t",
        ),
    )
    sess = m.UserSession(
        token_sha256="a" * 64,
        public_id="b" * 32,
        user_id=u.id,
        created_at="t",
        last_seen_at="t",
        idle_expires_at="t",
        absolute_expires_at="t",
    )
    s.add(sess)
    s.commit()
    s.delete(u)
    s.commit()
    assert s.query(m.UserSession).count() == 0


def test_ha_user(s: Session) -> None:
    s.add(m.HaUser(ha_user_id="a" * 32, first_seen_at="t", last_seen_at="t", bound_admin_name="n"))
    s.commit()
    bad(s, m.HaUser(ha_user_id="a" * 32, first_seen_at="t", last_seen_at="t"))
    bad(s, m.HaUser(ha_user_id="b" * 31, first_seen_at="t", last_seen_at="t"))
    bad(s, m.HaUser(ha_user_id="c" * 32, first_seen_at="t", last_seen_at="t", bound_admin_name="n"))


def test_audit_log_table_checks(s: Session) -> None:
    conn = s.connection()
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError as IE

    with pytest.raises(IE):
        conn.execute(
            text(
                "INSERT INTO audit_log(at, actor_kind, action, outcome, detail) "
                "VALUES ('t','system','x','ok', :d)"
            ),
            {"d": "x" * 3000},
        )
    s.rollback()


def test_setting_requires_json(s: Session) -> None:
    bad(s, m.Setting(key="k", value="{not json"))
    s.add(m.Setting(key="base_currency", value='"EUR"'))
    s.commit()


def test_daily_cache_checks(s: Session) -> None:
    a = f.account(s, f.institution(s))
    b = f.account(s, s.get_one(m.Institution, a.institution_id), name="B")
    s.commit()
    d = date(2024, 1, 2)
    bad(s, m.DailyFlow(on_date=d, from_account_id=None, to_account_id=None, value_base=D("1")))
    bad(s, m.DailyFlow(on_date=d, from_account_id=a.id, to_account_id=a.id, value_base=D("1")))
    bad(s, m.DailyFlow(on_date=d, from_account_id=a.id, to_account_id=b.id, value_base=D("0")))
    s.add(m.DailyFlow(on_date=d, from_account_id=a.id, to_account_id=None, value_base=D("1")))
    s.commit()
    bad(s, m.DailyFlow(on_date=d, from_account_id=a.id, to_account_id=None, value_base=D("2")))
    s.add(m.DailyFlow(on_date=d, from_account_id=None, to_account_id=a.id, value_base=D("2")))
    s.commit()
    s.add(
        m.DailyAccountValue(
            account_id=a.id, on_date=d, value_base=D("1"), cost_base=D("1"), flags=0
        )
    )
    s.commit()
    s.delete(a)  # account has cascade caches but also no movements: fine
    s.commit()
    assert s.query(m.DailyAccountValue).count() == 0
    assert s.query(m.DailyFlow).count() == 0


def test_timestamps_utc_z(s: Session) -> None:
    inst = f.institution(s)
    s.commit()
    assert inst.created_at.endswith("Z")
    assert inst.created_at == inst.updated_at
    first = inst.updated_at
    inst.notes = "n"
    s.commit()
    assert inst.updated_at >= first
    assert inst.updated_at.endswith("Z")


def test_split_rules(s: Session) -> None:
    """SPEC 4.3 split: ratio exactly on splits, 1..10^6, != 1:1; no units, price, cash or peer."""
    acc = f.account(s, f.institution(s))
    ins = f.instrument(s)
    s.commit()

    def split(**kw: object) -> m.Movement:
        values: dict[str, object] = {
            "account_id": acc.id,
            "instrument_id": ins.id,
            "type": MovementType.SPLIT,
            "trade_date": date(2024, 3, 1),
            "amount": D("0"),
            "currency": "EUR",
            "origin": m.MovementOrigin.MANUAL,
            "split_from": 1,
            "split_to": 10,
        }
        values.update(kw)
        return m.Movement(**values)

    ok = split()
    s.add(ok)
    s.add(split(split_from=10, split_to=1, trade_date=date(2024, 4, 1), amount_base=D("0")))
    s.commit()
    assert (ok.split_from, ok.split_to) == (1, 10)

    bad(s, split(split_from=None))
    bad(s, split(split_to=None))
    bad(s, split(split_from=0))
    bad(s, split(split_to=1_000_001))
    bad(s, split(split_from=3, split_to=3))
    bad(s, split(instrument_id=None))
    bad(s, split(units=D("1")))
    bad(s, split(price=D("1")))
    bad(s, split(amount=D("-1")))
    bad(s, split(amount_base=D("1")))
    bad(s, split(fee=D("0")))
    bad(s, split(tax=D("0")))
    bad(s, split(cost_override=D("0")))
    bad(s, split(cash_account_id=acc.id))
    # a ratio on any other type is rejected
    bad(s, f_movement_with_ratio(acc))


def f_movement_with_ratio(acc: m.Account) -> m.Movement:
    return m.Movement(
        account_id=acc.id,
        type=MovementType.CONTRIBUTION,
        trade_date=date(2024, 1, 1),
        amount=D("1"),
        currency="EUR",
        origin=m.MovementOrigin.MANUAL,
        split_from=1,
        split_to=2,
    )
