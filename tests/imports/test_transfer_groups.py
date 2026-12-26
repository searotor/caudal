"""The pure detector of 1-to-N and N-to-1 securities transfers (SPEC 6.8, criteria T5 and T6).

Every number here is invented.
"""

from __future__ import annotations

import random
import time
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.imports import transfer_groups as tg
from app.imports.transfer_groups import (
    GroupKey,
    GroupProposal,
    SecurityLeg,
    candidates_for,
    find_transfer_groups,
    group_relation,
    legs_key,
    parse_group_key,
)
from app.imports.types import ImportError_, SourceRef

D = Decimal
EXIT = date(2025, 6, 9)
ENTRY = date(2025, 6, 11)


def row(number: int) -> SourceRef:
    return SourceRef(1, number, None)


def leg(
    number: int,
    out: bool,
    value: str,
    day: date = ENTRY,
    *,
    ordered: bool = True,
    source: str = "declared",
    entity: int = 1,
    currency: str = "EUR",
    base: str | None = None,
    days: int = 10,
    tolerance: str = "0.5",
) -> SecurityLeg:
    return SecurityLeg(
        ref=row(number) if ordered else number,
        out=out,
        account_id=1,
        institution_id=entity,
        instrument_id=number,
        trade_date=day,
        units=D(-10 if out else 10),
        value=D(value),
        value_source="declared" if source == "declared" else "estimated",
        currency=currency,
        value_base=D(base if base is not None else value),
        order=(0, 1, number) if ordered else None,
        max_days=days,
        tolerance_pct=D(tolerance),
    )


def example(*, ordered: bool = True, fifth: str = "500.00") -> list[SecurityLeg]:
    """SPEC 6.8.14: two exits of 1500 whose entries come just before each one."""
    spec = [
        (1, False, "1000.00", ENTRY),
        (2, False, "500.00", ENTRY),
        (3, True, "1500.00", EXIT),
        (4, False, "1000.00", ENTRY),
        (5, False, fifth, ENTRY),
        (6, True, "1500.00", EXIT),
    ]
    return [leg(n, out, value, day, ordered=ordered) for n, out, value, day in spec]


def chosen(result: tg.GroupResult) -> list[tuple[str, str, bool, bool]]:
    return [(p.key.format(), p.quality, p.by_row_order, p.doubtful) for p in result.proposals]


def sets_of(groups: object) -> set[frozenset[object]]:
    return {frozenset(g.key.many) for g in groups}  # type: ignore[attr-defined]


# ------------------------------------------------------------------ the six cases of 6.8.14


def test_row_order_resolves_two_exits_with_the_same_sum() -> None:
    result = find_transfer_groups(example())
    assert chosen(result) == [
        ("one_to_many:s1r3:s1r2,s1r1", "exact", True, False),
        ("one_to_many:s1r6:s1r5,s1r4", "exact", True, False),
    ]
    assert not result.ambiguous and not result.truncated


def test_without_row_order_both_are_ambiguous_and_accepting_one_solves_the_other() -> None:
    result = find_transfer_groups(example(ordered=False))
    assert not result.proposals
    assert [a.single for a in result.ambiguous] == [3, 6]
    for single in result.ambiguous:
        assert sets_of(single.options) == {frozenset(x) for x in ([1, 2], [1, 5], [4, 2], [4, 5])}
        assert all(o.quality == "exact" for o in single.options)
    after = find_transfer_groups(example(ordered=False), taken={1, 2, 3})
    assert [(p.key.single, set(p.key.many), p.quality, p.doubtful) for p in after.proposals] == [
        (6, {4, 5}, "exact", False)
    ]


def test_a_near_block_with_exact_rivals_is_ambiguous_then_doubtful() -> None:
    legs = example(fifth="492.50")
    result = find_transfer_groups(legs)
    assert chosen(result) == [("one_to_many:s1r3:s1r2,s1r1", "exact", True, False)]
    [other] = result.ambiguous
    assert other.single == row(6)
    assert [(set(o.key.many), o.quality) for o in other.options] == [
        ({row(5), row(4)}, "near"),
        ({row(4), row(2)}, "exact"),
        ({row(2), row(1)}, "exact"),
    ]
    after = find_transfer_groups(legs, taken={row(1), row(2), row(3)})
    [only] = after.proposals
    assert (only.quality, only.doubtful, only.residual, only.residual_pct) == (
        "near",
        True,
        D("-7.5000"),
        D("0.5000"),
    )


