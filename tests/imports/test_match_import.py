"""Internal transfers and charges in the import preview and commit (SPEC 6.6.3, 6.6.5, 6.6.7;
phase 7 criteria 4, 5 and 6), on the invented book of 6.6.7."""

from __future__ import annotations

import logging
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import func, insert, select

from app.core.calc import Calculator
from app.db import models as m
from app.db.repository import SqlLedgerRepository
from app.imports.manual import ManualMovements, MovementError, MovementInput
from app.imports.matches import MatchError, MatchService
from app.imports.matching import MATCH_LOOKUP_MAX, MatchKey, parse_match_key
from app.imports.types import ImportError_, ImportTarget, PreviewDecisions, SourceRef
from tests.imports.match_support import (
    PROFILE_EXPLICIT,
    STATEMENT,
    build_book,
    install_profile,
    match_rows,
    statement_csv,
    stored_rows,
)
from tests.imports.service_support import ADMIN, VIEWER, Env

D = Decimal
REF = {name: SourceRef(1, i + 2, None) for i, (name, _d, _a) in enumerate(STATEMENT)}


def key(text: str) -> MatchKey:
    """``"charge:m8:r7"`` with the names of 6.6.7 (``r<n>`` is the row of the statement)."""
    kind, first, second = text.split(":")

    def side(part: str) -> Any:
        return int(part[1:]) if part[0] == "m" else REF[part]

    return MatchKey(kind, side(first), side(second))  # type: ignore[arg-type]


@pytest.fixture
def world(env: Env) -> dict[str, int]:
    ids = build_book(env)
    ids["profile"] = install_profile(env)
    return ids


def preview(env: Env, world: dict[str, int], data: bytes | None = None, profile: int | None = None):  # type: ignore[no-untyped-def]
    return env.importer.preview(
        statement_csv() if data is None else data,
        world["profile"] if profile is None else profile,
        ImportTarget(account_id=world["C"]),
        ADMIN,
        file_name="statement.csv",
    )


def accept_the_three(env: Env, batch: int) -> Any:
    return env.importer.resolve(
        batch,
        PreviewDecisions(
            accept_matches=[key("transfer:r1:m1"), key("charge:m8:r7"), key("charge:m9:r8")]
        ),
        ADMIN,
    )


def by_ref(env: Env, external_id: str) -> m.Movement:
    with env.factory() as s:
        found = s.scalars(select(m.Movement).where(m.Movement.external_id == external_id)).one()
        s.expunge(found)
        return found


def movement(env: Env, movement_id: int) -> m.Movement:
    with env.factory() as s:
        found = s.get(m.Movement, movement_id)
        assert found is not None
        s.expunge(found)
        return found


# --------------------------------------------------------------------------- the preview


def test_the_preview_shows_three_proposals_and_two_ambiguous_and_changes_nothing(
    env: Env, world: dict[str, int]
) -> None:
    before = stored_rows(env)
    pv = preview(env, world)
    assert {(p.key, p.action) for p in pv.internal_matches} == {
        (key("transfer:r1:m1"), None),
        (key("charge:m8:r7"), "link"),
        (key("charge:m9:r8"), "ignore"),
    }
    assert {a.ref: [c.key for c in a.candidates] for a in pv.ambiguous_matches} == {
        REF["r2"]: [key("transfer:r2:m2"), key("transfer:r2:m3")],
        REF["r9"]: [key("charge:m10:r9"), key("transfer:r9:m12")],
    }
    assert not pv.match_truncated and dict(pv.match_decisions) == {}
    assert stored_rows(env) == before  # a preview writes nothing to the ledger
    result = env.importer.commit(pv.batch_id, ADMIN, expected_sha256=pv.file_sha256)
    assert (result.matches_applied, result.matches_dismissed, result.movements) == (0, 0, 9)
    after = stored_rows(env)
    assert [r for r in after if r["id"] in {1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12}] == before
    assert match_rows(env) == []
    for name, _day, amount in STATEMENT:  # every row, as the profile says
        mv = by_ref(env, name.upper())
        assert mv.type.value == ("contribution" if D(amount) > 0 else "withdrawal")


