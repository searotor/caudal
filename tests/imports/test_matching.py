"""``find_matches`` (pure) against the hand-made book of SPEC 6.6.7, each condition of 6.6.1 on
its own, and the properties of acceptance criterion 3 (a, b)."""

from __future__ import annotations

import os
import random
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.imports.matching import (
    AMBIGUOUS_SHOWN,
    MATCH_MAX_DAYS,
    CashLeg,
    InvestmentOp,
    MatchKey,
    find_matches,
    format_side,
    parse_match_key,
    relation,
)
from app.imports.types import ImportError_, SourceRef
from tests.imports.matching_support import (
    FILE_LEGS,
    STORED_LEGS,
    STORED_OPS,
    C,
    F,
    R,
    d,
)

SIX = settings(max_examples=1000, deadline=None, suppress_health_check=[HealthCheck.too_slow])


def keys(result: object) -> set[str]:
    return {p.key.format() for p in result.proposals}  # type: ignore[attr-defined]


# --------------------------------------------------------------------------- the book of 6.6.7


def test_the_book_of_6_6_7_in_an_import_preview() -> None:
    res = find_matches(FILE_LEGS + STORED_LEGS, STORED_OPS, require_file_side=True)
    assert [(p.key.format(), p.action, p.days) for p in res.proposals] == [
        ("charge:m9:r1.8", "ignore", 0),
        ("charge:m8:r1.7", "link", 2),
        ("transfer:r1.1:m1", None, 1),
    ]
    assert {
        a.ref: [(c.key.format(), c.action, c.days) for c in a.candidates] for a in res.ambiguous
    } == {
        R[2].ref: [("transfer:r1.2:m2", None, 2), ("transfer:r1.2:m3", None, 4)],
        R[9].ref: [("charge:m10:r1.9", "link", 1), ("transfer:r1.9:m12", None, 2)],
    }
    refs = {x for p in res.proposals for x in (p.key.first, p.key.second)}
    for nothing in (3, 4, 5, 6):  # r3, r4, r5 and r6: no proposal and not ambiguous
        assert R[nothing].ref not in refs
        assert R[nothing].ref not in {a.ref for a in res.ambiguous}


def test_dismissing_r2_m3_makes_r2_m2_a_proposal() -> None:
    dismissed = {MatchKey("transfer", R[2].ref, 3)}
    res = find_matches(
        FILE_LEGS + STORED_LEGS, STORED_OPS, dismissed=dismissed, require_file_side=True
    )
    assert "transfer:r1.2:m2" in keys(res)
    assert R[2].ref not in {a.ref for a in res.ambiguous}


def test_the_screen_variant_gives_the_same_three_proposals_and_two_ambiguous() -> None:
    stored = [replace(x, ref=100 + n) for n, x in R.items()]
    res = find_matches(stored + STORED_LEGS, STORED_OPS)
    assert keys(res) == {"transfer:m101:m1", "charge:m8:m107", "charge:m9:m108"}
    assert {a.ref for a in res.ambiguous} == {102, 109}


def test_the_file_side_rule_only_removes_pairs_between_two_stored_movements() -> None:
    stored = [replace(x, ref=100 + n) for n, x in R.items()]
    assert find_matches(stored + STORED_LEGS, STORED_OPS, require_file_side=True).proposals == []


def test_taken_elements_leave_the_universe_and_free_the_other_side() -> None:
    # r2 was ambiguous between m2 and m3; once m3 is used elsewhere r2 and m2 are a proposal
    res = find_matches(FILE_LEGS + STORED_LEGS, STORED_OPS, taken={3}, require_file_side=True)
    assert "transfer:r1.2:m2" in keys(res)


# --------------------------------------------------------------------------- 6.6.1 one by one


def leg(ref: int, account: int, day: str, amount: str, ccy: str = "EUR") -> CashLeg:
    return CashLeg(ref, account, d(day), Decimal(amount), ccy)


