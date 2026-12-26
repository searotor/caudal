"""Phase 4b demo checks (SPEC 13, phase 4b, criteria 2, 4, 5 and 10; SPEC 5.10 and decision 28).

The generator runs once per module (seed 42). Nothing here imports app/: the monthly oracle and the
rule engine are demo/cashflow.py, loaded by path like demo/reference.py in test_reference.py.
"""

from __future__ import annotations

import csv
import importlib.util
import json
import subprocess
import sys
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st

REPO = Path(__file__).resolve().parents[2]
DEMO = REPO / "demo"
GENERATOR = DEMO / "generate.py"
CASHFLOW = DEMO / "cashflow.py"
RULES = DEMO / "rules.yaml"
CARD_STATEMENT = "tarjeta_credito_extracto.csv"


def _load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses look the module up by name
    spec.loader.exec_module(module)
    return module


cashflow = _load("demo_cashflow", CASHFLOW)


@pytest.fixture(scope="module")
def out(tmp_path_factory: pytest.TempPathFactory) -> Path:
    target = tmp_path_factory.mktemp("cashflow")
    subprocess.run(  # noqa: S603 - trusted: this interpreter and the repository's own script
        [sys.executable, str(GENERATOR), "--out", str(target), "--seed", "42"],
        check=True,
        capture_output=True,
    )
    return target