def test_the_rows_of_the_screen_describe_both_sides(env: Env, world: dict[str, int]) -> None:
    pv = preview(env, world)
    rows = env.importer.match_rows(pv.batch_id, ADMIN)
    assert next(r.key for r in rows.proposals) == key("charge:m9:r8")
    first = next(r for r in rows.proposals if r.key == key("transfer:r1:m1"))
    assert (first.first.ref, first.first.movement_id) == (REF["r1"], None)
    assert (first.second.ref, first.second.movement_id) == (None, 1)
    assert first.first.type.value == "withdrawal" and first.days == 1
    assert [len(g) for g in rows.ambiguous] == [2, 2]
    with pytest.raises(PermissionError):
        env.importer.match_rows(pv.batch_id, VIEWER)


def test_accepting_r1_r7_and_r8_gives_exactly_the_result_of_6_6_7(
    env: Env, world: dict[str, int]
) -> None:
    pv = preview(env, world)
    assert pv.reconciliation is not None and not pv.reconciliation.ok  # m9 is counted twice
    (check,) = pv.reconciliation.balances
    assert check.computed - check.declared == D("-500")
    after = accept_the_three(env, pv.batch_id)
    assert dict(after.match_decisions) == {
        key("transfer:r1:m1"): "accept", key("charge:m8:r7"): "accept",
        key("charge:m9:r8"): "accept",
    }  # fmt: skip
    assert {(d.key, d.action) for d in after.decided_matches} == {
        (key("transfer:r1:m1"), None), (key("charge:m8:r7"), "link"),
        (key("charge:m9:r8"), "ignore"),
    }  # fmt: skip
    assert after.counts["ignored"] == 2 and after.counts["ok"] == 7
    assert after.internal_matches == []  # the accepted elements are no longer proposed
    assert {a.ref for a in after.ambiguous_matches} == {REF["r2"], REF["r9"]}
    assert after.reconciliation is not None and after.reconciliation.ok  # balance_check and 5.7
    assert dict(after.totals)["amount:EUR:transfer_out"] == D("-1000.00")
    assert after.totals.get("amount:EUR:withdrawal") == D("-1589.99")  # r2 r4 r5 r6 r9
    result = env.importer.commit(pv.batch_id, ADMIN, expected_sha256=pv.file_sha256)
    assert (result.matches_applied, result.movements) == (3, 7)

    r1, m1 = by_ref(env, "R1"), movement(env, 1)
    assert r1.type.value == "transfer_out" and r1.amount == D("-1000.00")
    assert r1.transfer_peer_id == 1 and m1.transfer_peer_id == r1.id
    assert m1.type.value == "transfer_in" and m1.category_id is None
    assert r1.category_id is None
    with env.factory() as s:
        assert (
            s.scalars(select(m.Movement).where(m.Movement.external_id.in_(["R7", "R8"]))).all()
            == []
        )  # absorbed lines are not written
    assert movement(env, 8).cash_account_id == world["C"]
    assert movement(env, 9).cash_account_id is None  # ignore changes nothing in the operation
    for name in ("R2", "R3", "R4", "R5", "R6", "R9"):
        assert by_ref(env, name).type.value in ("withdrawal", "contribution")
    applied = [r for r in match_rows(env) if r.status is m.MatchStatus.APPLIED]
    assert sorted((r.kind.value, r.action.value if r.action else None) for r in applied) == [
        ("charge", "ignore"), ("charge", "link"), ("transfer", None),
    ]  # fmt: skip
    assert all(r.import_batch_id == pv.batch_id for r in applied)
    charge = next(r for r in applied if r.action is m.MatchAction.LINK)
    assert (charge.first_id, charge.second_id, charge.absorbed_account_id) == (8, None, world["C"])
    assert charge.absorbed_dedupe_key is not None and charge.absorbed_batch_id == pv.batch_id
    ledger = SqlLedgerRepository(env.factory).load(date(2025, 3, 31))
    cash = Calculator(ledger).cash_balance(world["C"], "EUR", date(2025, 3, 29))
    assert cash == D("-3309.99")  # the balance of the statement: -300 (m8) and -500 (m9) in place


