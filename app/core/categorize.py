"""Categorization of income and expenses (SPEC 5.10, 8.4 bis): pure, no database, no network.

- `is_categorizable` decides which movements enter the statistics of 5.10.
- `CategoryRuleSpec` is a validated rule (literal value <= 100 characters, already normalized as
  in IMPORT_PROFILES section 2); `match_rule` is the linear reference of the matching semantics
  and `RuleMatcher` the indexed version that services use (500 rules x 10 000 rows < 2 s).
- `apply_rules` computes the assignments of a batch and never touches a `manual` category.

Comparisons are always literal (equality, prefix or substring): no regular expressions, no
wildcards. Errors carry only closed codes, never the texts of rules or movements (INC-I1).
"""

from __future__ import annotations

import unicodedata
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal, get_args

from app.core.calc.model import AccountInfo, MovementRow
from app.core.textnorm import normalize_text
from app.core.types import Money, MovementType

MAX_RULES = 500  # per installation (THREAT_MODEL INC-D1)
MAX_RULE_VALUE_CHARS = 100
PRIORITY_MIN = 1
PRIORITY_MAX = 100_000
# A raw value longer than this is rejected before normalizing it (bounded work on hostile input).
_MAX_RAW_VALUE_CHARS = 1_000

RuleField = Literal["description", "counterparty"]
RuleOp = Literal["equals", "starts_with", "contains"]
RuleSign = Literal["any", "positive", "negative"]
CategorySource = Literal["manual", "rule"]

RULE_FIELDS: tuple[RuleField, ...] = get_args(RuleField)
RULE_OPS: tuple[RuleOp, ...] = get_args(RuleOp)
RULE_SIGNS: tuple[RuleSign, ...] = get_args(RuleSign)

# SPEC 5.10: only these types, without instrument, in accounts with track_cashflow = 1.
CATEGORIZABLE_TYPES = frozenset(
    {
        MovementType.CONTRIBUTION,
        MovementType.WITHDRAWAL,
        MovementType.INTEREST,
        MovementType.FEE,
        MovementType.TAX,
    }
)
# SPEC 4.2: default of account.track_cashflow (decision 28 adds credit cards).
TRACK_CASHFLOW_DEFAULT_TYPES = frozenset({"current", "savings", "credit_card"})


