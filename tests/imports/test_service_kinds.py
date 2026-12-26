"""Import service by profile kind: cash, positions and prices (criteria 1, 3, 10, 12, 14)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.types import MovementType
from app.db import models as m
from app.imports.types import (
    ImportError_,
    ImportTarget,
    InstrumentKey,
    NewInstrument,
    PreviewDecisions,
)
from tests.imports.service_support import ADMIN, Env, add_profile, count, seed

D = Decimal
MT = MovementType

CASH_PROFILE = """\
schema: 1
name: Invented statement
kind: cash
match: {headers: ["Date", "Concept", "Amount", "Balance"]}
file: {type: csv, delimiter: ";"}
table: {header: {row: 1}, order: descending}
columns: {date: "Date", description: "Concept", amount: "Amount", balance: "Balance"}
formats: {date: ["%d/%m/%Y"], decimal: ",", thousands: "."}
amount: {mode: signed}
types:
  source: description
  rules:
    - {starts_with: "Interest", type: interest}
    - {starts_with: "Transfer to", type: transfer_out}
    - {starts_with: "Transfer from", type: transfer_in}
  otherwise: by_sign
cash: {opening_balance: from_first_row, balance_check: true}
"""

STATEMENT = (
    b"Date;Concept;Amount;Balance\n"
    b"10/03/2024;Interest March;1,50;1.101,50\n"
    b"05/03/2024;Transfer to savings;-200,00;1.100,00\n"
    b"02/03/2024;Salary invented;300,00;1.300,00\n"
    b"01/03/2024;Coffee;-5,00;1.000,00\n"
)


def test_cash_statement_with_opening_balance_and_balance_check(env: Env) -> None:
    ids = seed(env)
    pid = add_profile(env, CASH_PROFILE)
    target = ImportTarget(account_id=ids["cash"])
    pv = env.importer.preview(STATEMENT, pid, target, ADMIN)
    assert pv.counts["ok"] == 5 and pv.counts["error"] == 0 and pv.can_commit
    assert pv.totals["amount:EUR:adjustment"] == D("1005")  # first balance minus first amount
    assert pv.totals["amount:EUR:interest"] == D("1.5")
    kinds = {(text, kind) for text, kind in pv.type_mapping}
    assert ("Interest March", MT.INTEREST) in kinds and ("Coffee", MT.WITHDRAWAL) in kinds
    result = env.importer.commit(pv.batch_id, ADMIN)
    assert result.movements == 5
    with env.factory() as s:
        rows = list(s.scalars(select(m.Movement).order_by(m.Movement.seq)))
    assert [r.trade_date for r in rows] == sorted(r.trade_date for r in rows)  # chronological seq
    assert rows[0].type is MT.ADJUSTMENT and rows[0].description == "saldo inicial"
    assert rows[0].trade_date == date(2024, 2, 29) and rows[0].amount == D("1005")
    assert sum(r.amount for r in rows) == D("1101.50")  # ends at the last balance
    assert result.earliest_date == date(2024, 2, 29) and result.affected_accounts == {ids["cash"]}

    again = env.importer.preview(STATEMENT, pid, target, ADMIN)
    assert again.counts["duplicate"] == 4 and again.counts["ok"] == 0
    assert again.counts["skipped"] == 1  # the opening balance: the account has movements


def test_balance_mismatch_blocks_the_commit(env: Env) -> None:
    ids = seed(env)
    pid = add_profile(env, CASH_PROFILE)
    broken = STATEMENT.replace(b"1.300,00", b"1.310,00")
    pv = env.importer.preview(broken, pid, ImportTarget(account_id=ids["cash"]), ADMIN)
    assert not pv.can_commit and pv.counts["error"] >= 1
    assert any(i.code == "E_BALANCE_MISMATCH" and i.field == "balance" for i in pv.issues)
    with pytest.raises(ImportError_) as exc:
        env.importer.commit(pv.batch_id, ADMIN)
    assert (exc.value.code, exc.value.detail) == ("E_BATCH_NOT_READY", "errors")
    assert count(env, m.Movement) == 0  # all or nothing
    env.importer.discard(pv.batch_id, ADMIN)
    assert count(env, m.ImportRow) == 0


def test_cash_transfer_pairs_with_a_stored_unpaired_leg(env: Env) -> None:
    ids = seed(env)
    with env.factory.begin() as s:
        inst = s.scalars(select(m.Institution)).one()
        savings = m.Account(
            institution_id=inst.id, name="Savings", type=m.AccountType.SAVINGS, currency="EUR",
            cash_tracking=True, counts_as_liquidity=True,
        )  # fmt: skip
        s.add(savings)
        s.flush()
        savings_id = savings.id
    pid = add_profile(env, CASH_PROFILE)
    env.importer.commit(
        env.importer.preview(STATEMENT, pid, ImportTarget(account_id=ids["cash"]), ADMIN).batch_id,
        ADMIN,
    )
    incoming = b"Date;Concept;Amount;Balance\n05/03/2024;Transfer from checking;200,00;200,00\n"
    pv = env.importer.preview(incoming, pid, ImportTarget(account_id=savings_id), ADMIN)
    assert len(pv.transfer_proposals) == 1
    out_side, in_side = pv.transfer_proposals[0]
    assert isinstance(out_side, int) and not isinstance(in_side, int)
    pv = env.importer.resolve(
        pv.batch_id, PreviewDecisions(accepted_transfer_pairs=pv.transfer_proposals), ADMIN
    )
    assert env.importer.commit(pv.batch_id, ADMIN).paired_transfers == 1
    with env.factory() as s:
        out_row = s.get(m.Movement, out_side)
        assert out_row is not None and out_row.transfer_peer_id is not None
        peer = s.get(m.Movement, out_row.transfer_peer_id)
        assert peer is not None and peer.account_id == savings_id and peer.amount == D("200")


def test_contribution_into_an_account_without_cash_is_a_row_error(env: Env) -> None:
    ids = seed(env)
    pid = add_profile(env, CASH_PROFILE)
    pv = env.importer.preview(STATEMENT, pid, ImportTarget(account_id=ids["funds"]), ADMIN)
    assert not pv.can_commit
    assert {i.code for i in pv.issues if i.severity == "error"} == {"E_CASH_EXTERNAL"}


# ------------------------------------------------------------------ positions

POSITIONS_PROFILE = """\
schema: 1
name: Invented holdings
kind: positions
file: {type: csv, delimiter: ";"}
table: {header: {row: 1}}
columns:
  isin: "ISIN"
  name: "Fund"
  units: "Units"
  price: "Price"
  price_date: "Price date"
  value: "Value"
  currency: "Ccy"
