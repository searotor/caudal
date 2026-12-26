"""Monthly income, expenses and savings (SPEC 5.10): the demo's independent reference (phase 4b).

Pure Python over the canonical ledger JSON (demo/LEDGER_FORMAT.md) and the example rules of
demo/rules.yaml. Nothing here imports app/: the expected figures are written by the generator and
the application must reproduce them, never the other way round. All data is invented.

Scope and rules (SPEC 5.10):
- a movement is categorizable when its account has `track_cashflow` (household scope), it has no
  instrument, and its type is contribution, withdrawal, interest, fee or tax;
- rules are literal (equals, starts_with, contains) on the normalized description or counterparty
  (IMPORT_PROFILES § 2), optionally restricted by sign and account; the lowest priority wins, and
  ties go to the earlier rule in the file; manual categories do not exist in the demo;
- `internal` categories count neither as income nor as expense; a refund inside an expense
  category reduces it, and a charge inside an income category reduces the income;
- uncategorized movements: positive amount = income, negative amount = expense.
"""

from __future__ import annotations

import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from typing import Any

CENT = Decimal("0.01")
RATE = Decimal("0.0000000001")
UNCATEGORIZED = "uncategorized"
CATEGORIZABLE_TYPES = frozenset({"contribution", "withdrawal", "interest", "fee", "tax"})
MAX_RULES = 500
TRACK_TYPES = frozenset({"current", "savings", "credit_card"})
MAX_VALUE = 100

# SPEC 4.2, initial set of categories: code -> kind. Leaves are the codes that are not parents.
CATEGORY_KINDS: dict[str, str] = {
    "income.salary": "income",
    "income.self_employment": "income",
    "income.pension_benefits": "income",
    "income.interest": "income",
    "income.refunds": "income",
    "income.other": "income",
    "expense.housing.rent_mortgage": "expense",
    "expense.housing.utilities": "expense",
    "expense.housing.community_fees": "expense",
    "expense.housing.maintenance": "expense",
    "expense.food.groceries": "expense",
    "expense.food.restaurants": "expense",
    "expense.transport.fuel": "expense",
    "expense.transport.public_transport": "expense",
    "expense.transport.vehicle": "expense",
    "expense.health": "expense",
    "expense.education": "expense",
    "expense.leisure.subscriptions": "expense",
    "expense.leisure.travel": "expense",
    "expense.shopping": "expense",
    "expense.insurance": "expense",
    "expense.taxes": "expense",
    "expense.bank_fees": "expense",
    "expense.gifts_donations": "expense",
    "expense.other": "expense",
    "internal.own_assets": "internal",
}
# Parents (first level) that have children; their totals add the children and direct assignments.
PARENTS = frozenset({"expense.housing", "expense.food", "expense.transport", "expense.leisure"})


def _parent_of(code: str) -> str | None:
    """First-level code of a second-level category, None for categories without children."""
    parts = code.split(".")
    if len(parts) == 3:
        return f"{parts[0]}.{parts[1]}"
    return None


def expense_keys() -> list[str]:
    """Every expense key of the oracle: leaves, first-level parents and the uncategorized bucket."""
    keys = {c for c, k in CATEGORY_KINDS.items() if k == "expense"} | PARENTS
    return [*sorted(keys), UNCATEGORIZED]


def income_keys() -> list[str]:
    return [*sorted(c for c, k in CATEGORY_KINDS.items() if k == "income"), UNCATEGORIZED]


def normalize(text: str | None) -> str:
    """IMPORT_PROFILES § 2: NFC, no BOM, blank variants to spaces, trimmed, single spaces, casefold."""
    if text is None:
        return ""
    value = unicodedata.normalize("NFC", text).replace("\ufeff", "")
    for blank in ("\u00a0", "\u202f", "\u2007"):  # the same set as app/core/textnorm.py
        value = value.replace(blank, " ")
    return " ".join(value.split()).casefold()


@dataclass(frozen=True)
class Rule:
    rule_id: int
    priority: int
    field: str
    op: str
    value: str
    sign: str
    account_id: int | None
    category: str


def load_rules(raw: list[dict[str, Any]], account_ids: dict[str, int]) -> list[Rule]:
    """Validate the rules file (strict keys, literal values, closed sets) and sort them."""
    if len(raw) > MAX_RULES:
        raise ValueError("too many rules")
    keys = {"priority", "field", "op", "value", "sign", "account", "category"}
    rules: list[Rule] = []
    for index, item in enumerate(raw, start=1):
        if set(item) != keys:
            raise ValueError(f"rule {index}: keys {sorted(item)}")
        priority = item["priority"]
        if not isinstance(priority, int) or not 1 <= priority <= 100_000:
            raise ValueError(f"rule {index}: priority")
        if item["field"] not in ("description", "counterparty"):
            raise ValueError(f"rule {index}: field")
        if item["op"] not in ("equals", "starts_with", "contains"):
            raise ValueError(f"rule {index}: op")
        if item["sign"] not in ("any", "positive", "negative"):
            raise ValueError(f"rule {index}: sign")
        value = normalize(str(item["value"]))
        if not 1 <= len(value) <= MAX_VALUE:
            raise ValueError(f"rule {index}: value length")
        if item["category"] not in CATEGORY_KINDS:
            raise ValueError(f"rule {index}: unknown category {item['category']}")
        code = item["account"]
        if code is not None and code not in account_ids:
            raise ValueError(f"rule {index}: unknown account {code}")
        rules.append(
            Rule(
                index,
                priority,
                item["field"],
                item["op"],
                value,
                item["sign"],
                None if code is None else account_ids[code],
                item["category"],
            )
        )
    return sorted(rules, key=lambda r: (r.priority, r.rule_id))


