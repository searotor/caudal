"""Categorization rules (SPEC 5.10; phase 4b criteria 3 and 5). Only invented texts."""

from __future__ import annotations

import os
import time
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.core.calc.model import AccountInfo, MovementRow
from app.core.categorize import (
    MAX_RULES,
    CategorizableRow,
    CategorizeError,
    CategoryRuleSpec,
    RuleMatcher,
    RuleTarget,
    apply_rules,
    changes_by_category,
    default_track_cashflow,
    is_categorizable,
    match_rule,
    normalize_rule_value,
    sort_rules,
)
from app.core.textnorm import normalize_text
from app.core.types import MovementType as T
from app.imports.textnorm import normalize_text as imports_normalize_text

PROPERTY = settings(max_examples=1000, deadline=None, suppress_health_check=[HealthCheck.too_slow])
D = Decimal


def rule(
    rid: int,
    value: str,
    *,
    op: str = "contains",
    field: str = "description",
    sign: str = "any",
    account: int | None = None,
    category: int = 1,
    priority: int = 100,
) -> CategoryRuleSpec:
    return CategoryRuleSpec(
        id=rid,
        priority=priority,
        field=field,  # type: ignore[arg-type]
        op=op,  # type: ignore[arg-type]
        value=normalize_rule_value(value),
        sign=sign,  # type: ignore[arg-type]
        account_id=account,
        category_id=category,
    )


def row(
    desc: str | None = None, cp: str | None = None, amount: str = "-10", account: int = 1
) -> CategorizableRow:
    return CategorizableRow(account, D(amount), desc, cp)


def both(r: CategorizableRow, rules: list[CategoryRuleSpec]) -> CategoryRuleSpec | None:
    """Linear reference and indexed matcher must agree; return the common answer."""
    linear = match_rule(r, sort_rules(rules))
    assert RuleMatcher(rules).match(r) == linear
    return linear


# ---------------------------------------------------------------- normalization


@PROPERTY
@given(st.text(alphabet=st.characters(codec="utf-8"), max_size=40))
def test_core_normalization_equals_import_profiles(text: str) -> None:
    """app/core/textnorm duplicates app/imports/textnorm (the core cannot import app/imports)."""
    assert normalize_text(text) == imports_normalize_text(text)


def test_rule_value_is_normalized_and_bounded() -> None:
    assert normalize_rule_value("  Qz\u00a0  MARKET ") == "qz market"
    assert len(normalize_rule_value("x" * 100)) == 100
    with pytest.raises(CategorizeError) as e:
        normalize_rule_value("x" * 101)
    assert e.value.code == "E_RULE_VALUE_TOO_LONG"
    assert "xxx" not in str(e.value)
    with pytest.raises(CategorizeError) as e:
        normalize_rule_value("x" * 5000)
    assert e.value.code == "E_RULE_VALUE_TOO_LONG"
    with pytest.raises(CategorizeError) as e:
        normalize_rule_value(" \u00a0 ")
    assert e.value.code == "E_RULE_VALUE_EMPTY"
    # Whitespace collapses before counting: 100 letters + padding is fine.
    assert normalize_rule_value("  " + "y" * 100 + "  ") == "y" * 100


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"value": "x" * 101}, "E_RULE_VALUE_TOO_LONG"),
        ({"value": ""}, "E_RULE_VALUE_EMPTY"),
        ({"value": "Not Normalized"}, "E_RULE_VALUE_NOT_NORMALIZED"),
        ({"value": "two  spaces"}, "E_RULE_VALUE_NOT_NORMALIZED"),
        ({"priority": 0}, "E_RULE_PRIORITY"),
        ({"priority": 100_001}, "E_RULE_PRIORITY"),
        ({"field": "amount"}, "E_RULE_FIELD"),
        ({"op": "regex"}, "E_RULE_OP"),
        ({"sign": "zero"}, "E_RULE_SIGN"),
    ],
)
def test_rule_spec_validation(kwargs: dict[str, object], code: str) -> None:
    fields: dict[str, object] = {
        "id": 1,
        "priority": 1,
        "field": "description",
        "op": "contains",
        "value": "ok",
        "sign": "any",
        "account_id": None,
        "category_id": 1,
    }
    fields.update(kwargs)
    with pytest.raises(CategorizeError) as e:
        CategoryRuleSpec(**fields)  # type: ignore[arg-type]
    assert e.value.code == code