def test_transfer_needs_the_exact_amount() -> None:
    out = leg(1, 1, "03-01", "-100.0000")
    assert relation(out, leg(2, 2, "03-02", "100.0000")) is not None
    assert relation(out, leg(2, 2, "03-02", "100.0001")) is None
    assert relation(out, leg(2, 2, "03-02", "99.9999")) is None
    assert relation(out, leg(2, 2, "03-02", "100")) is not None  # scale does not matter


@pytest.mark.parametrize(("gap", "ok"), [(0, True), (5, True), (6, False), (-1, False)])
def test_transfer_window_and_direction(gap: int, ok: bool) -> None:
    out = leg(1, 1, "03-10", "-50")
    inn = CashLeg(2, 2, d("03-10") + timedelta(days=gap), Decimal(50), "EUR")
    assert (relation(out, inn) is not None) is ok
    assert (relation(inn, out) is not None) is ok  # symmetric


def test_transfer_needs_two_accounts_and_one_currency() -> None:
    out = leg(1, 1, "03-10", "-50")
    assert relation(out, leg(2, 1, "03-11", "50")) is None
    assert relation(out, leg(2, 2, "03-11", "50", "USD")) is None
    assert relation(out, leg(2, 2, "03-11", "50")).days == 1  # type: ignore[union-attr]


def op(movement_id: int = 9, *, amount: str = "-100", pocket: int | None = None,
       linkable: bool = True, day: str = "03-10", ccy: str = "EUR") -> InvestmentOp:  # fmt: skip
    return InvestmentOp(movement_id, F, d(day), Decimal(amount), ccy, pocket, linkable)


@pytest.mark.parametrize(("gap", "ok"), [(-5, True), (5, True), (-6, False), (6, False)])
def test_charge_window_goes_both_ways(gap: int, ok: bool) -> None:
    line = CashLeg(2, C, d("03-10") + timedelta(days=gap), Decimal(-100), "EUR")
    assert (relation(op(), line) is not None) is ok


def test_charge_needs_the_exact_amount_and_the_currency_and_the_sign() -> None:
    assert relation(op(), leg(2, C, "03-10", "-100.0001")) is None
    assert relation(op(), leg(2, C, "03-10", "-100", "USD")) is None
    assert relation(op(), leg(2, C, "03-10", "100")) is None  # a purchase and a deposit
    sell = op(amount="100")
    assert relation(sell, leg(2, C, "03-10", "100")) is not None  # a sale and a credit


def test_charge_action_depends_on_where_the_money_of_the_operation_is() -> None:
    line = leg(2, C, "03-10", "-100")
    ignore = relation(op(pocket=C, linkable=False), line)
    assert ignore is not None and ignore.action == "ignore"
    link = relation(op(pocket=None, linkable=True), line)
    assert link is not None and link.action == "link"
    assert relation(op(pocket=77, linkable=False), line) is None  # the cash of another account
    assert relation(op(pocket=None, linkable=False), line) is None  # not linkable (a set cash)


def test_a_zero_amount_never_relates() -> None:
    assert find_matches([leg(1, 1, "03-01", "0"), leg(2, 2, "03-01", "0")], []).proposals == []


def test_an_ambiguous_leg_shows_at_most_five_candidates_closest_first() -> None:
    out = leg(1, 1, "03-10", "-10")
    ins = [leg(10 + n, 2, f"03-{10 + n:02d}", "10") for n in range(6)]  # 0..5 days later
    res = find_matches([out, *ins], [])
    assert len(res.proposals) == 0
    (a,) = (x for x in res.ambiguous if x.ref == 1)
    assert [c.days for c in a.candidates] == [0, 1, 2, 3, 4]
    assert len(a.candidates) == AMBIGUOUS_SHOWN


# --------------------------------------------------------------------------- MatchKey text