def test_estimated_pair_is_doubtful_and_the_same_declared_values_are_not_proposed() -> None:
    out = leg(1, True, "987.00", EXIT, ordered=False, source="estimated")
    inn = leg(2, False, "998.00", ENTRY, ordered=False, source="estimated")
    [found] = find_transfer_groups([out, inn]).proposals
    assert (found.quality, found.doubtful) == ("estimated", True)
    declared = [replace(x, value_source="declared") for x in (out, inn)]
    assert not find_transfer_groups(declared).proposals


def test_other_currency_is_compared_in_base_and_doubtful() -> None:
    out = leg(1, True, "1000.00", EXIT, currency="EUR")
    inn = leg(2, False, "1100.00", ENTRY, currency="USD", base="1001.00")
    [found] = find_transfer_groups([out, inn], base_currency="EUR").proposals
    assert (found.quality, found.doubtful, found.compare_currency) == ("cross", True, "EUR")
    assert found.weights == (D("1001.0000"),)
    no_rate = replace(inn, value_base=None)
    assert not find_transfer_groups([out, no_rate]).proposals
    assert group_relation(out, [no_rate]) == "E_GROUP_INVALID"


def test_limits_of_the_wide_band_the_legs_and_the_window() -> None:
    out = leg(1, True, "1000.00", EXIT, source="estimated")
    assert find_transfer_groups([out, leg(2, False, "1050.00")]).proposals
    assert not find_transfer_groups([out, leg(2, False, "1050.01")]).proposals
    big = leg(20, True, "130.00", EXIT)
    thirteen = [leg(i, False, "10.00") for i in range(1, 14)]
    assert not find_transfer_groups([*thirteen, big]).proposals
    twelve = leg(20, True, "120.00", EXIT)
    [found] = find_transfer_groups([*thirteen[:12], twelve]).proposals
    assert len(found.key.many) == 12
    late = leg(2, False, "10.00", EXIT + timedelta(days=11))
    assert not find_transfer_groups([leg(1, True, "10.00", EXIT), late]).proposals
    assert find_transfer_groups(
        [leg(1, True, "10.00", EXIT, days=15), late]
    ).proposals  # the window of the single leg counts


# ------------------------------------------------------------------ each rule on its own


def test_dates_entity_cent_and_tolerance() -> None:
    out = leg(1, True, "100.00", EXIT)
    before = leg(2, False, "100.00", EXIT - timedelta(days=1))
    assert group_relation(out, [before]) == "E_GROUP_INVALID"
    assert not isinstance(group_relation(out, [leg(2, False, "100.00", EXIT)]), str)
    assert not isinstance(
        group_relation(out, [leg(2, False, "100.00", EXIT + timedelta(days=10))]), str
    )
    other = [leg(2, False, "50.00", entity=2), leg(3, False, "50.00", entity=2)]
    assert group_relation(out, other) == "E_GROUP_INVALID"
    assert not isinstance(group_relation(out, [leg(2, False, "100.00", entity=2)]), str)
    two = [leg(2, False, "50.00"), leg(3, False, "50.02")]
    found = group_relation(out, two)
    assert isinstance(found, GroupProposal) and found.quality == "exact"
    three = group_relation(out, [leg(2, False, "50.00"), leg(3, False, "50.03")])
    assert isinstance(three, GroupProposal) and three.quality == "near" and three.doubtful
    at = group_relation(out, [leg(2, False, "100.50")])
    assert isinstance(at, GroupProposal) and at.quality == "near" and not at.doubtful
    assert group_relation(out, [leg(2, False, "100.51")]) == "E_GROUP_INVALID"


def test_manual_composition_up_to_ten_percent() -> None:
    out = leg(1, True, "1000.00", EXIT)
    ok = group_relation(out, [leg(2, False, "1100.00")], manual=True)
    assert isinstance(ok, GroupProposal) and ok.quality == "manual" and ok.doubtful
    assert group_relation(out, [leg(2, False, "1100.10")], manual=True) == "E_GROUP_MISMATCH"
    exact = group_relation(out, [leg(2, False, "1000.00")], manual=True)
    assert isinstance(exact, GroupProposal) and exact.quality == "exact" and not exact.doubtful
    thirteen = [leg(i, False, "1.00") for i in range(2, 15)]
    assert group_relation(out, thirteen, manual=True) == "E_GROUP_INVALID"
    later = leg(2, False, "1000.00", EXIT + timedelta(days=31))
    assert not isinstance(group_relation(out, [later], manual=True), str)


def test_many_to_one_uses_the_exits_around_the_entry() -> None:
    legs = [
        leg(1, True, "400.00", EXIT),
        leg(2, True, "600.00", EXIT),
        leg(3, False, "1000.00", ENTRY),
    ]
    [found] = find_transfer_groups(legs).proposals
    assert found.key.format() == "many_to_one:s1r3:s1r2,s1r1"
    assert found.by_row_order and found.quality == "exact"