formats: {date: ["%Y-%m-%d"]}
positions:
  complete: true
  cash_rows: {field: name, starts_with: "Cash"}
"""

HOLDINGS = (
    b"ISIN;Fund;Units;Price;Price date;Value;Ccy\n"
    b"QZ0000000009;Qz Alpha Fund;10;5.5;2024-03-01;55.00;EUR\n"
    b"QZ0000000017;Qz Beta Fund;4;10;2024-03-01;40.00;EUR\n"
    b";Cash;;;;12.50;EUR\n"
)


def test_positions_snapshot_and_prices(env: Env) -> None:
    ids = seed(env)
    pid = add_profile(env, POSITIONS_PROFILE)
    target = ImportTarget(account_id=ids["funds"], as_of=date(2024, 3, 1))
    pv = env.importer.preview(HOLDINGS, pid, target, ADMIN)
    assert pv.counts["ok"] == 3 and pv.can_commit
    assert pv.price_counts == {"new": 2, "replaced": 0, "kept": 0}
    assert pv.totals["units:QZ0000000009"] == D("10") and pv.totals["value:EUR"] == D("107.50")
    result = env.importer.commit(pv.batch_id, ADMIN)
    assert (result.positions, result.prices) == (3, 2)
    with env.factory() as s:
        snap = s.scalars(select(m.PositionSnapshot)).one()
        assert (
            snap.complete and snap.as_of == date(2024, 3, 1) and snap.import_batch_id == pv.batch_id
        )
        lines = list(s.scalars(select(m.DeclaredPosition).order_by(m.DeclaredPosition.id)))
        assert sum(1 for line in lines if line.instrument_id is None) == 1  # cash line
        prices = list(s.scalars(select(m.Price)))
        assert {p.source for p in prices} == {m.PriceSourceKind.IMPORT}
        assert {p.price for p in prices} == {D("5.5"), D("10")}

    again = env.importer.preview(HOLDINGS, pid, target, ADMIN)
    # Duplicate lines bring no prices: the ones they carried were stored the first time.
    assert again.counts["duplicate"] == 3 and again.price_counts == {
        "new": 0,
        "replaced": 0,
        "kept": 0,
    }
    env.importer.discard(again.batch_id, ADMIN)

    env.importer.rollback(pv.batch_id, ADMIN)
    assert count(env, m.PositionSnapshot) == 0 and count(env, m.DeclaredPosition) == 0
    assert count(env, m.Price) == 0


def test_positions_need_a_date(env: Env) -> None:
    ids = seed(env)
    pid = add_profile(env, POSITIONS_PROFILE)
    with pytest.raises(ImportError_) as exc:
        env.importer.preview(HOLDINGS, pid, ImportTarget(account_id=ids["funds"]), ADMIN)
    assert exc.value.code == "E_AS_OF_REQUIRED" and env.leftovers() == []


def test_positions_duplicate_line_is_an_error(env: Env) -> None:
    ids = seed(env)
    pid = add_profile(env, POSITIONS_PROFILE)
    data = HOLDINGS + b"QZ0000000009;Qz Alpha Fund;1;5.5;2024-03-01;5.50;EUR\n"
    pv = env.importer.preview(
        data, pid, ImportTarget(account_id=ids["funds"], as_of=date(2024, 3, 1)), ADMIN
    )
    assert not pv.can_commit and any(i.code == "E_DUPLICATE_POSITION" for i in pv.issues)


# ------------------------------------------------------------------ prices

PRICES_PROFILE = """\
schema: 1
name: Invented NAV history
kind: prices
file: {type: csv, delimiter: ";"}
table: {header: {row: 1}, order: ascending}
columns: {date: "Date", isin: "ISIN", price: "NAV", currency: "Ccy"}
formats: {date: ["%Y-%m-%d"]}
prices: {on_conflict: replace}
"""

NAV = (
    b"Date;ISIN;NAV;Ccy\n"
    b"2024-01-02;QZ0000000009;5.00;EUR\n"
    b"2024-01-03;QZ0000000009;5.10;EUR\n"
    b"2024-01-04;QZ0000000009;8.00;EUR\n"
    b"2024-01-04;QZ0000000025;3.00;EUR\n"
)


def _prices(env: Env) -> dict[date, m.Price]:
    with env.factory() as s:
        rows = list(s.scalars(select(m.Price)))
        for r in rows:
            s.expunge(r)
        return {r.on_date: r for r in rows if r.instrument_id == 1}


def test_prices_never_create_instruments_keep_manual_and_roll_back(env: Env) -> None:
    ids = seed(env)
    pid = add_profile(env, PRICES_PROFILE)
    with env.factory.begin() as s:
        s.add(m.Price(instrument_id=ids["fa"], on_date=date(2024, 1, 3), price=D("5.2"),
                      currency="EUR", source=m.PriceSourceKind.MANUAL))  # fmt: skip
        s.add(m.Price(instrument_id=ids["fa"], on_date=date(2024, 1, 2), price=D("4.9"),
                      currency="EUR", source=m.PriceSourceKind.PROVIDER, provider="ecb"))  # fmt: skip
    pv = env.importer.preview(NAV, pid, ImportTarget(), ADMIN)
    assert pv.unresolved_instruments == [InstrumentKey(isin="QZ0000000025")]
    assert not pv.can_commit
    assert any(i.code == "E_INSTRUMENT_UNRESOLVED" for i in pv.issues)
    with pytest.raises(ImportError_) as exc:  # prices never create instruments
        env.importer.resolve(
            pv.batch_id,
            PreviewDecisions(
                instrument_aliases={
                    InstrumentKey(isin="QZ0000000025"): NewInstrument(
                        "Qz Gamma", "QZ0000000025", None, None, "EUR"
                    )
                }
            ),
            ADMIN,
        )
    assert exc.value.code == "E_PRICE_NEW_INSTRUMENT"
    pv = env.importer.resolve(
        pv.batch_id, PreviewDecisions(discard_instruments=pv.unresolved_instruments), ADMIN
    )
    assert pv.can_commit and pv.counts["skipped"] == 1
    # 01-02 replaces the provider price, 01-03 keeps the manual one, 01-04 jumps > 25 % from it.
    assert pv.price_counts == {"new": 1, "replaced": 1, "kept": 1}
    assert pv.flagged_prices == 1
    assert {i.code for i in pv.issues} >= {"W_PRICE_KEPT", "W_PRICE_JUMP"}
    result = env.importer.commit(pv.batch_id, ADMIN)
    assert result.prices == 2 and result.created_instruments == 0
    stored = _prices(env)
    assert stored[date(2024, 1, 3)].source is m.PriceSourceKind.MANUAL
    assert stored[date(2024, 1, 3)].price == D("5.2")
    assert stored[date(2024, 1, 2)].source is m.PriceSourceKind.IMPORT
    assert (
        stored[date(2024, 1, 4)].needs_review
        and stored[date(2024, 1, 4)].import_batch_id == pv.batch_id
    )
    assert count(env, m.Instrument) == 2

    env.importer.rollback(pv.batch_id, ADMIN)
    left = _prices(env)
    # The price the batch replaced (provider, 01-02) comes back; the batch's own new one goes.
    assert set(left) == {date(2024, 1, 2), date(2024, 1, 3)}
    assert left[date(2024, 1, 3)].source is m.PriceSourceKind.MANUAL
    back = left[date(2024, 1, 2)]
    assert (back.source, back.provider, back.price) == (
        m.PriceSourceKind.PROVIDER, "ecb", D("4.9")
    )  # fmt: skip
    assert back.import_batch_id is None and not back.needs_review
    with env.factory() as s:
        batch = s.get(m.ImportBatch, pv.batch_id)
        assert batch is not None and batch.status is m.BatchStatus.ROLLED_BACK


def test_prices_currency_must_match_and_conflicts_are_errors(env: Env) -> None:
    seed(env)
    pid = add_profile(env, PRICES_PROFILE)
    data = (
        b"Date;ISIN;NAV;Ccy\n"
        b"2024-01-02;QZ0000000009;5.00;USD\n"
        b"2024-01-03;QZ0000000009;5.00;EUR\n"
        b"2024-01-03;QZ0000000009;5.10;EUR\n"
        b"2024-01-05;QZ0000000009;5.30;EUR\n"
        b"2024-01-05;QZ0000000009;5.30;EUR\n"
    )
    pv = env.importer.preview(data, pid, ImportTarget(), ADMIN)
    codes = {(i.ref.row, i.code) for i in pv.issues if i.severity == "error"}
    assert codes == {(2, "E_CURRENCY"), (3, "E_PRICE_CONFLICT"), (4, "E_PRICE_CONFLICT")}
    assert pv.counts["duplicate"] == 1 and not pv.can_commit


def test_identical_prices_are_kept_so_rolling_back_a_reimport_loses_nothing(env: Env) -> None:
    seed(env)
    pid = add_profile(env, PRICES_PROFILE)
    data = (
        b"Date;ISIN;NAV;Ccy\n2024-01-02;QZ0000000009;5.00;EUR\n2024-01-03;QZ0000000009;5.10;EUR\n"
    )
    first = env.importer.preview(data, pid, ImportTarget(), ADMIN)
    assert first.price_counts == {"new": 2, "replaced": 0, "kept": 0}
    env.importer.commit(first.batch_id, ADMIN)
    second = env.importer.preview(data, pid, ImportTarget(), ADMIN)
    assert second.price_counts == {"new": 0, "replaced": 0, "kept": 2}
    assert env.importer.commit(second.batch_id, ADMIN).prices == 0
    env.importer.rollback(second.batch_id, ADMIN)
    assert count(env, m.Price) == 2  # the first batch's prices are still there
    changed = data.replace(b"5.10", b"5.20")
    third = env.importer.preview(changed, pid, ImportTarget(), ADMIN)
    assert third.price_counts == {"new": 0, "replaced": 1, "kept": 1}
    env.importer.commit(third.batch_id, ADMIN)
    env.importer.rollback(first.batch_id, ADMIN)  # removes what the first batch still owns
    with env.factory() as s:
        left = list(s.scalars(select(m.Price)))
    assert [(p.on_date, p.price, p.import_batch_id) for p in left] == [
        (date(2024, 1, 3), D("5.2"), third.batch_id)
    ]


def test_prices_on_conflict_keep_never_replaces(env: Env) -> None:
    ids = seed(env)
    pid = add_profile(env, PRICES_PROFILE.replace("on_conflict: replace", "on_conflict: keep"))
    with env.factory.begin() as s:
        s.add(
            m.Price(
                instrument_id=ids["fa"],
                on_date=date(2024, 1, 2),
                price=D("4.9"),
                currency="EUR",
                source=m.PriceSourceKind.PROVIDER,
                provider="ecb",
            )
        )
    data = (
        b"Date;ISIN;NAV;Ccy\n2024-01-02;QZ0000000009;5.00;EUR\n2024-01-03;QZ0000000009;5.10;EUR\n"
    )
    pv = env.importer.preview(data, pid, ImportTarget(), ADMIN)
    assert pv.price_counts == {"new": 1, "replaced": 0, "kept": 1}
    env.importer.commit(pv.batch_id, ADMIN)
    assert _prices(env)[date(2024, 1, 2)].price == D("4.9")


def test_ignored_types_are_counted_and_listed_in_the_mapping(env: Env) -> None:
    from tests.imports.test_service import OPS_FILE, OPS_PROFILE

    ids = seed(env)
    profile = OPS_PROFILE.replace(
        '    - {equals: "OUT", type: transfer_out}',
        '    - {equals: "OUT", type: transfer_out}\n    - {equals: "NOTE", type: ignore}',
    )
    pid = add_profile(env, profile)
    data = OPS_FILE + b"2024-03-02;NOTE;QZ0000000009;Qz Alpha Fund;;;\n"
    pv = env.importer.preview(data, pid, ImportTarget(account_id=ids["funds"]), ADMIN)
    assert pv.counts["ignored"] == 1 and pv.counts["ok"] == 5 and pv.can_commit
    assert ("NOTE", "ignore") in pv.type_mapping


def test_price_jump_explained_by_a_registered_split_is_not_flagged(env: Env) -> None:
    """Decision 8: prices are unadjusted, so a split moves the scale of the quotes on its date."""
    ids = seed(env)
    with env.factory.begin() as s:
        s.add(
            m.Movement(
                account_id=ids["funds"], instrument_id=ids["fa"], type=MT.SPLIT,
                trade_date=date(2024, 1, 4), seq=0, amount=D(0), currency="EUR",
                split_from=1, split_to=10, origin=m.MovementOrigin.MANUAL,
            )
        )  # fmt: skip
    pid = add_profile(env, PRICES_PROFILE)
    data = (
        b"Date;ISIN;NAV;Ccy\n"
        b"2024-01-02;QZ0000000009;50.00;EUR\n"
        b"2024-01-03;QZ0000000009;51.00;EUR\n"
        b"2024-01-04;QZ0000000009;5.20;EUR\n"  # 1:10 split: x0.1, explained
        b"2024-01-05;QZ0000000009;2.00;EUR\n"  # a real jump after it: flagged
    )
    pv = env.importer.preview(data, pid, ImportTarget(), ADMIN)
    assert pv.flagged_prices == 1
    assert [i.code for i in pv.issues if i.code == "W_PRICE_JUMP"] == ["W_PRICE_JUMP"]
    env.importer.commit(pv.batch_id, ADMIN)
    got = _prices(env)
    assert [got[date(2024, 1, d)].needs_review for d in (2, 3, 4, 5)] == [False, False, False, True]
