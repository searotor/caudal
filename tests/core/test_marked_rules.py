"""A rule whose category has subcategories now wins and gives nothing (SPEC 16.2.2)."""

from __future__ import annotations

from decimal import Decimal

from hypothesis import given
from hypothesis import strategies as st

from app.core.categorize import (
    CategorizableRow,
    CategoryRuleSpec,
    RuleMatcher,
    RuleTarget,
    apply_rules,
    match_rule,
    sort_rules,
)

WORDS = ("tasa", "seguro", "tasa seguro", "casa")


def spec(n: int, value: str, *, marked: bool, op: str = "contains") -> CategoryRuleSpec:
    return CategoryRuleSpec(
        id=n, priority=n * 10, field="description", op=op, value=value,  # type: ignore[arg-type]
        sign="any", account_id=None, category_id=100 + n, needs_child=marked,
    )  # fmt: skip


def row(text: str) -> CategorizableRow:
    return CategorizableRow(1, Decimal("-5"), text, None)


@given(
    st.lists(
        st.tuples(
            st.sampled_from(WORDS),
            st.booleans(),
            st.sampled_from(("equals", "starts_with", "contains")),
        ),
        max_size=6,
    ),
    st.sampled_from(WORDS),
)
def test_the_index_and_the_linear_reference_agree(
    rules: list[tuple[str, bool, str]], text: str
) -> None:
    ordered = sort_rules(spec(n, v, marked=k, op=op) for n, (v, k, op) in enumerate(rules, 1))
    assert RuleMatcher(ordered).match(row(text)) == match_rule(row(text), ordered)


def test_what_a_marked_rule_wins_stays_as_it_is() -> None:
    """Rule 1 (marked) and rule 2 both fit «tasa»: nothing passes on to rule 2. Rule 2 alone
    fits «casa»."""
    rules = [spec(1, "tasa", marked=True), spec(2, "asa", marked=False)]
    targets = [
        RuleTarget(1, row("tasa"), None, None),  # pending: stays pending
        RuleTarget(2, row("tasa"), 101, "rule", 1),  # by this rule, before it was marked
        RuleTarget(3, row("tasa"), 102, "rule", 2),  # by another one
        RuleTarget(4, row("casa"), None, None),
        RuleTarget(5, row("nada"), 101, "rule", 1),  # no rule fits any more: removed, as always
    ]
    for only_uncategorized, changed in ((True, {4: 102}), (False, {4: 102, 5: None})):
        found = apply_rules(targets, rules, only_uncategorized=only_uncategorized)
        assert {c.movement_id: c.new_category_id for c in found} == changed
