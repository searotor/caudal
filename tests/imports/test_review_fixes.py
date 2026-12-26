"""Fixes of the independent review of phase 3 (prices restored on rollback, opening balance,
Portfolio Performance prices and rollback, split proportions)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.types import MovementType, split_proportions
from app.db import models as m
from app.db.engine import create_db_engine, make_session_factory, upgrade_to_head
from app.imports.catalog import import_profile_yaml, verify_profile
from app.imports.profile import ImportProfile
from app.imports.types import ImportTarget
from app.prices.price_csv import PriceCsvImporter
from app.prices.store import (
    SplitConflict,
    adjust_reference,
    rollback_batch_prices,
    split_events,
    write_price,
)
from tests.imports.pp_support import ADMIN, VIEWER, Doc, PpEnv, default_mapping
from tests.imports.service_support import Env, add_profile, count, seed
from tests.imports.test_service_kinds import CASH_PROFILE, STATEMENT

pytest_plugins = ["tests.imports.pp_fixtures"]

D = Decimal
DAY = date(2024, 5, 6)
PK = m.PriceSourceKind


@pytest.fixture
def factory(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    engine = create_db_engine(tmp_path / "caudal.db")
    upgrade_to_head(engine)
    yield make_session_factory(engine)
    engine.dispose()


def _batch(s: Session) -> int:
    batch = m.ImportBatch(
        source=m.BatchSource.PRICE_CSV, kind=m.BatchKind.PRICES, file_sha256="0" * 64,
        file_name="x.csv", file_size=1, status=m.BatchStatus.COMMITTED, counts="{}",
        created_by="user:1",
    )  # fmt: skip
    s.add(batch)
    s.flush()
    return batch.id


def _instrument(s: Session) -> m.Instrument:
    ins = m.Instrument(
        isin="QZ0000000009", name="Qz Alpha Fund", kind="fund", asset_class="equity",
        currency="EUR",
    )  # fmt: skip
    s.add(ins)
    s.flush()
    return ins


def _price(factory: sessionmaker[Session]) -> m.Price | None:
    with factory() as s:
        row = s.scalars(select(m.Price)).one_or_none()
        if row is not None:
            s.expunge(row)
        return row


def _put(
    factory: sessionmaker[Session], ins_id: int, batch: int | None, value: str, kind: PK, **kw: str
) -> None:
    with factory.begin() as s:
        ins = s.get(m.Instrument, ins_id)
        assert ins is not None
        write_price(s, ins, DAY, D(value), source=kind, import_batch_id=batch, **kw)


def _roll(factory: sessionmaker[Session], batch: int) -> None:
    with factory.begin() as s:
        rollback_batch_prices(s, batch)


def _chain(factory: sessionmaker[Session]) -> tuple[int, int, int]:
    """A provider price, replaced by batch A, whose price is replaced by batch B."""
    with factory.begin() as s:
        ins_id = _instrument(s).id
        a, b = _batch(s), _batch(s)
    _put(factory, ins_id, None, "10", PK.PROVIDER, provider="ecb")
    _put(factory, ins_id, a, "11", PK.IMPORT)
    _put(factory, ins_id, b, "12", PK.IMPORT)
    return ins_id, a, b


def test_rollback_restores_the_replaced_price(factory: sessionmaker[Session]) -> None:
    with factory.begin() as s:
        ins_id = _instrument(s).id
        a = _batch(s)
    _put(factory, ins_id, None, "10", PK.PROVIDER, provider="ecb")
    _put(factory, ins_id, a, "11", PK.IMPORT)
    row = _price(factory)
    assert row is not None and (row.price, row.import_batch_id) == (D("11"), a)
    _roll(factory, a)
    row = _price(factory)
    assert row is not None
    assert (row.source, row.provider, row.price, row.import_batch_id) == (
        PK.PROVIDER, "ecb", D("10"), None
    )  # fmt: skip
    with factory() as s:
        assert s.scalars(select(m.PriceReplaced)).first() is None


def test_rollback_in_any_order_never_resurrects(factory: sessionmaker[Session]) -> None:
    _ins, a, b = _chain(factory)
    _roll(factory, b)  # newest first: A's price is back
    row = _price(factory)
    assert row is not None and (row.price, row.import_batch_id) == (D("11"), a)
    _roll(factory, a)
    row = _price(factory)
    assert row is not None and (row.source, row.price) == (PK.PROVIDER, D("10"))


def test_oldest_first_leaves_the_newer_price_and_then_the_original(
    factory: sessionmaker[Session],
) -> None:
    _ins, a, b = _chain(factory)
    _roll(factory, a)  # B's price stays: it is not A's
    row = _price(factory)
    assert row is not None and (row.price, row.import_batch_id) == (D("12"), b)
    _roll(factory, b)  # and B gives back what A had replaced, not A's rolled back price
    row = _price(factory)
    assert row is not None and (row.source, row.price) == (PK.PROVIDER, D("10"))


def test_a_price_added_by_a_rolled_back_batch_is_not_resurrected(
    factory: sessionmaker[Session],
) -> None:
    with factory.begin() as s:
        ins_id = _instrument(s).id
        a, b = _batch(s), _batch(s)
    _put(factory, ins_id, a, "11", PK.IMPORT)  # new
    _put(factory, ins_id, b, "12", PK.IMPORT)  # replaces A's
    _roll(factory, a)
    _roll(factory, b)
    assert _price(factory) is None


def test_a_manual_price_over_an_import_is_left_alone(factory: sessionmaker[Session]) -> None:
    with factory.begin() as s:
        ins_id = _instrument(s).id
        a = _batch(s)
    _put(factory, ins_id, None, "10", PK.PROVIDER, provider="ecb")
    _put(factory, ins_id, a, "11", PK.IMPORT)
    _put(factory, ins_id, None, "13", PK.MANUAL)
    _roll(factory, a)
    row = _price(factory)
    assert row is not None and (row.source, row.price) == (PK.MANUAL, D("13"))
    with factory() as s:
        assert s.scalars(select(m.PriceReplaced)).first() is None


def test_price_csv_rollback_restores_the_replaced_price(factory: sessionmaker[Session]) -> None:
    with factory.begin() as s:
        ins_id = _instrument(s).id
    _put(factory, ins_id, None, "10", PK.PROVIDER, provider="ecb")
    importer = PriceCsvImporter(factory, today=lambda: date(2026, 12, 20))
    data = b"instrument;date;price;currency\nQZ0000000009;2024-05-06;10.5;EUR\n"
    pv = importer.preview(data, "p.csv", ADMIN)
    importer.commit(pv.batch_id, ADMIN)
    row = _price(factory)
    assert row is not None and row.source is PK.CSV
    importer.rollback(pv.batch_id, ADMIN)
    row = _price(factory)
    assert row is not None and (row.source, row.provider, row.price) == (
        PK.PROVIDER, "ecb", D("10")
    )  # fmt: skip


# ------------------------------------------------------------------ opening balance (A3)

OLD_STATEMENT = (
    b"Date;Concept;Amount;Balance\n"
    b"20/02/2024;Interest February;1,00;801,00\n"
    b"15/02/2024;Coffee;-9,00;800,00\n"
)


def test_an_older_statement_does_not_duplicate_the_opening_balance(env: Env) -> None:
    ids = seed(env)
    pid = add_profile(env, CASH_PROFILE)
    target = ImportTarget(account_id=ids["cash"])
    env.importer.commit(env.importer.preview(STATEMENT, pid, target, ADMIN).batch_id, ADMIN)
    pv = env.importer.preview(OLD_STATEMENT, pid, target, ADMIN)
    assert pv.counts["skipped"] == 1 and pv.counts["ok"] == 2 and pv.can_commit
    assert any(i.code == "W_OPENING_SKIPPED" for i in pv.issues)
    env.importer.commit(pv.batch_id, ADMIN)
    with env.factory() as s:
        openings = [r for r in s.scalars(select(m.Movement)) if r.type is MovementType.ADJUSTMENT]
    assert len(openings) == 1


# ------------------------------------------------------------------ split proportions (M6)


def test_split_proportions_agree_or_conflict() -> None:
    d1, d2 = date(2024, 1, 1), date(2024, 2, 1)
    got = split_proportions([(d1, 1, 10), (d1, 2, 20), (d2, 1, 10), (d2, 1, 5)])
    assert got == {d1: (1, 10), d2: None}
    assert split_proportions([]) == {}


def _two_account_split(
    factory: sessionmaker[Session], a: tuple[int, int], b: tuple[int, int]
) -> int:
    with factory.begin() as s:
        inst = m.Institution(name="Test Bank")
        s.add(inst)
        s.flush()
        ins = _instrument(s)
        for n, (old, new) in enumerate((a, b)):
            acc = m.Account(
                institution_id=inst.id, name=f"A{n}", type=m.AccountType.FUND_ACCOUNT,
                currency="EUR", cash_tracking=False, counts_as_liquidity=False,
            )  # fmt: skip
            s.add(acc)
            s.flush()
            s.add(
                m.Movement(
                    account_id=acc.id, instrument_id=ins.id, type=MovementType.SPLIT,
                    trade_date=DAY, seq=0, amount=D(0), currency="EUR",
                    origin=m.MovementOrigin.MANUAL, split_from=old, split_to=new,
                )
            )  # fmt: skip
        return ins.id


def test_conflicting_splits_send_the_price_to_review(factory: sessionmaker[Session]) -> None:
    ins_id = _two_account_split(factory, (1, 10), (1, 5))
    with factory() as s:
        events = split_events(s, [ins_id])[ins_id]
        assert events == [(DAY, None)]
        with pytest.raises(SplitConflict):
            adjust_reference(D(100), date(2024, 5, 1), date(2024, 5, 7), events)
    _put(factory, ins_id, None, "100", PK.IMPORT)  # on the split day: reference is before
    with factory.begin() as s:
        ins = s.get(m.Instrument, ins_id)
        assert ins is not None
        write_price(s, ins, date(2024, 5, 3), D("100"), source=PK.IMPORT)
        res = write_price(s, ins, date(2024, 5, 8), D("10.2"), source=PK.IMPORT)
    assert res.needs_review  # even if one of the two ratios would explain the jump


def test_agreeing_splits_of_the_same_proportion_are_one_event(
    factory: sessionmaker[Session],
) -> None:
    ins_id = _two_account_split(factory, (1, 10), (2, 20))
    with factory() as s:
        assert split_events(s, [ins_id])[ins_id] == [(DAY, D("0.1"))]


# ------------------------------------------------------------------ Portfolio Performance


def _pp_doc(prices: tuple[tuple[str, int], ...]) -> Doc:
    doc = Doc()
    sec = doc.security("Fondo QZ Uno", isin="QZ0000000009", ticker="QZONE", prices=prices)
    cash = doc.account("Caja QZ")
    port = doc.portfolio("Cartera QZ", cash)
    doc.cash(cash, "DEPOSIT", "2024-01-01T09:00", 100_000)
    doc.trade(port, cash, sec, "BUY", "2024-01-02T10:30", 10_100, 1_000_000_000)
    return doc


PP_PRICES = (
    ("2024-01-02", 1_000_000_000),
    ("2024-01-03", 1_010_000_000),
    ("2024-01-04", 2_000_000_000),  # +98 %: for review
    ("2999-01-01", 1_000_000_000),  # in the future: not imported
)


def test_pp_prices_follow_the_precedence_and_flag_jumps(pp_env: PpEnv) -> None:
    pv = pp_env.preview(_pp_doc(PP_PRICES).bytes())
    with pp_env.factory.begin() as s:
        ins = _instrument(s)
        ins_id = ins.id
        s.add(m.Price(instrument_id=ins_id, on_date=date(2024, 1, 3), price=D("9"),
                      currency="EUR", source=PK.MANUAL))  # fmt: skip
        s.add(m.Price(instrument_id=ins_id, on_date=date(2024, 1, 2), price=D("9.9"),
                      currency="EUR", source=PK.PROVIDER, provider="ecb"))  # fmt: skip
    mapping = default_mapping(pv)
    mapping = mapping.__class__(
        accounts=mapping.accounts,
        securities={k: ins_id for k in mapping.securities},
        deliveries=mapping.deliveries,
    )
    result = pp_env.importer.commit(pv.batch_id, mapping, ADMIN, expected_sha256=None)
    with pp_env.factory() as s:
        rows = {r.on_date: r for r in s.scalars(select(m.Price))}
    assert result.prices == 2
    assert rows[date(2024, 1, 3)].source is PK.MANUAL and rows[date(2024, 1, 3)].price == D("9")
    assert rows[date(2024, 1, 2)].source is PK.IMPORT  # replaced the provider
    assert rows[date(2024, 1, 4)].needs_review
    assert date(2999, 1, 1) not in rows
    pp_env.importer.rollback(pv.batch_id, ADMIN)
    with pp_env.factory() as s:
        rows = {r.on_date: r for r in s.scalars(select(m.Price))}
    assert set(rows) == {date(2024, 1, 2), date(2024, 1, 3)}
    assert rows[date(2024, 1, 2)].source is PK.PROVIDER and rows[date(2024, 1, 2)].price == D("9.9")


def test_pp_commit_is_bound_to_the_file_hash(pp_env: PpEnv) -> None:
    from app.imports.types import ImportError_

    pv = pp_env.preview(_pp_doc(()).bytes())
    with pytest.raises(ImportError_) as exc:
        pp_env.importer.commit(pv.batch_id, default_mapping(pv), ADMIN, expected_sha256="f" * 64)
    assert exc.value.code == "E_FILE_HASH_MISMATCH"
    with pp_env.factory() as s:
        sha = s.get(m.ImportBatch, pv.batch_id).file_sha256  # type: ignore[union-attr]
    pp_env.importer.commit(pv.batch_id, default_mapping(pv), ADMIN, expected_sha256=sha)


def test_pp_uses_the_installation_today(pp_env: PpEnv) -> None:
    from app.imports.pp.importer import PortfolioPerformanceImporter

    importer = PortfolioPerformanceImporter(
        pp_env.factory, pp_env.tmp, pp_env.importer._sandbox, today=lambda: date(2024, 1, 3)
    )
    pv = importer.preview(pp_env.upload(_pp_doc(PP_PRICES).bytes()), ADMIN)
    result = importer.commit(pv.batch_id, default_mapping(pv), ADMIN)
    assert result.prices == 2  # 01-02 and 01-03 only


def test_pp_rollback_removes_what_it_created_and_the_file_can_be_imported_again(
    pp_env: PpEnv,
) -> None:
    data = _pp_doc(PP_PRICES[:2]).bytes()
    pv = pp_env.preview(data)
    pp_env.importer.commit(pv.batch_id, default_mapping(pv), ADMIN)
    assert count_of(pp_env, m.Account) == 2 and count_of(pp_env, m.Institution) == 1
    pp_env.importer.rollback(pv.batch_id, ADMIN)
    assert count_of(pp_env, m.Account) == 0 and count_of(pp_env, m.Institution) == 0
    assert count_of(pp_env, m.Movement) == 0
    again = pp_env.preview(data)  # instruments stay: the new import associates the existing one
    with pp_env.factory() as s:
        ins_id = s.scalars(select(m.Instrument.id)).one()
    mapping = default_mapping(again)
    mapping = mapping.__class__(
        accounts=mapping.accounts,
        securities=dict.fromkeys(mapping.securities, ins_id),
        deliveries=mapping.deliveries,
    )
    result = pp_env.importer.commit(again.batch_id, mapping, ADMIN)
    assert result.movements == 2


def test_pp_rollback_keeps_accounts_that_are_in_use(pp_env: PpEnv) -> None:
    pv = pp_env.preview(_pp_doc(()).bytes())
    pp_env.importer.commit(pv.batch_id, default_mapping(pv), ADMIN)
    with pp_env.factory.begin() as s:
        acc = s.scalars(select(m.Account).where(m.Account.cash_tracking.is_(True))).one()
        s.add(m.Movement(account_id=acc.id, type=MovementType.CONTRIBUTION,
                         trade_date=date(2024, 3, 1), seq=0, amount=D(5), currency="EUR",
                         origin=m.MovementOrigin.MANUAL))  # fmt: skip
    pp_env.importer.rollback(pv.batch_id, ADMIN)
    assert count_of(pp_env, m.Account) == 1 and count_of(pp_env, m.Institution) == 1


def count_of(env: PpEnv, model: type) -> int:
    from sqlalchemy import func

    with env.factory() as s:
        return int(s.scalar(select(func.count()).select_from(model)) or 0)


_ = (count,)


# ------------------------------------------------------------------ imported profiles (criterion 10)


def _import_yaml(env: Env, text: str = CASH_PROFILE) -> int:
    return import_profile_yaml(env.factory, text, ADMIN)


def test_an_imported_profile_is_unverified_and_unusable(env: Env) -> None:
    from app.imports.types import ImportError_, ProfileError

    pid = _import_yaml(env)
    with env.factory() as s:
        row = s.get(m.ImportProfile, pid)
        assert row is not None
        assert row.origin is m.ProfileOrigin.USER and row.status is m.ProfileStatus.UNVERIFIED
        assert row.verified_at is None and row.verified_by is None
    ids = seed(env)
    assert env.importer.propose_profiles(STATEMENT, ADMIN) == []
    with pytest.raises(ImportError_) as exc:
        env.importer.preview(STATEMENT, pid, ImportTarget(account_id=ids["cash"]), ADMIN)
    assert exc.value.code == "E_PROFILE_UNVERIFIED"
    with pytest.raises(ProfileError):  # strict validation: nothing is stored
        _import_yaml(env, CASH_PROFILE + "status: verified\n")
    with pytest.raises(PermissionError):
        import_profile_yaml(env.factory, CASH_PROFILE, VIEWER)
    assert count(env, m.ImportProfile) == 1
    again = _import_yaml(env)  # the same name: a suffix, still unverified
    assert again != pid


def test_verification_needs_a_clean_trial_preview_of_that_profile(env: Env) -> None:
    from app.imports.types import ImportError_

    pid = _import_yaml(env)
    other = _import_yaml(env, CASH_PROFILE.replace("Invented statement", "Other statement"))
    ids = seed(env)
    target = ImportTarget(account_id=ids["cash"])

    def verify(batch: int, profile: int = pid) -> str:
        with env.factory.begin() as s:
            return verify_profile(s, profile, ADMIN, preview_batch_id=batch)

    with pytest.raises(ImportError_) as exc:  # no preview at all
        verify(999)
    assert exc.value.code == "E_PROFILE_TRIAL_REQUIRED"
    broken = STATEMENT.replace(b"1.300,00", b"1.310,00")
    bad = env.importer.preview(broken, pid, target, ADMIN, trial=True)
    assert not bad.can_commit
    with pytest.raises(ImportError_) as exc:  # a preview with errors
        verify(bad.batch_id)
    assert exc.value.code == "E_PROFILE_TRIAL_REQUIRED"
    elsewhere = env.importer.preview(STATEMENT, other, target, ADMIN, trial=True)
    with pytest.raises(ImportError_) as exc:  # the preview of another profile
        verify(elsewhere.batch_id)
    assert exc.value.code == "E_PROFILE_TRIAL_REQUIRED"
    good = env.importer.preview(STATEMENT, pid, target, ADMIN, trial=True)
    with pytest.raises(ImportError_) as exc:  # the trial cannot be committed while unverified
        env.importer.commit(good.batch_id, ADMIN)
    assert exc.value.code == "E_PROFILE_UNVERIFIED"
    assert verify(good.batch_id) == "verified"
    assert env.importer.commit(good.batch_id, ADMIN).movements == 5
    assert [p.profile_id for p in env.importer.propose_profiles(STATEMENT, ADMIN)] == [pid]


def test_a_trial_is_never_committed_once_its_profile_is_deleted(env: Env) -> None:
    from app.imports.types import ImportError_

    pid = _import_yaml(env)
    ids = seed(env)
    trial = env.importer.preview(
        STATEMENT, pid, ImportTarget(account_id=ids["cash"]), ADMIN, trial=True
    )
    with env.factory.begin() as s:
        row = s.get(m.ImportProfile, pid)
        assert row is not None
        s.delete(row)  # profile_id of the batch becomes NULL (ON DELETE SET NULL)
    with pytest.raises(ImportError_) as exc:
        env.importer.commit(trial.batch_id, ADMIN)
    assert exc.value.code == "E_PROFILE_UNVERIFIED"


def test_a_changed_profile_invalidates_the_trial(env: Env) -> None:
    from app.imports.types import ImportError_

    pid = _import_yaml(env)
    ids = seed(env)
    trial_batch = env.importer.preview(
        STATEMENT, pid, ImportTarget(account_id=ids["cash"]), ADMIN, trial=True
    ).batch_id
    changed = ImportProfile.from_yaml(
        CASH_PROFILE.replace("balance_check: true", "balance_check: false")
    )
    with env.factory.begin() as s:
        row = s.get(m.ImportProfile, pid)
        assert row is not None
        row.yaml, row.sha256 = changed.to_yaml(), changed.sha256()  # edited after the trial
        with pytest.raises(ImportError_) as exc:
            verify_profile(s, pid, ADMIN, preview_batch_id=trial_batch)
        assert exc.value.code == "E_PROFILE_TRIAL_REQUIRED"


def test_the_temporary_file_goes_even_when_the_actor_is_not_an_admin(env: Env) -> None:
    tmp = env.tmp.write([STATEMENT], 1_000_000)
    assert env.leftovers() != []
    with pytest.raises(PermissionError):
        env.importer.propose_profiles(tmp, VIEWER)
    assert env.leftovers() == []
    tmp = env.tmp.write([STATEMENT], 1_000_000)
    with pytest.raises(PermissionError):
        env.importer.preview(tmp, 1, ImportTarget(), VIEWER)
    assert env.leftovers() == []