def test_match_key_round_trips_and_rejects_everything_else() -> None:
    for key in (
        MatchKey("transfer", 5, 6),
        MatchKey("charge", 9, SourceRef(1, 22, None)),
        MatchKey("transfer", SourceRef(0, 3, None), 4),
    ):
        assert parse_match_key(key.format()) == key
    for bad in ("", "transfer:m1", "x:m1:m2", "transfer:m1:m1", "charge:r1.2:r1.3", "transfer:m1:m2 ",
                "transfer:m1:m2:m3", "transfer:M1:m2", "transfer:m-1:m2", "transfer:r1:m2",
                "transfer:m" + "9" * 40 + ":m2", "charge:m1:r1.2\\n"):  # fmt: skip
        with pytest.raises(ImportError_) as err:
            parse_match_key(bad)
        assert err.value.code == "E_RANGE"
    assert format_side(7) == "m7" and format_side(SourceRef(2, 9, None)) == "r2.9"


@given(st.text(max_size=60))
@settings(max_examples=2000, deadline=None)
def test_parse_match_key_never_fails_badly(text: str) -> None:
    outcome: MatchKey | str
    try:
        outcome = parse_match_key(text)
    except ImportError_ as exc:
        outcome = exc.code
    if isinstance(outcome, str):
        assert outcome == "E_RANGE"
    else:
        assert parse_match_key(outcome.format()) == outcome


# --------------------------------------------------------------------------- properties (a), (b)


@st.composite
def books(draw: st.DrawFn) -> tuple[list[CashLeg], list[InvestmentOp]]:
    """Invented books: few amounts and days so that collisions and ambiguity are common."""
    amounts = [
        Decimal(x)
        for x in draw(st.lists(st.sampled_from(["10", "20.50", "300"]), min_size=1, max_size=3))
    ]
    start = date(2025, 3, 1)
    legs: list[CashLeg] = []
    ops: list[InvestmentOp] = []
    for n in range(draw(st.integers(0, 14))):
        amount = draw(st.sampled_from(amounts)) * draw(st.sampled_from([1, -1]))
        day = start + timedelta(days=draw(st.integers(0, 14)))
        ccy = draw(st.sampled_from(["EUR", "EUR", "USD"]))
        account = draw(st.integers(1, 3))
        ref: int | SourceRef = draw(st.sampled_from(["file", "stored"]))  # type: ignore[assignment]
        ref = SourceRef(1, n, None) if ref == "file" else 1000 + n
        legs.append(CashLeg(ref, account, day, amount, ccy))
    for n in range(draw(st.integers(0, 5))):
        amount = draw(st.sampled_from(amounts)) * draw(st.sampled_from([1, -1]))
        day = start + timedelta(days=draw(st.integers(0, 14)))
        kind = draw(st.sampled_from(["own", "exterior", "other"]))
        pocket = {"own": draw(st.integers(1, 3)), "exterior": None, "other": 99}[kind]
        ops.append(InvestmentOp(2000 + n, 7, day, amount, "EUR", pocket, kind == "exterior"))
    return legs, ops


@given(books(), st.booleans())
@SIX
def test_every_proposal_meets_its_relation_and_each_element_is_in_at_most_one(
    book: tuple[list[CashLeg], list[InvestmentOp]], file_side: bool
) -> None:
    legs, ops = book
    res = find_matches(legs, ops, require_file_side=file_side)
    by_ref: dict[object, CashLeg | InvestmentOp] = {x.ref: x for x in legs}
    by_ref.update({x.movement_id: x for x in ops})
    seen: set[object] = set()
    for p in res.proposals:
        first, second = by_ref[p.key.first], by_ref[p.key.second]
        found = relation(first, second)
        assert found is not None and found.key == p.key and found.action == p.action
        assert p.days == found.days <= MATCH_MAX_DAYS
        assert p.key.first not in seen and p.key.second not in seen
        seen.update((p.key.first, p.key.second))
        if file_side:
            assert isinstance(p.key.first, SourceRef) or isinstance(p.key.second, SourceRef)
    for leg_ in res.ambiguous:
        assert leg_.ref not in seen  # an ambiguous element has no proposal
        assert 1 <= len(leg_.candidates) <= AMBIGUOUS_SHOWN