def test_reimporting_marks_everything_duplicate_r7_and_r8_by_tombstone(
    env: Env, world: dict[str, int]
) -> None:
    pv = preview(env, world)
    accept_the_three(env, pv.batch_id)
    env.importer.commit(pv.batch_id, ADMIN, expected_sha256=pv.file_sha256)
    again = preview(env, world)
    assert again.counts["duplicate"] == 9 and again.counts["ok"] == 0
    assert again.internal_matches == [] and again.ambiguous_matches == []
    env.importer.resolve(again.batch_id, PreviewDecisions(acknowledge_dedupe=True), ADMIN)
    result = env.importer.commit(again.batch_id, ADMIN)
    assert result.movements == 0
    with env.factory() as s:
        assert s.scalar(select(func.count()).select_from(m.Movement)) == 11 + 7  # 11 stored + 7


def test_a_row_classified_by_an_explicit_rule_never_gets_a_proposal(
    env: Env, world: dict[str, int]
) -> None:
    explicit = install_profile(env, PROFILE_EXPLICIT)
    pv = preview(env, world, statement_csv(memo={"r1": "SEPA out"}), explicit)
    keys = {p.key for p in pv.internal_matches} | {
        c.key for a in pv.ambiguous_matches for c in a.candidates
    }
    assert key("transfer:r1:m1") not in keys and key("charge:m8:r7") in keys
    with pytest.raises(MatchError) as err:
        env.importer.resolve(
            pv.batch_id, PreviewDecisions(accept_matches=[key("transfer:r1:m1")]), ADMIN
        )
    assert err.value.code == "E_MATCH_NOT_ELIGIBLE"


def test_a_manual_income_category_set_in_the_preview_removes_the_row_from_the_proposals(
    env: Env, world: dict[str, int]
) -> None:
    from tests.imports.cashflow_support import category_ids

    cats = category_ids(env.factory)
    with env.factory.begin() as s:
        s.get(m.Account, world["C"]).track_cashflow = True  # type: ignore[union-attr]
    pv = preview(env, world)
    assert key("transfer:r1:m1") in {p.key for p in pv.internal_matches}
    after = env.importer.resolve(
        pv.batch_id,
        PreviewDecisions(category_overrides={REF["r1"]: cats["expense.food.groceries"]}),
        ADMIN,
    )
    assert key("transfer:r1:m1") not in {p.key for p in after.internal_matches}  # a manual expense
    internal = env.importer.resolve(
        pv.batch_id,
        PreviewDecisions(category_overrides={REF["r1"]: cats["internal.own_assets"]}),
        ADMIN,
    )
    assert key("transfer:r1:m1") in {p.key for p in internal.internal_matches}  # internal: fine


def test_dismissing_a_proposal_is_remembered_and_revoking_brings_it_back(
    env: Env, world: dict[str, int]
) -> None:
    pv = preview(env, world)
    after = env.importer.resolve(
        pv.batch_id, PreviewDecisions(dismiss_matches=[key("transfer:r2:m3")]), ADMIN
    )
    assert key("transfer:r2:m2") in {p.key for p in after.internal_matches}  # no longer ambiguous
    assert after.match_decisions[key("transfer:r2:m3")] == "dismiss"
    back = env.importer.resolve(
        pv.batch_id, PreviewDecisions(revoke_matches=[key("transfer:r2:m3")]), ADMIN
    )
    assert REF["r2"] in {a.ref for a in back.ambiguous_matches}
    again = env.importer.resolve(
        pv.batch_id, PreviewDecisions(dismiss_matches=[key("transfer:r2:m3")]), ADMIN
    )
    result = env.importer.commit(again.batch_id, ADMIN, expected_sha256=pv.file_sha256)
    assert result.matches_dismissed == 1  # both sides exist after the commit
    stored = [r for r in match_rows(env) if r.status is m.MatchStatus.DISMISSED]
    assert [(r.kind.value, r.second_id) for r in stored] == [("transfer", 3)]
    assert stored[0].first_id == by_ref(env, "R2").id