def test_dismissed_and_taken_legs_are_left_out() -> None:
    legs = example(ordered=False)
    some = frozenset({legs_key([3, 1, 2]), legs_key([3, 1, 5]), legs_key([3, 4, 2])})
    result = find_transfer_groups(legs, dismissed=some, taken={6})
    assert [(p.key.single, set(p.key.many)) for p in result.proposals] == [(3, {4, 5})]
    batch = GroupKey("one_to_many", row(3), (row(1), row(2)))
    result = find_transfer_groups(example(), dismissed_keys={batch})
    assert all(p.key.identity() != batch.identity() for p in result.proposals)


def test_only_groups_with_a_row_of_the_file_are_reported_when_asked() -> None:
    stored = [leg(1, True, "10.00", EXIT, ordered=False), leg(2, False, "10.00", ordered=False)]
    assert find_transfer_groups(stored).proposals
    assert not find_transfer_groups(stored, require_file_side=True).proposals


def test_candidates_for_composing_by_hand() -> None:
    out = leg(0, True, "100.00", EXIT)
    legs = [leg(i, False, f"{i}.00") for i in range(1, 80)]
    legs.append(leg(90, False, "100.00", entity=2))
    legs.append(leg(91, False, "100.00", EXIT + timedelta(days=32)))
    found = candidates_for(out, legs)
    assert len(found) == tg.GROUP_MANUAL_CANDIDATES
    assert [x.ref for x in found[:3]] == [row(1), row(2), row(3)]
    assert row(90) not in {x.ref for x in found} and row(91) not in {x.ref for x in found}


def test_group_key_text() -> None:
    key = GroupKey("one_to_many", row(3), (row(1), 25))
    assert key.format() == "one_to_many:s1r3:s1r1,25"
    assert parse_group_key(key.format()) == key
    bad = [
        "one_to_many:1:1",
        "many_to_one:1:2",
        "one_to_many:1:2,2",
        "other:1:2",
        "one_to_many:1:" + ",".join(str(i) for i in range(2, 15)),
        "one_to_many:1:" + "9" * 400,
    ]
    for text in bad:
        with pytest.raises(ImportError_) as exc:
            parse_group_key(text)
        assert exc.value.code == "E_RANGE" and text not in str(exc.value)


# ------------------------------------------------------------------ budgets (T6)


def adverse(kind: str, ordered: bool) -> list[SecurityLeg]:
    rng = random.Random(7)  # nosec B311 - reproducible test data
    if kind == "equal":
        return [leg(i, i % 2 == 0, "100.00", EXIT, ordered=ordered) for i in range(2000)]
    if kind == "powers":
        return [
            leg(i, i % 50 == 0, str(2 ** (i % 24)) + (".50" if i % 50 == 0 else ""), EXIT,
                ordered=ordered)
            for i in range(2000)
        ]  # fmt: skip
    if kind == "near":
        return [
            leg(i, i % 2 == 0, "1000.00" if i % 2 == 0 else "1003.00", EXIT, ordered=ordered)
            for i in range(2000)
        ]
    return [
        leg(i, i % 2 == 0, f"{rng.randint(900, 1100)}.00", EXIT + timedelta(i % 8),
            ordered=ordered)
        for i in range(2000)
    ]  # fmt: skip


@pytest.mark.parametrize("ordered", [True, False])
@pytest.mark.parametrize("kind", ["equal", "powers", "near", "dense"])
def test_two_thousand_adverse_legs_stay_within_budget(kind: str, ordered: bool) -> None:
    legs = adverse(kind, ordered)
    started = time.perf_counter()
    result = find_transfer_groups(legs)
    elapsed = time.perf_counter() - started
    assert result.nodes <= tg.GROUP_NODE_BUDGET
    if result.truncated:
        assert not result.proposals and not result.ambiguous
    assert elapsed < 5  # the target is 1 s on the reference machine; CI machines are slower


def test_a_leg_over_its_budget_is_search_limited() -> None:
    legs = [leg(0, True, "101.00", EXIT)] + [leg(i, False, "20.00") for i in range(1, 25)]
    result = find_transfer_groups([x if not x.out else replace(x, order=None) for x in legs])
    [single] = result.ambiguous
    assert single.limited and not single.options
    assert result.nodes == tg.GROUP_NODE_BUDGET_LEG


def test_over_the_global_budget_nothing_is_proposed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tg, "GROUP_NODE_BUDGET", 3)
    result = find_transfer_groups(example(ordered=False))
    assert result.truncated and result.nodes == 3
    assert not result.proposals and not result.ambiguous