@given(books(), st.integers(0, 10_000))
@SIX
def test_the_result_does_not_depend_on_the_order_of_the_input(
    book: tuple[list[CashLeg], list[InvestmentOp]], seed: int
) -> None:
    legs, ops = book
    rng = random.Random(seed)
    shuffled_legs, shuffled_ops = legs[:], ops[:]
    rng.shuffle(shuffled_legs)
    rng.shuffle(shuffled_ops)
    assert find_matches(legs, ops) == find_matches(shuffled_legs, shuffled_ops)
    assert find_matches(legs, ops, require_file_side=True) == find_matches(
        shuffled_legs, shuffled_ops, require_file_side=True
    )


# --------------------------------------------------------------------------- bounded work (F8-A1)


def test_a_hundred_thousand_identical_rows_are_bounded_in_time_and_memory() -> None:
    import time
    import tracemalloc

    day = d("03-03")
    same = [CashLeg(SourceRef(0, i, None), 1, day, Decimal("-1"), "EUR") for i in range(50_000)]
    same += [CashLeg(SourceRef(1, i, None), 1, day, Decimal("1"), "EUR") for i in range(50_000)]
    started = time.perf_counter()
    res = find_matches(same, [], require_file_side=True)  # same account: no pair is valid
    elapsed = time.perf_counter() - started
    assert res.truncated and res.proposals == [] and res.ambiguous == []
    # shared CI runners are slower and noisy: CAUDAL_PERF_SLACK widens the limit there
    assert elapsed < 1.0 * float(os.environ.get("CAUDAL_PERF_SLACK", "1"))
    tracemalloc.start()  # tracing slows everything down: memory is measured in a second run
    tracemalloc.reset_peak()
    find_matches(same, [], require_file_side=True)
    _now, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert peak < 200 * 2**20


def test_degenerate_valid_pairs_keep_at_most_a_few_candidates_each() -> None:
    day = d("03-03")
    legs = [CashLeg(i, 1 + i % 2, day, Decimal(1 - 2 * (i % 2)), "EUR") for i in range(20_000)]
    res = find_matches(legs, [])
    assert not res.truncated and res.proposals == []
    assert all(len(a.candidates) <= AMBIGUOUS_SHOWN for a in res.ambiguous)
    assert len(res.ambiguous) == 20_000


def test_the_screen_scan_gives_up_on_a_degenerate_book() -> None:
    from app.imports import matches

    legs = [CashLeg(i, 1, d("03-03"), Decimal(-1 + 2 * (i % 2)), "EUR") for i in range(20_000)]
    assert find_matches(legs, []).truncated
    assert matches.SCAN_MAX == 20_000


# ------------------------------------------------------------------ same-day pairs (6.6.2)


def test_two_equal_buys_with_their_charges_on_the_same_day_are_proposed() -> None:
    """Two equal buys on consecutive days, each with its charge that day: one assignment at 0
    days for everybody, so both pairs are proposed instead of two ambiguous legs."""
    a = leg(1, C, "02-10", "-25")
    b = leg(2, C, "02-11", "-25")
    buys = [
        op(20, amount="-25", pocket=C, linkable=False, day="02-10"),
        op(21, amount="-25", pocket=C, linkable=False, day="02-11"),
    ]
    res = find_matches([a, b], buys)
    assert sorted((p.key.first, p.key.second, p.days, p.action) for p in res.proposals) == [
        (20, 1, 0, "ignore"),
        (21, 2, 0, "ignore"),
    ]
    assert res.ambiguous == []
    # A third equal charge two days later leaves a member without its same-day pair: ambiguous.
    c = leg(3, C, "02-12", "-25")
    res = find_matches([a, b, c], buys)
    assert res.proposals == []
    assert res.ambiguous