def test_the_user_can_pick_one_candidate_of_an_ambiguous_leg(
    env: Env, world: dict[str, int]
) -> None:
    pv = preview(env, world)
    chosen = env.importer.resolve(
        pv.batch_id, PreviewDecisions(accept_matches=[key("transfer:r2:m3")]), ADMIN
    )
    assert chosen.match_decisions[key("transfer:r2:m3")] == "accept"
    env.importer.commit(pv.batch_id, ADMIN, expected_sha256=pv.file_sha256)
    assert movement(env, 3).transfer_peer_id == by_ref(env, "R2").id
    assert movement(env, 2).type.value == "contribution"  # the other candidate is untouched


def test_accept_all_takes_every_unambiguous_proposal(env: Env, world: dict[str, int]) -> None:
    pv = preview(env, world)
    after = env.importer.resolve(pv.batch_id, PreviewDecisions(accept_all_matches=True), ADMIN)
    assert len(after.match_decisions) == 3 and after.internal_matches == []
    assert env.importer.commit(pv.batch_id, ADMIN).matches_applied == 3


def test_invalid_decisions_are_refused(env: Env, world: dict[str, int]) -> None:
    pv = preview(env, world)
    for bad in (
        key("transfer:r3:m4"),  # entry before the exit
        key("transfer:r4:m5"),  # amounts differ
        key("charge:m9:r5"),  # sixteen days
    ):
        with pytest.raises(MatchError) as err:
            env.importer.resolve(pv.batch_id, PreviewDecisions(accept_matches=[bad]), ADMIN)
        assert err.value.code == "E_MATCH_NOT_ELIGIBLE"
    with pytest.raises(MatchError):  # a pair of two stored movements belongs to the screen
        env.importer.resolve(
            pv.batch_id, PreviewDecisions(accept_matches=[MatchKey("transfer", 6, 5)]), ADMIN
        )
    with pytest.raises(ImportError_) as many:
        env.importer.resolve(
            pv.batch_id,
            PreviewDecisions(accept_matches=[key("transfer:r1:m1")] * 501),
            ADMIN,
        )
    assert many.value.code == "E_RANGE"
    first = PreviewDecisions(accept_matches=[key("transfer:r1:m1")])
    env.importer.resolve(pv.batch_id, first, ADMIN)
    with pytest.raises(MatchError):  # m1 is already used by the first acceptance
        env.importer.resolve(
            pv.batch_id, PreviewDecisions(accept_matches=[key("transfer:r9:m1")]), ADMIN
        )


# --------------------------------------------------------------------------- stale and limits


def test_a_stored_leg_changed_after_the_preview_makes_the_commit_stale(
    env: Env, world: dict[str, int]
) -> None:
    pv = preview(env, world)
    accept_the_three(env, pv.batch_id)
    before = stored_rows(env)
    ManualMovements(env.factory, today=lambda: date(2026, 12, 20)).update(
        1,
        MovementInput(world["A"], movement(env, 1).type, date(2025, 3, 5), D("1000.00"),
                      description="Stored memo m1"),
        ADMIN,
    )  # fmt: skip
    changed = stored_rows(env)
    with pytest.raises(MatchError) as err:
        env.importer.commit(pv.batch_id, ADMIN, expected_sha256=pv.file_sha256)
    assert err.value.code == "E_MATCH_STALE"
    assert stored_rows(env) == changed != before  # nothing written
    with env.factory() as s:
        assert s.get(m.ImportBatch, pv.batch_id).status is m.BatchStatus.PREVIEW  # type: ignore[union-attr]
    again = env.importer.get_preview(pv.batch_id, ADMIN)  # the preview is recomputed
    assert key("transfer:r1:m1") not in again.match_decisions
    assert key("transfer:r1:m1") in {p.key for p in again.internal_matches}


def test_changing_only_the_description_of_a_stored_leg_does_not_make_it_stale(
    env: Env, world: dict[str, int]
) -> None:
    pv = preview(env, world)
    accept_the_three(env, pv.batch_id)
    mv = movement(env, 1)
    ManualMovements(env.factory, today=lambda: date(2026, 12, 20)).update(
        1,
        MovementInput(world["A"], mv.type, mv.trade_date, mv.amount, description="Changed"),
        ADMIN,
    )
    assert env.importer.commit(pv.batch_id, ADMIN).matches_applied == 3