# ------------------------------------------------------------------ properties


@st.composite
def random_legs(draw: st.DrawFn) -> list[SecurityLeg]:
    size = draw(st.integers(0, 24))
    ordered = draw(st.booleans())
    out: list[SecurityLeg] = []
    for i in range(1, size + 1):
        cents = draw(st.sampled_from([0, 0, 1, 250, 3000]))
        value = D(draw(st.sampled_from([100, 200, 300, 500, 1000]))) + D(cents) / 100
        out.append(
            leg(
                i,
                draw(st.booleans()),
                str(value),
                EXIT + timedelta(days=draw(st.integers(0, 4))),
                ordered=ordered,
                source=draw(st.sampled_from(["declared", "declared", "declared", "estimated"])),
                entity=draw(st.sampled_from([1, 1, 1, 2])),
                currency=draw(st.sampled_from(["EUR", "EUR", "EUR", "USD"])),
                days=draw(st.sampled_from([2, 10])),
                tolerance=draw(st.sampled_from(["0.5", "2"])),
            )
        )
    return out


def check_group(by_ref: dict[object, SecurityLeg], group: GroupProposal) -> None:
    single = by_ref[group.key.single]
    again = group_relation(single, [by_ref[r] for r in group.key.many])
    assert isinstance(again, GroupProposal)
    assert (again.quality, again.residual, again.weights) == (
        group.quality,
        group.residual,
        group.weights,
    )
    assert group.doubtful == again.doubtful


@settings(max_examples=1000, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(random_legs(), st.randoms(use_true_random=False))
def test_properties(legs: list[SecurityLeg], rng: random.Random) -> None:
    result = find_transfer_groups(legs)
    by_ref: dict[object, SecurityLeg] = {x.ref: x for x in legs}
    used: list[object] = []
    for group in result.proposals:
        check_group(by_ref, group)
        used += [group.key.single, *group.key.many]
    assert len(used) == len(set(used))  # each leg in at most one proposal
    for single in result.ambiguous:
        assert len(single.options) <= tg.AMBIGUOUS_SHOWN
        for option in single.options:
            check_group(by_ref, option)
    assert result.nodes <= tg.GROUP_NODE_BUDGET
    shuffled = list(legs)
    rng.shuffle(shuffled)
    assert find_transfer_groups(shuffled) == result


@settings(max_examples=1000, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(st.lists(st.lists(st.integers(1, 50_000), min_size=1, max_size=12), max_size=5))
def test_exact_blocks_in_row_order_go_to_their_exit(blocks: list[list[int]]) -> None:
    legs: list[SecurityLeg] = []
    expected: dict[object, set[object]] = {}
    number = 0
    for block in blocks:
        entries = []
        for cents in block:
            number += 1
            entries.append(row(number))
            legs.append(leg(number, False, str(D(cents) / 100)))
        number += 1
        legs.append(leg(number, True, str(D(sum(block)) / 100), EXIT))
        expected[row(number)] = set(entries)
    result = find_transfer_groups(legs)
    assert {p.key.single: set(p.key.many) for p in result.proposals} == expected
    assert all(p.by_row_order and p.quality == "exact" for p in result.proposals)


# ------------------------------------------------------------------ cost outside the window


def spread_out(count: int) -> list[SecurityLeg]:
    """Legs of one value whose dates are 40 days apart: no leg has a partner in its window."""
    start = date(1900, 1, 1)
    return [
        leg(
            i,
            i % 2 == 0,
            "100.00",
            start + timedelta(days=40 * (i // 2) + (0 if i % 2 == 0 else 35)),
            ordered=False,
        )
        for i in range(count)
    ]


def test_legs_of_one_value_outside_the_window_are_not_walked() -> None:
    legs = spread_out(20_000)
    started = time.perf_counter()
    result = find_transfer_groups(legs, base_currency="EUR")
    elapsed = time.perf_counter() - started
    assert result.nodes == 0 and not result.proposals and not result.ambiguous
    assert elapsed < 5  # under 0.5 s on the reference machine; it was 25 s before the day index


def test_every_entry_examined_is_charged_even_if_it_cannot_pair() -> None:
    """A dismissed or wrong-direction date never makes an examined entry free."""
    out = leg(1, True, "100.00", EXIT, ordered=False)
    entries = [leg(i, False, "100.00", EXIT, ordered=False, entity=2) for i in range(2, 30)]
    dismissed = frozenset(legs_key([1, x.ref]) for x in entries if isinstance(x.ref, int))
    result = find_transfer_groups([out, *entries], dismissed=dismissed)
    assert not result.proposals
    assert result.nodes >= len(entries)