def _json(out: Path, *parts: str) -> Any:
    return json.loads(out.joinpath(*parts).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def ledger(out: Path) -> dict[str, Any]:
    return _json(out, "ledger", "demo-ledger.json")


@pytest.fixture(scope="module")
def oracle(out: Path) -> dict[str, Any]:
    return _json(out, "expected", "cashflow_monthly.json")


@pytest.fixture(scope="module")
def account_ids(ledger: dict[str, Any]) -> dict[str, int]:
    """Demo codes -> ledger ids, from the account names (the names are the demo's own)."""
    by_name = {acc["name"]: acc["id"] for acc in ledger["accounts"]}
    return {
        "CC01": by_name["Cuenta corriente conjunta"],
        "AH01": by_name["Cuenta ahorro privativa"],
        "TC01": by_name["Tarjeta de crédito"],
    }


# ---------------------------------------------------------------- the rules file


def test_rules_file_is_strict_and_uses_spec_category_codes(account_ids: dict[str, int]) -> None:
    raw = yaml.safe_load(RULES.read_text(encoding="utf-8"))
    assert raw["schema"] == 1
    rules = cashflow.load_rules(raw["rules"], account_ids)
    assert 1 <= len(rules) <= cashflow.MAX_RULES
    used = {rule.category for rule in rules}
    # The concepts of SPEC 5.10 (salary, rent, groceries, fund charge, fee, interest) and the card.
    assert {
        "income.salary",
        "expense.housing.rent_mortgage",
        "expense.food.groceries",
        "internal.own_assets",
        "expense.bank_fees",
        "income.interest",
        "expense.leisure.subscriptions",
        "expense.food.restaurants",
        "expense.transport.fuel",
        "expense.shopping",
        "expense.health",
    } <= used
    assert all(rule.category in cashflow.CATEGORY_KINDS for rule in rules)


@pytest.mark.parametrize(
    "bad",
    [
        {"priority": 1, "field": "description", "op": "matches", "value": "x", "sign": "any"},
        {"priority": 0, "field": "description", "op": "equals", "value": "x", "sign": "any"},
        {"priority": 1, "field": "amount", "op": "equals", "value": "x", "sign": "any"},
        {"priority": 1, "field": "description", "op": "equals", "value": "", "sign": "any"},
        {"priority": 1, "field": "description", "op": "equals", "value": "x" * 101, "sign": "any"},
        {"priority": 1, "field": "description", "op": "equals", "value": "x", "sign": "either"},
    ],
)
def test_invalid_rules_are_rejected(bad: dict[str, Any], account_ids: dict[str, int]) -> None:
    item = {"account": None, "category": "expense.other", **bad}
    with pytest.raises(ValueError):
        cashflow.load_rules([item], account_ids)


def test_too_many_rules_are_rejected(account_ids: dict[str, int]) -> None:
    item = {
        "priority": 1,
        "field": "description",
        "op": "equals",
        "value": "x",
        "sign": "any",
        "account": None,
        "category": "expense.other",
    }
    with pytest.raises(ValueError):
        cashflow.load_rules([item] * (cashflow.MAX_RULES + 1), account_ids)


def _rule(**kw: Any) -> dict[str, Any]:
    base = {
        "priority": 10,
        "field": "description",
        "op": "contains",
        "value": "x",
        "sign": "any",
        "account": None,
        "category": "expense.other",
    }
    base.update(kw)
    return base


def _mv(**kw: Any) -> dict[str, Any]:
    base = {
        "id": 1,
        "account_id": 1,
        "instrument_id": None,
        "type": "withdrawal",
        "trade_date": "2025-03-10",
        "amount": "-10.0000",
        "currency": "EUR",
        "description": "",
        "counterparty": None,
    }
    base.update(kw)
    return base


def test_rules_are_literal_and_follow_priority_then_file_order() -> None:
    rules = cashflow.load_rules(
        [
            _rule(value="a.b", category="expense.other", priority=5),  # dot is literal
            _rule(value="nomina", category="income.salary", priority=20),
            _rule(value="nomina", category="income.other", priority=20),  # tie: file order
            _rule(value="cuota", category="expense.health", sign="positive", priority=30),
        ],
        {},
    )
    assert cashflow.categorize(_mv(description="XAB"), rules) is None  # no regex
    assert cashflow.categorize(_mv(description="a.b c"), rules) == "expense.other"
    assert cashflow.categorize(_mv(description="NÓMINA"), rules) is None  # accents count
    assert cashflow.categorize(_mv(description="  NOMINA   mar "), rules) == "income.salary"
    assert cashflow.categorize(_mv(description="cuota", amount="-1"), rules) is None  # sign
    assert cashflow.categorize(_mv(description="cuota", amount="1"), rules) == "expense.health"


def test_account_restriction_applies_to_the_rule_only(account_ids: dict[str, int]) -> None:
    rules = cashflow.load_rules(
        [_rule(value="x", account="TC01", category="expense.other")], account_ids
    )
    assert cashflow.categorize(_mv(description="x", account_id=account_ids["TC01"]), rules)
    assert cashflow.categorize(_mv(description="x", account_id=account_ids["CC01"]), rules) is None


@given(st.text(max_size=120))
def test_normalization_is_idempotent(text: str) -> None:
    once = cashflow.normalize(text)
    assert cashflow.normalize(once) == once


# ---------------------------------------------------------------- SPEC 5.10 worked example


def _spec_example() -> dict[str, Any]:
    """SPEC 5.10 example (March 2025), invented texts: C current, A savings, F fund (no cash)."""
    accounts = [
        {"id": 1, "type": "current", "track_cashflow": True},
        {"id": 2, "type": "savings", "track_cashflow": True},
        {"id": 3, "type": "fund_account", "track_cashflow": False},
    ]
    rows = [
        _mv(id=1, type="contribution", amount="2500.0000", description="ACME PAYROLL MAR"),
        _mv(id=2, description="RENT FLAT 3B", amount="-800.0000"),
        _mv(id=3, description="QZ MARKET 0412", amount="-320.5000"),
        _mv(id=4, type="contribution", description="QZ MARKET REFUND", amount="20.5000"),
        _mv(id=5, description="TRANSFER TO FUND", amount="-300.0000"),
        _mv(id=6, account_id=3, type="buy", instrument_id=1, amount="-300.0000"),
        _mv(id=7, type="transfer_out", amount="-1000.0000"),
        _mv(id=8, account_id=2, type="transfer_in", amount="1000.0000"),
        _mv(id=9, type="fee", description="BANK FEE", amount="-5.0000"),
        _mv(id=10, account_id=2, type="interest", description="INTEREST MAR", amount="1.2000"),
        _mv(id=11, description="ATM 1234", amount="-150.0000"),
    ]
    return {
        "accounts": accounts,
        "movements": rows,
        "period": {"start": "2025-03-01", "end": "2025-03-31"},
    }


SPEC_RULES = [
    _rule(priority=10, value="acme payroll", category="income.salary"),
    _rule(priority=20, value="rent ", op="starts_with", category="expense.housing.rent_mortgage"),
    _rule(priority=30, value="qz market", category="expense.food.groceries"),
    _rule(priority=40, value="to fund", category="internal.own_assets"),
    _rule(priority=50, value="bank fee", category="expense.bank_fees"),
    _rule(priority=60, value="interest", category="income.interest"),
]


def test_spec_5_10_example_gives_the_hand_computed_figures() -> None:
    rules = cashflow.load_rules(SPEC_RULES, {})
    result = cashflow.compute(_spec_example(), rules, {}, seed=0)
    (march,) = result["months"]
    assert march["income"] == "2501.20"
    assert march["expense"] == "1255.00"
    assert march["savings"] == "1246.20"
    assert march["savings_rate_pct"] == "49.82"
    by_expense = march["expense_by_category"]
    assert by_expense["expense.housing"] == "800.00"
    assert by_expense["expense.housing.rent_mortgage"] == "800.00"
    assert by_expense["expense.food"] == "300.00"
    assert by_expense["expense.food.groceries"] == "300.00"  # the refund reduces the category
    assert by_expense["expense.bank_fees"] == "5.00"
    assert by_expense["uncategorized"] == "150.00"
    assert march["income_by_category"]["income.salary"] == "2500.00"
    assert march["income_by_category"]["income.interest"] == "1.20"
    # Transfers, the instrument purchase and the internal charge are not in the assignments.
    assert result["assignments"] == {
        "1": "income.salary",
        "2": "expense.housing.rent_mortgage",
        "3": "expense.food.groceries",
        "4": "expense.food.groceries",
        "5": "internal.own_assets",
        "9": "expense.bank_fees",
        "10": "income.interest",
        "11": None,
    }


def test_internal_and_transfers_never_change_income_or_expense() -> None:
    base = cashflow.compute(_spec_example(), cashflow.load_rules(SPEC_RULES, {}), {}, seed=0)
    changed = _spec_example()
    for row in changed["movements"]:
        if row["id"] == 5:  # internal.own_assets, as an unpaired charge
            row["amount"] = "-99999.0000"
    other = cashflow.compute(changed, cashflow.load_rules(SPEC_RULES, {}), {}, seed=0)
    assert other["months"][0]["income"] == base["months"][0]["income"]
    assert other["months"][0]["expense"] == base["months"][0]["expense"]


def test_a_month_without_income_has_no_rate() -> None:
    result = cashflow.compute(
        {
            "accounts": [{"id": 1, "type": "current", "track_cashflow": True}],
            "movements": [_mv(description="RENT X", amount="-5.0000")],
            "period": {"start": "2025-03-01", "end": "2025-03-31"},
        },
        cashflow.load_rules([], {}),
        {},
        seed=0,
    )
    assert result["months"][0]["savings_rate"] is None
    assert result["months"][0]["savings_rate_pct"] is None


def test_currency_other_than_base_is_refused() -> None:
    ledger = _spec_example()
    ledger["movements"][0]["currency"] = "USD"
    with pytest.raises(ValueError, match="EUR"):
        cashflow.compute(ledger, cashflow.load_rules(SPEC_RULES, {}), {}, seed=0)


# ---------------------------------------------------------------- the demo book


def test_oracle_has_one_entry_per_month_and_the_documented_keys(oracle: dict[str, Any]) -> None:
    assert oracle["schema"] == 1
    assert oracle["base_currency"] == "EUR"
    assert oracle["scope"] == "household"
    months = [m["month"] for m in oracle["months"]]
    assert months[0] == "2021-01"
    assert months[-1] == "2025-12"
    assert len(months) == 60
    assert months == sorted(set(months))
    expected_keys = {
        "month",
        "income",
        "expense",
        "savings",
        "savings_rate",
        "savings_rate_pct",
        "income_by_category",
        "expense_by_category",
    }
    assert all(set(m) == expected_keys for m in oracle["months"])


def test_monthly_identities_hold_to_the_cent(oracle: dict[str, Any]) -> None:
    for entry in oracle["months"]:
        income = Decimal(entry["income"])
        expense = Decimal(entry["expense"])
        assert income - expense == Decimal(entry["savings"]), entry["month"]
        expense_map = entry["expense_by_category"]
        leaves = [k for k in cashflow.CATEGORY_KINDS if cashflow.CATEGORY_KINDS[k] == "expense"]
        leaves_sum = sum(Decimal(expense_map[k]) for k in leaves)
        assert leaves_sum + Decimal(expense_map["uncategorized"]) == expense, entry["month"]
        for parent in cashflow.PARENTS:  # a parent is its children plus direct assignments
            children = [k for k in leaves if k.startswith(parent + ".")]
            assert Decimal(expense_map[parent]) >= sum(
                (Decimal(expense_map[k]) for k in children), Decimal(0)
            ), (entry["month"], parent)
        if income > 0:
            assert entry["savings_rate"] is not None
            ratio = Decimal(entry["savings"]) / income
            assert abs(ratio - Decimal(entry["savings_rate"])) < Decimal("0.0000000001")
            assert entry["savings_rate_pct"] == str(
                (Decimal(entry["savings"]) * 100 / income).quantize(Decimal("0.01"))
            )
        else:
            assert entry["savings_rate"] is None
            assert entry["savings_rate_pct"] is None


def test_oracle_is_reproduced_from_the_ledger_and_the_rules(
    out: Path, ledger: dict[str, Any], account_ids: dict[str, int], oracle: dict[str, Any]
) -> None:
    """The independent module, run again on the written ledger and rules, gives the same file."""
    rules = cashflow.load_rules(
        yaml.safe_load(RULES.read_text(encoding="utf-8"))["rules"], account_ids
    )
    again = cashflow.compute(ledger, rules, account_ids, seed=42)
    assert again == oracle


def test_every_household_movement_is_assigned_once(
    ledger: dict[str, Any], oracle: dict[str, Any]
) -> None:
    household = {acc["id"] for acc in ledger["accounts"] if acc["track_cashflow"]}
    categorizable = {
        str(m["id"])
        for m in ledger["movements"]
        if m["account_id"] in household
        and m["instrument_id"] is None
        and m["type"] in cashflow.CATEGORIZABLE_TYPES
    }
    assert set(oracle["assignments"]) == categorizable


def test_spec_5_10_concepts_are_in_the_demo(
    ledger: dict[str, Any], oracle: dict[str, Any], account_ids: dict[str, int]
) -> None:
    assign = oracle["assignments"]

    def find(account: str, text: str, **kw: Any) -> dict[str, Any]:
        matches = [
            m
            for m in ledger["movements"]
            if m["description"] == text
            and m["account_id"] == account_ids[account]
            and all(m[k] == v for k, v in kw.items())
        ]
        assert matches, (account, text)
        return matches[0]

    # 1 salary (income), 2 rent, 3 groceries, 4 groceries refund, 5 fund charge, 6 fee, 7 interest.
    assert assign[str(find("CC01", "Nomina mensual ficticia", type="contribution")["id"])] == (
        "income.salary"
    )
    assert assign[str(find("CC01", "Recibo alquiler piso demo")["id"])] == (
        "expense.housing.rent_mortgage"
    )
    purchase = find("CC01", "Compra QZ MARKET")
    refund = find("CC01", "Devolucion QZ MARKET", type="contribution")
    assert assign[str(purchase["id"])] == assign[str(refund["id"])] == "expense.food.groceries"
    assert Decimal(refund["amount"]) > 0 > Decimal(purchase["amount"])
    charge = find("CC01", "Cargo suscripcion fondo (compra sin traspaso)")
    assert charge["type"] == "withdrawal"
    assert charge["transfer_peer_id"] is None
    assert assign[str(charge["id"])] == "internal.own_assets"
    assert assign[str(find("CC01", "Comision de mantenimiento")["id"])] == "expense.bank_fees"
    assert assign[str(find("CC01", "Intereses cuenta corriente")["id"])] == "income.interest"
    assert assign[str(find("CC01", "Movimiento sin clasificar ficticio")["id"])] is None


def test_settlements_are_paired_transfers_and_never_count(
    ledger: dict[str, Any], oracle: dict[str, Any], account_ids: dict[str, int]
) -> None:
    rows = {m["id"]: m for m in ledger["movements"]}
    settlements = [
        m
        for m in ledger["movements"]
        if m["type"] == "transfer_out" and m["account_id"] == account_ids["CC01"]
        and m["description"] == "Liquidacion tarjeta de credito"
    ]  # fmt: skip
    assert len(settlements) == 59  # every month from 2021-01 to 2025-11; December 2025 is owed
    for leg in settlements:
        peer = rows[leg["transfer_peer_id"]]
        assert peer["account_id"] == account_ids["TC01"]
        assert peer["type"] == "transfer_in"
        assert peer["trade_date"] == leg["trade_date"]
        assert Decimal(peer["amount"]) == -Decimal(leg["amount"]) > 0
        assert str(leg["id"]) not in oracle["assignments"]
        assert str(peer["id"]) not in oracle["assignments"]


def test_card_purchases_refund_and_balance(
    out: Path, ledger: dict[str, Any], oracle: dict[str, Any], account_ids: dict[str, int]
) -> None:
    card = [m for m in ledger["movements"] if m["account_id"] == account_ids["TC01"]]
    purchases = [m for m in card if m["type"] == "withdrawal"]
    refunds = [m for m in card if m["type"] == "contribution"]
    assert purchases
    assert len(refunds) == 10  # one refund in June and in December of each year
    assert all(
        str(m["id"]) in oracle["assignments"]
        for m in card
        if m["type"] not in ("transfer_in", "adjustment")
    )
    assert all(oracle["assignments"][str(m["id"])] for m in refunds)  # the refund has a category
    unpaid = [m for m in card if m["type"] == "transfer_in"]
    assert len(unpaid) == 59
    with (out / CARD_STATEMENT).open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    balances = [Decimal(r["Saldo"]) for r in rows]
    assert sum(b < 0 for b in balances) > len(balances) / 2  # negative most of the time
    # It starts owing 240.00; the first settlement (January 2021) pays that too, so only December
    # 2025 is still owed at the end.
    assert balances[-1] == Decimal("-159.29")


def test_card_statement_and_its_balance_agree_with_the_book(
    out: Path, ledger: dict[str, Any], account_ids: dict[str, int]
) -> None:
    with (out / CARD_STATEMENT).open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    # The statement lists every card movement but the opening balance (an adjustment, not a row).
    card = [
        m
        for m in ledger["movements"]
        if m["account_id"] == account_ids["TC01"] and m["type"] != "adjustment"
    ]
    assert len(rows) == len(card)
    running = Decimal("-240.00")  # the opening balance of the card statement
    for row, movement in zip(
        rows, sorted(card, key=lambda m: (m["trade_date"], m["id"])), strict=True
    ):
        running += Decimal(movement["amount"])
        assert Decimal(row["Importe"]) == Decimal(movement["amount"]).quantize(Decimal("0.01"))
        assert Decimal(row["Saldo"]) == running.quantize(Decimal("0.01"))


def test_the_credit_card_counts_as_liquidity_like_every_tracked_account(
    ledger: dict[str, Any], account_ids: dict[str, int]
) -> None:
    """Decision 28 / SPEC 4.2: ``counts_as_liquidity`` is 1 for current, savings and credit card."""
    accounts = {a["id"]: a for a in ledger["accounts"]}
    card = accounts[account_ids["TC01"]]
    assert card["type"] == "credit_card"
    assert card["track_cashflow"] is True
    assert card["counts_as_liquidity"] is True
    for a in ledger["accounts"]:
        if a["type"] in {"current", "savings", "credit_card"}:
            assert a["counts_as_liquidity"] is True, a["name"]