def test_more_than_the_lookup_limit_of_candidates_means_no_proposal_at_all(
    env: Env, world: dict[str, int]
) -> None:
    rows = [
        {
            "account_id": world["A"], "type": m.MovementType.CONTRIBUTION,
            "trade_date": date(2025, 3, 12), "seq": 0, "amount": D("250.00"), "currency": "EUR",
            "origin": m.MovementOrigin.MANUAL,
        }
        for _ in range(MATCH_LOOKUP_MAX)
    ]  # fmt: skip
    with env.factory.begin() as s:
        s.execute(insert(m.Movement), rows)
    pv = preview(env, world)
    assert pv.match_truncated
    assert pv.internal_matches == [] and pv.ambiguous_matches == []
    assert "W_MATCH_TRUNCATED" in {i.code for i in pv.issues}
    assert pv.can_commit  # a warning, not an error
    assert env.importer.commit(pv.batch_id, ADMIN).matches_applied == 0


# --------------------------------------------------------------------------- rollback


def test_reverting_the_batch_restores_the_book_exactly(env: Env, world: dict[str, int]) -> None:
    with env.factory.begin() as s:
        mv = s.get(m.Movement, 1)
        assert mv is not None
        cat = s.scalars(select(m.Category).where(m.Category.system_key == "income.interest")).one()
        mv.category_id, mv.category_source = cat.id, m.CategorySource.RULE
    before = stored_rows(env)
    pv = preview(env, world)
    accept_the_three(env, pv.batch_id)
    env.importer.commit(pv.batch_id, ADMIN)
    assert movement(env, 1).category_id is None and movement(env, 8).cash_account_id == world["C"]
    env.importer.rollback(pv.batch_id, ADMIN)
    assert stored_rows(env) == before
    assert match_rows(env) == []
    assert "matches_undone" in _audit_detail(env, "import.rollback") and '"matches_undone":3' in (
        _audit_detail(env, "import.rollback")
    )


def _audit_detail(env: Env, action: str) -> str:
    with env.factory() as s:
        return "\n".join(
            str(d) for d in s.scalars(select(m.AuditLog.detail).where(m.AuditLog.action == action))
        )


def test_a_batch_with_a_dependent_match_cannot_be_reverted_until_it_is_undone(
    env: Env, world: dict[str, int]
) -> None:
    # batch A writes the stored leg (an entry on savings); batch C's statement pairs with it
    savings = """\
schema: 1
name: Invented Bank M - savings
kind: cash
file: {type: csv, delimiter: ";"}
table: {header: {row: 1}, order: ascending}
columns: {date: "Date", external_id: "Ref", description: "Memo", amount: "Amount", currency: {const: "EUR"}}
formats: {date: ["%Y-%m-%d"], decimal: "."}
amount: {mode: signed}
types: {otherwise: by_sign}
dedupe: [external_id]
"""
    sav = install_profile(env, savings)
    sheet = b"Date;Ref;Memo;Amount\n2025-03-04;S1;Invented entry;1000.00\n"
    a = env.importer.preview(sheet, sav, ImportTarget(account_id=world["A"]), ADMIN)
    env.importer.commit(a.batch_id, ADMIN)
    with env.factory() as s:
        leg = s.scalars(select(m.Movement).where(m.Movement.external_id == "S1")).one().id
    # the book's own m1 is also eligible: dismiss it so that the pair is with the batch A leg
    with env.factory.begin() as s:
        s.delete(s.get(m.Movement, 1))
    c = preview(env, world)
    env.importer.resolve(
        c.batch_id,
        PreviewDecisions(accept_matches=[MatchKey("transfer", REF["r1"], leg)]),
        ADMIN,
    )
    env.importer.commit(c.batch_id, ADMIN)
    with pytest.raises(MatchError) as err:
        env.importer.rollback(a.batch_id, ADMIN)
    assert err.value.code == "E_BATCH_HAS_MATCHES"
    (applied,) = [r for r in match_rows(env) if r.status is m.MatchStatus.APPLIED]
    MatchService(env.factory).undo(applied.id, ADMIN)  # from the screen
    env.importer.rollback(a.batch_id, ADMIN)
    with env.factory() as s:
        assert s.get(m.ImportBatch, a.batch_id).status is m.BatchStatus.ROLLED_BACK  # type: ignore[union-attr]
        assert s.scalar(select(func.count()).select_from(m.MovementMatch)) == 0  # cascaded