def test_priority_bounds_are_inclusive() -> None:
    assert rule(1, "a", priority=1).priority == 1
    assert rule(1, "a", priority=100_000).priority == 100_000


# ---------------------------------------------------------------- matching semantics


def test_operators_on_both_fields() -> None:
    rules = [rule(1, "qz market", op="equals")]
    assert both(row("QZ  Market"), rules) == rules[0]
    assert both(row("qz market 12"), rules) is None
    rules = [rule(1, "qz", op="starts_with")]
    assert both(row("QZ MARKET"), rules) == rules[0]
    assert both(row("the qz"), rules) is None
    rules = [rule(1, "market", op="contains")]
    assert both(row("QZ MARKET 0412"), rules) == rules[0]
    rules = [rule(1, "acme sl", op="equals", field="counterparty")]
    assert both(row("acme sl", cp="other"), rules) is None
    assert both(row("other", cp="ACME SL"), rules) == rules[0]


def test_missing_field_never_matches() -> None:
    rules = [rule(1, "a", op="contains", field="counterparty")]
    assert both(row("a", cp=None), rules) is None


def test_accents_count() -> None:
    rules = [rule(1, "cafe", op="equals")]
    assert both(row("CAFÉ"), rules) is None
    assert both(row("Cafe"), rules) == rules[0]


@pytest.mark.parametrize("value", ["a.c", "(.*)", "a+", "[x]", "^start", "end$", "a|b", "\\d"])
def test_regex_characters_are_literal(value: str) -> None:
    rules = [rule(1, value, op="contains")]
    assert both(row(f"zz{value}zz"), rules) == rules[0]
    assert both(row("zzabczz zzaaa zzx zzstart zzend zzb zz1"), rules) is None


def test_sign_filter() -> None:
    rules = [rule(1, "x", sign="positive", category=1), rule(2, "x", sign="negative", category=2)]
    assert both(row("x", amount="5"), rules) == rules[0]
    assert both(row("x", amount="-5"), rules) == rules[1]
    assert both(row("x", amount="0"), rules) is None
    assert both(row("x", amount="0"), [rule(3, "x", sign="any")]) is not None


def test_account_filter() -> None:
    rules = [rule(1, "x", account=2, category=7), rule(2, "x", category=8, priority=200)]
    assert both(row("x", account=2), rules) == rules[0]
    assert both(row("x", account=1), rules) == rules[1]


def test_first_by_priority_then_id() -> None:
    low = rule(5, "x", priority=10, category=1)
    high = rule(1, "x", priority=20, category=2)
    assert both(row("x"), [high, low]) == low
    tie_a = rule(3, "x", priority=10, category=3)
    tie_b = rule(4, "x", priority=10, category=4, op="equals")
    assert both(row("x"), [tie_b, tie_a]) == tie_a
    # An equals rule with a better priority wins over a contains rule found first.
    eq = rule(9, "x y", op="equals", priority=1, category=9)
    assert both(row("x y"), [low, eq]) == eq


def test_rule_limit() -> None:
    rules = [rule(i, f"v{i}") for i in range(1, MAX_RULES + 1)]
    assert len(RuleMatcher(rules).rules) == MAX_RULES
    rules.append(rule(MAX_RULES + 1, "extra"))
    with pytest.raises(CategorizeError) as e:
        RuleMatcher(rules)
    assert e.value.code == "E_RULES_LIMIT"
    with pytest.raises(CategorizeError):
        match_rule(row("x"), rules)
    with pytest.raises(CategorizeError) as e:
        sort_rules([rule(1, "a"), rule(1, "b")])
    assert e.value.code == "E_RULE_DUPLICATE_ID"


# ---------------------------------------------------------------- properties