class CategorizeError(ValueError):
    """Invalid rule or rule set. `code` is closed; the message never contains a rule value."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def default_track_cashflow(account_type: str) -> bool:
    """Default of `account.track_cashflow` for a new account of `account_type` (SPEC 4.2)."""
    return account_type in TRACK_CASHFLOW_DEFAULT_TYPES


def is_categorizable(m: MovementRow, account: AccountInfo) -> bool:
    """SPEC 5.10: track_cashflow account, no instrument, and an income/expense type.

    Transfers (paired or not), every movement with an instrument, adjustments and splits are
    always out. A credit card (decision 28) is an ordinary track_cashflow account: its purchases
    are categorizable withdrawals and its paired monthly settlement is a transfer (out).
    """
    if account.id != m.account_id:
        raise ValueError("E_ACCOUNT_MISMATCH")
    return categorizable_fields(m.type, m.instrument_id, account.track_cashflow)


def categorizable_fields(
    movement_type: MovementType, instrument_id: int | None, track_cashflow: bool
) -> bool:
    """The rule of ``is_categorizable`` on plain values (rows that are not ``MovementRow``)."""
    return track_cashflow and instrument_id is None and movement_type in CATEGORIZABLE_TYPES


def normalize_rule_value(raw: str) -> str:
    """Normalize a rule value as stored (IMPORT_PROFILES section 2) and check its length.

    The result is a literal: characters such as `.*+?[]()^$|\\` have no special meaning.
    Raises `CategorizeError` with `E_RULE_VALUE_EMPTY`, `E_RULE_VALUE_TOO_LONG` or
    `E_RULE_VALUE_CHARS` (a control or format character).
    """
    if len(raw) > _MAX_RAW_VALUE_CHARS:
        raise CategorizeError("E_RULE_VALUE_TOO_LONG")
    value = normalize_text(raw)
    _check_value(value)
    return value


def _check_value(value: str) -> None:
    if not value:
        raise CategorizeError("E_RULE_VALUE_EMPTY")
    if len(value) > MAX_RULE_VALUE_CHARS:
        raise CategorizeError("E_RULE_VALUE_TOO_LONG")
    # Control, format, surrogate, private-use and unassigned characters (NUL, bidi marks,
    # zero-width, lone surrogates...) are never a literal anyone types and could not be matched,
    # stored or shown safely.
    if any(unicodedata.category(ch).startswith("C") for ch in value):
        raise CategorizeError("E_RULE_VALUE_CHARS")


def _is_reference(word: str) -> bool:
    """A number, or a word that is mostly one: it changes from one equal movement to the next."""
    digits = sum(ch.isdigit() for ch in word)
    return digits >= 3 or (digits > 0 and not any(ch.isalpha() for ch in word))


def general_rule_text(text: str | None) -> tuple[RuleOp, str] | None:
    """(operator, value) of a rule for the movements equal to one with this text: its longest run
    of words without numbers or references, which the literal comparison can still find. ``None``
    when nothing worth matching is left."""
    words = normalize_text((text or "")[:_MAX_RAW_VALUE_CHARS]).split(" ")
    runs: list[tuple[int, str]] = []  # (first word, the run)
    start = 0
    for i, word in enumerate([*words, "0"]):
        if _is_reference(word):
            if i > start:
                runs.append((start, " ".join(words[start:i])))
            start = i + 1
    if not runs:
        return None
    first, run = max(runs, key=lambda r: (len(r[1]), -r[0]))
    value = run[:MAX_RULE_VALUE_CHARS].rstrip()
    if sum(ch.isalpha() for ch in value) < 3:
        return None
    if first:
        return "contains", value
    if value == " ".join(words):
        return "equals", value
    return "starts_with", value


@dataclass(frozen=True)
class CategoryRuleSpec:
    """An active `category_rule` (SPEC 4.2), validated on construction."""

    id: int
    priority: int
    field: RuleField
    op: RuleOp
    value: str  # already normalized (`normalize_rule_value`)
    sign: RuleSign
    account_id: int | None
    category_id: int
    # Its category has subcategories now (SPEC 16.2.2): it still wins the rows it fits, so that no
    # later rule takes them, but it gives them nothing: they wait for the user.
    needs_child: bool = False

    def __post_init__(self) -> None:
        if self.field not in RULE_FIELDS:
            raise CategorizeError("E_RULE_FIELD")
        if self.op not in RULE_OPS:
            raise CategorizeError("E_RULE_OP")
        if self.sign not in RULE_SIGNS:
            raise CategorizeError("E_RULE_SIGN")
        if not PRIORITY_MIN <= self.priority <= PRIORITY_MAX:
            raise CategorizeError("E_RULE_PRIORITY")
        if len(self.value) > MAX_RULE_VALUE_CHARS:
            raise CategorizeError("E_RULE_VALUE_TOO_LONG")
        _check_value(self.value)
        if normalize_text(self.value) != self.value:
            raise CategorizeError("E_RULE_VALUE_NOT_NORMALIZED")


@dataclass(frozen=True)
class CategorizableRow:
    """Minimal view of a movement or of an imported row (SPEC 8.4 bis)."""

    account_id: int
    amount: Money
    description: str | None
    counterparty: str | None


def rule_order_key(rule: CategoryRuleSpec) -> tuple[int, int]:
    """Evaluation order: ascending priority, then ascending id."""
    return (rule.priority, rule.id)


def check_rule_count(n: int) -> None:
    """At most `MAX_RULES` rules (`E_RULES_LIMIT`); the service checks it before inserting."""
    if n > MAX_RULES:
        raise CategorizeError("E_RULES_LIMIT")


def sort_rules(rules: Iterable[CategoryRuleSpec]) -> list[CategoryRuleSpec]:
    """Rules in evaluation order; rejects more than 500 rules and repeated ids."""
    ordered = sorted(rules, key=rule_order_key)
    check_rule_count(len(ordered))
    if len({r.id for r in ordered}) != len(ordered):
        raise CategorizeError("E_RULE_DUPLICATE_ID")
    return ordered


def _sign_ok(sign: RuleSign, amount: Decimal) -> bool:
    if sign == "any":
        return True
    if sign == "positive":
        return amount > 0
    return amount < 0


def _norm(text: str | None) -> str | None:
    return None if text is None else normalize_text(text)


def _text_ok(op: RuleOp, value: str, text: str) -> bool:
    if op == "equals":
        return text == value
    if op == "starts_with":
        return text.startswith(value)
    return value in text


def match_rule(row: CategorizableRow, rules: Sequence[CategoryRuleSpec]) -> CategoryRuleSpec | None:
    """First rule of `rules` (already in (priority, id) order) that fits `row`; linear reference.

    A rule fits when its account filter (None = any account), its sign (on `amount`) and its
    literal comparison on the normalized field all hold. A missing field never fits.
    """
    check_rule_count(len(rules))
    texts = {"description": _norm(row.description), "counterparty": _norm(row.counterparty)}
    for rule in rules:
        if rule.account_id is not None and rule.account_id != row.account_id:
            continue
        if not _sign_ok(rule.sign, row.amount):
            continue
        text = texts[rule.field]
        if text is not None and _text_ok(rule.op, rule.value, text):
            return rule
    return None


_Ranked = tuple[int, CategoryRuleSpec]
_NO_RANK = MAX_RULES + 1


class _FieldIndex:
    """Rules of one field indexed by operator; each list in evaluation order."""

    def __init__(self) -> None:
        self.equals: dict[str, list[_Ranked]] = {}
        self.starts: dict[str, list[_Ranked]] = {}
        self.start_lengths: tuple[int, ...] = ()
        self.contains: list[_Ranked] = []

    def add(self, rank: int, rule: CategoryRuleSpec) -> None:
        if rule.op == "equals":
            self.equals.setdefault(rule.value, []).append((rank, rule))
        elif rule.op == "starts_with":
            self.starts.setdefault(rule.value, []).append((rank, rule))
        else:
            self.contains.append((rank, rule))

    def freeze(self) -> None:
        self.start_lengths = tuple(sorted({len(v) for v in self.starts}))


class RuleMatcher:
    """Indexed `match_rule`: same result, bounded cost (SPEC 5.10, criterion 5 of phase 4b).

    `equals` is a dictionary lookup, `starts_with` one lookup per distinct prefix length
    (<= 100), and `contains` a scan in evaluation order that stops at the best rule found so far.
    """

    def __init__(self, rules: Iterable[CategoryRuleSpec]) -> None:
        self.rules: tuple[CategoryRuleSpec, ...] = tuple(sort_rules(rules))
        self._index: dict[str, _FieldIndex] = {f: _FieldIndex() for f in RULE_FIELDS}
        for rank, rule in enumerate(self.rules):
            self._index[rule.field].add(rank, rule)
        for index in self._index.values():
            index.freeze()

    def match(self, row: CategorizableRow) -> CategoryRuleSpec | None:
        return self.match_normalized(
            row.account_id, row.amount, _norm(row.description), _norm(row.counterparty)
        )

    def match_normalized(
        self,
        account_id: int,
        amount: Decimal,
        description: str | None,
        counterparty: str | None,
    ) -> CategoryRuleSpec | None:
        """Like `match` with texts already normalized (`normalize_text`)."""
        best_rank = _NO_RANK
        best: CategoryRuleSpec | None = None

        def first(candidates: Sequence[_Ranked]) -> None:
            nonlocal best_rank, best
            for rank, rule in candidates:
                if rank >= best_rank:
                    return
                if (rule.account_id is None or rule.account_id == account_id) and _sign_ok(
                    rule.sign, amount
                ):
                    best_rank, best = rank, rule
                    return

        for field, text in (("description", description), ("counterparty", counterparty)):
            if text is None:
                continue
            index = self._index[field]
            hit = index.equals.get(text)
            if hit:
                first(hit)
            for length in index.start_lengths:
                if length > len(text):
                    break
                hit = index.starts.get(text[:length])
                if hit:
                    first(hit)
            for rank, rule in index.contains:
                if rank >= best_rank:
                    break
                if (
                    (rule.account_id is None or rule.account_id == account_id)
                    and _sign_ok(rule.sign, amount)
                    and rule.value in text
                ):
                    best_rank, best = rank, rule
                    break
        return best


@dataclass(frozen=True)
class RuleTarget:
    """A categorizable movement with its current assignment (input of `apply_rules`)."""

    movement_id: int
    row: CategorizableRow
    category_id: int | None
    source: CategorySource | None  # None only when category_id is None
    rule_id: int | None = None


@dataclass(frozen=True)
class CategoryChange:
    movement_id: int
    old_category_id: int | None
    new_category_id: int | None
    source: CategorySource | None  # "rule", or None when the rule-assigned category is removed
    rule_id: int | None

    @property
    def category_changed(self) -> bool:
        return self.old_category_id != self.new_category_id


def apply_rules(
    targets: Iterable[RuleTarget],
    rules: Iterable[CategoryRuleSpec] | RuleMatcher,
    *,
    only_uncategorized: bool = False,
) -> list[CategoryChange]:
    """Changes that applying `rules` makes on `targets` (SPEC 5.10, batch and import).

    - A `manual` assignment (also a manual removal: source `manual` with no category) is never
      touched.
    - `only_uncategorized=True` («solo sin categoría») only fills movements without category.
      Otherwise («también las asignadas por reglas») every non-manual movement takes the result
      of the rules, and a rule-assigned category that no rule matches any more is removed.
    - A movement won by a rule marked `needs_child` stays as it is.
    - Only real changes are returned (category, source or rule), so applying the result and
      running again returns nothing (idempotent).

    The caller passes only categorizable movements (`is_categorizable`).
    """
    matcher = rules if isinstance(rules, RuleMatcher) else RuleMatcher(rules)
    changes: list[CategoryChange] = []
    for t in targets:
        if t.source == "manual":
            continue
        if only_uncategorized and t.category_id is not None:
            continue
        hit = matcher.match(t.row)
        if hit is not None and hit.needs_child:
            continue
        if hit is None:
            new: tuple[int | None, CategorySource | None, int | None] = (None, None, None)
        else:
            new = (hit.category_id, "rule", hit.id)
        if (t.category_id, t.source, t.rule_id) != new:
            changes.append(CategoryChange(t.movement_id, t.category_id, new[0], new[1], new[2]))
    return changes


def changes_by_category(changes: Iterable[CategoryChange]) -> Mapping[int | None, int]:
    """How many movements would end in each category (None = uncategorized): batch preview."""
    return dict(Counter(c.new_category_id for c in changes if c.category_changed))