def test_reverting_cleans_the_dismissals_of_the_batch(env: Env, world: dict[str, int]) -> None:
    pv = preview(env, world)
    env.importer.resolve(
        pv.batch_id, PreviewDecisions(dismiss_matches=[key("transfer:r2:m3")]), ADMIN
    )
    env.importer.commit(pv.batch_id, ADMIN)
    assert len(match_rows(env)) == 1
    env.importer.rollback(pv.batch_id, ADMIN)
    assert match_rows(env) == []


# --------------------------------------------------------------------------- protection


def test_manual_edits_of_a_linked_movement_are_refused(env: Env, world: dict[str, int]) -> None:
    pv = preview(env, world)
    accept_the_three(env, pv.batch_id)
    env.importer.commit(pv.batch_id, ADMIN)
    manual = ManualMovements(env.factory, today=lambda: date(2026, 12, 20))
    for call in (
        lambda: manual.delete(1, ADMIN),
        lambda: manual.unpair(1, ADMIN),
        lambda: manual.delete(8, ADMIN),
    ):
        with pytest.raises(MatchError) as err:
            call()
        assert err.value.code == "E_MOVEMENT_HAS_MATCH"
    leg = movement(env, 1)
    base = {"account_id": leg.account_id, "type": leg.type, "trade_date": leg.trade_date,
            "amount": leg.amount}  # fmt: skip
    for change in ({"trade_date": date(2025, 3, 6)}, {"amount": D("999")}, {"currency": "USD"}):
        with pytest.raises(MatchError) as err:
            manual.update(1, MovementInput(**{**base, **change}), ADMIN)
        assert err.value.code == "E_MOVEMENT_HAS_MATCH"
    op = movement(env, 8)
    with pytest.raises(MatchError):  # the cash account of a linked operation
        manual.update(
            8,
            MovementInput(op.account_id, op.type, op.trade_date, op.amount,
                          instrument_id=op.instrument_id, units=op.units, price=op.price,
                          cash_account_id=None),
            ADMIN,
        )  # fmt: skip
    manual.update(1, MovementInput(**base, description="A new description"), ADMIN)
    assert movement(env, 1).description == "A new description"


def test_a_missing_movement_still_reports_not_found(env: Env, world: dict[str, int]) -> None:
    del world
    with pytest.raises(MovementError) as err:
        ManualMovements(env.factory).delete(9999, ADMIN)
    assert err.value.code == "E_NOT_FOUND"


# --------------------------------------------------------------------------- privacy


def test_no_amount_or_text_reaches_the_audit_or_the_logs(
    env: Env, world: dict[str, int], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    data = statement_csv(memo={"r1": "SENTINEL-MEMO-XYZ", "r7": "SENTINEL-MEMO-ABC"})
    pv = preview(env, world, data)
    accept_the_three(env, pv.batch_id)
    env.importer.commit(pv.batch_id, ADMIN)
    (match,) = [r for r in match_rows(env) if r.kind is m.MatchKind.TRANSFER]
    MatchService(env.factory).undo(match.id, ADMIN)
    with env.factory() as s:
        audit = "\n".join(
            f"{r.action}|{r.object_type}|{r.detail}" for r in s.scalars(select(m.AuditLog))
        )
    assert "match.apply" in audit and "match.undo" in audit
    for needle in ("SENTINEL", "Invented payee", "1000", "99.99", "Invented memo"):
        assert needle not in audit
        assert needle not in caplog.text


def test_parse_key_helper_matches_the_screen_form() -> None:
    assert parse_match_key("charge:m8:r1.3") == MatchKey("charge", 8, SourceRef(1, 3, None))