_alphabet = st.sampled_from(["a", "b", "A", " ", "\u00a0", "é"])
_text = st.lists(_alphabet, max_size=6).map("".join)
_value = _text.map(normalize_text).filter(bool)
_rule_st = st.tuples(
    st.integers(1, 4),  # priority (ties on purpose)
    st.sampled_from(["description", "counterparty"]),
    st.sampled_from(["equals", "starts_with", "contains"]),
    _value,
    st.sampled_from(["any", "positive", "negative"]),
    st.sampled_from([None, 1, 2]),
    st.integers(1, 5),
)


@st.composite
def rule_sets(draw: st.DrawFn) -> list[CategoryRuleSpec]:
    specs = draw(st.lists(_rule_st, max_size=12))
    ids = draw(st.permutations(range(1, len(specs) + 1)))
    return [
        CategoryRuleSpec(rid, p, f, o, v, s, a, c)  # type: ignore[arg-type]
        for rid, (p, f, o, v, s, a, c) in zip(ids, specs, strict=True)
    ]


rows_st = st.builds(
    CategorizableRow,
    account_id=st.sampled_from([1, 2]),
    amount=st.sampled_from([D(-3), D(0), D("2.5")]),
    description=st.none() | _text,
    counterparty=st.none() | _text,
)
sources = st.sampled_from(["manual", "rule", None])


@st.composite
def targets(draw: st.DrawFn) -> list[RuleTarget]:
    out = []
    for mid, r in enumerate(draw(st.lists(rows_st, max_size=10)), start=1):
        source = draw(sources)
        category = None if source is None else draw(st.none() | st.integers(1, 5))
        if source == "rule" and category is None:
            source = None
        rule_id = draw(st.none() | st.integers(1, 12)) if source == "rule" else None
        out.append(RuleTarget(mid, r, category, source, rule_id))  # type: ignore[arg-type]
    return out


@PROPERTY
@given(rule_sets(), rows_st)
def test_indexed_matcher_equals_linear_reference(
    rules: list[CategoryRuleSpec], r: CategorizableRow
) -> None:
    both(r, rules)


def _apply(ts: list[RuleTarget], changes: list) -> list[RuleTarget]:  # type: ignore[type-arg]
    by_id = {c.movement_id: c for c in changes}
    out = []
    for t in ts:
        c = by_id.get(t.movement_id)
        out.append(
            t
            if c is None
            else replace(t, category_id=c.new_category_id, source=c.source, rule_id=c.rule_id)
        )
    return out


@PROPERTY
@given(rule_sets(), targets(), st.booleans())
def test_applying_rules_twice_gives_the_same_result(
    rules: list[CategoryRuleSpec], ts: list[RuleTarget], only_uncategorized: bool
) -> None:
    first = _apply(ts, apply_rules(ts, rules, only_uncategorized=only_uncategorized))
    again = apply_rules(first, rules, only_uncategorized=only_uncategorized)
    assert again == []
    assert _apply(first, again) == first


@PROPERTY
@given(rule_sets(), targets(), st.booleans())
def test_rules_never_change_a_manual_category(
    rules: list[CategoryRuleSpec], ts: list[RuleTarget], only_uncategorized: bool
) -> None:
    changes = apply_rules(ts, RuleMatcher(rules), only_uncategorized=only_uncategorized)
    manual = {t.movement_id for t in ts if t.source == "manual"}
    assert not manual & {c.movement_id for c in changes}
    after = _apply(ts, changes)
    for before, now in zip(ts, after, strict=True):
        if before.source == "manual" or (only_uncategorized and before.category_id is not None):
            assert now == before
        else:  # the result of the rules
            hit = match_rule(before.row, sort_rules(rules))
            assert now.category_id == (hit.category_id if hit else None)
            assert now.source == ("rule" if hit else None)