def _matches(rule: Rule, movement: dict[str, Any]) -> bool:
    if rule.account_id is not None and movement["account_id"] != rule.account_id:
        return False
    text = normalize(movement.get(rule.field))
    if rule.op == "equals":
        hit = text == rule.value
    elif rule.op == "starts_with":
        hit = text.startswith(rule.value)
    else:
        hit = rule.value in text
    if not hit:
        return False
    amount = Decimal(movement["amount"])
    if rule.sign == "positive":
        return amount > 0
    if rule.sign == "negative":
        return amount < 0
    return True


def categorize(movement: dict[str, Any], rules: list[Rule]) -> str | None:
    """Category of the first rule that matches (rules are already sorted), or None."""
    for rule in rules:
        if _matches(rule, movement):
            return rule.category
    return None


def _cents(value: Decimal) -> str:
    rounded = value.quantize(CENT, rounding=ROUND_HALF_EVEN)
    if rounded != value:  # the household book is exact to the cent
        raise ValueError(f"not exact to the cent: {value}")
    return format(rounded + Decimal(0), "f")


def _months(start: date, end: date) -> list[str]:
    months = []
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        months.append(f"{year:04d}-{month:02d}")
        month += 1
        if month == 13:
            year, month = year + 1, 1
    return months


def compute(
    ledger: dict[str, Any], rules: list[Rule], account_ids: dict[str, int], seed: int
) -> dict[str, Any]:
    """The oracle document of `expected/cashflow_monthly.json` (see demo/README.md)."""
    # SPEC 5.10: the household scope is every account with track_cashflow (current, savings and
    # credit card by default); the ledger-only current and savings accounts belong to it too.
    household = {a["id"] for a in ledger["accounts"] if a["track_cashflow"] is True}
    by_type = {a["id"] for a in ledger["accounts"] if a["type"] in TRACK_TYPES}
    if household != by_type:
        raise ValueError(f"household accounts differ from the tracked types: {sorted(household)}")
    movements = sorted(
        (
            m
            for m in ledger["movements"]
            if m["account_id"] in household
            and m["instrument_id"] is None
            and m["type"] in CATEGORIZABLE_TYPES
        ),
        key=lambda m: (m["trade_date"], m["id"]),
    )
    income: dict[str, Decimal] = defaultdict(lambda: Decimal(0))
    expense: dict[str, Decimal] = defaultdict(lambda: Decimal(0))
    income_by: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    expense_by: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    assignments: dict[str, str | None] = {}
    for movement in movements:
        if movement["currency"] != "EUR":
            raise ValueError("the household book is in EUR")
        month = movement["trade_date"][:7]
        amount = Decimal(movement["amount"])
        category = categorize(movement, rules)
        assignments[str(movement["id"])] = category
        if category is None:
            if amount > 0:
                income[month] += amount
                income_by[month][UNCATEGORIZED] += amount
            elif amount < 0:
                expense[month] += -amount
                expense_by[month][UNCATEGORIZED] += -amount
            continue
        kind = CATEGORY_KINDS[category]
        if kind == "internal":
            continue
        if kind == "income":
            income[month] += amount
            _add_with_parent(income_by[month], category, amount)
        else:
            expense[month] += -amount
            _add_with_parent(expense_by[month], category, -amount)

    months_out = []
    period = ledger["period"]
    for month in _months(date.fromisoformat(period["start"]), date.fromisoformat(period["end"])):
        inc = income[month]
        exp = expense[month]
        saving = inc - exp
        by_exp = expense_by[month]
        by_inc = income_by[month]
        # Every movement lands once in a leaf (plus its parent); the totals are their sums.
        leaves = [c for c, k in CATEGORY_KINDS.items() if k == "expense"]
        if sum((by_exp[c] for c in leaves), Decimal(0)) + by_exp[UNCATEGORIZED] != exp:
            raise ValueError(f"expense by category does not add up in {month}")
        incomes = [c for c, k in CATEGORY_KINDS.items() if k == "income"]
        if sum((by_inc[c] for c in incomes), Decimal(0)) + by_inc[UNCATEGORIZED] != inc:
            raise ValueError(f"income by category does not add up in {month}")
        with localcontext() as ctx:
            ctx.prec = 50
            if inc > 0:
                rate = (saving / inc).quantize(RATE, rounding=ROUND_HALF_EVEN)
                rate_pct = (saving * 100 / inc).quantize(CENT, rounding=ROUND_HALF_EVEN)
                rate_text: str | None = format(rate, "f")
                pct_text: str | None = format(rate_pct, "f")
            else:
                rate_text = None
                pct_text = None
        months_out.append(
            {
                "month": month,
                "income": _cents(inc),
                "expense": _cents(exp),
                "savings": _cents(saving),
                "savings_rate": rate_text,
                "savings_rate_pct": pct_text,
                "income_by_category": {k: _cents(by_inc.get(k, Decimal(0))) for k in income_keys()},
                "expense_by_category": {
                    k: _cents(by_exp.get(k, Decimal(0))) for k in expense_keys()
                },
            }
        )
    return {
        "schema": 1,
        "description": "Invented demo oracle: monthly income, expenses and savings (SPEC 5.10)",
        "seed": seed,
        "base_currency": "EUR",
        "scope": "household",
        "accounts": sorted(household),
        "rules": len(rules),
        "uncategorized_key": UNCATEGORIZED,
        "months": months_out,
        "assignments": dict(sorted(assignments.items(), key=lambda kv: int(kv[0]))),
    }


def _add_with_parent(bucket: dict[str, Decimal], category: str, value: Decimal) -> None:
    """A leaf adds to its own key and to its first-level parent; a direct assignment adds once."""
    bucket[category] += value
    parent = _parent_of(category)
    if parent is not None:
        bucket[parent] += value