def test_batch_preview_counts_by_category() -> None:
    rules = [rule(1, "x", category=3)]
    ts = [
        RuleTarget(1, row("x"), None, None),
        RuleTarget(2, row("x"), 3, "rule", 1),  # unchanged
        RuleTarget(3, row("y"), 3, "rule", 1),  # loses the rule's category
        RuleTarget(4, row("x"), 9, "manual"),  # manual: untouched
        RuleTarget(5, row("x"), None, "manual"),  # manual removal: untouched
    ]
    changes = apply_rules(ts, rules)
    assert {c.movement_id for c in changes} == {1, 3}
    assert changes_by_category(changes) == {3: 1, None: 1}
    only_empty = apply_rules(ts, rules, only_uncategorized=True)
    assert [c.movement_id for c in only_empty] == [1]


# ---------------------------------------------------------------- categorizable movements


def _account(aid: int, type_: str, track: bool) -> AccountInfo:
    return AccountInfo(aid, 1, type_, "EUR", True, None, {1: D(100)}, True, None, track)


def _move(t: T, account: int = 1, instrument: int | None = None) -> MovementRow:
    return MovementRow(
        1, account, instrument, t, date(2025, 1, 1), 0, None, None, D(-1), "EUR",
        None, None, None, None, None, None,
    )  # fmt: skip


@pytest.mark.parametrize("t", list(T))
def test_is_categorizable(t: T) -> None:
    tracked = _account(1, "current", True)
    expected = t in (T.CONTRIBUTION, T.WITHDRAWAL, T.INTEREST, T.FEE, T.TAX)
    assert is_categorizable(_move(t), tracked) is expected
    # Never with an instrument, never in an account with track_cashflow = 0.
    assert is_categorizable(_move(t, instrument=1), tracked) is False
    assert is_categorizable(_move(t), _account(1, "current", False)) is False


def test_credit_card_is_an_ordinary_tracked_account() -> None:
    assert default_track_cashflow("credit_card")
    assert default_track_cashflow("current")
    assert default_track_cashflow("savings")
    assert not default_track_cashflow("brokerage")
    assert not default_track_cashflow("fund_account")
    card = _account(5, "credit_card", default_track_cashflow("credit_card"))
    assert is_categorizable(_move(T.WITHDRAWAL, account=5), card)
    assert not is_categorizable(_move(T.TRANSFER_IN, account=5), card)
    with pytest.raises(ValueError, match="E_ACCOUNT_MISMATCH"):
        is_categorizable(_move(T.WITHDRAWAL, account=1), card)


# ---------------------------------------------------------------- performance (criterion 5)


def test_500_rules_over_10000_rows_under_2_seconds() -> None:
    """Worst case: no row matches, so every contains rule of both fields is scanned."""
    words = [f"{chr(97 + i % 26)}{chr(97 + (i // 26) % 26)}q{i:04d}" for i in range(MAX_RULES)]
    ops = ("contains", "starts_with", "equals")
    rules = [
        rule(
            i + 1,
            words[i],
            op=ops[i % 3] if i % 5 else "contains",
            field="description" if i % 2 else "counterparty",
            sign=("any", "positive", "negative")[i % 3],
            account=None if i % 4 else 1,
            priority=1 + i % 50,
        )
        for i in range(MAX_RULES)
    ]
    rows = [
        RuleTarget(
            k,
            row(
                f"Invented purchase {k:05d} at shop number {k % 97} city zz" * 2,
                f"Invented counterparty {k % 113} ltd",
                amount=str(k % 7 - 3),
                account=1 + k % 2,
            ),
            None,
            None,
        )
        for k in range(10_000)
    ]
    slack = float(os.environ.get("CAUDAL_PERF_SLACK", "1"))
    t0 = time.perf_counter()
    changes = apply_rules(rows, rules)
    elapsed = time.perf_counter() - t0
    assert changes == []
    # SPEC 13 phase 4b criterion 5: < 2 s on the reference machine (slack for shared runners).
    assert elapsed < 2.0 * slack


@pytest.mark.parametrize("value", ["\ud800", "a\udfffb", "\ue000", "\u0378", "a\x00", "a\u200eb"])
def test_rule_value_rejects_every_other_category(value: str) -> None:
    with pytest.raises(CategorizeError) as e:
        normalize_rule_value(value)
    assert e.value.code == "E_RULE_VALUE_CHARS"
