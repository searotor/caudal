"""Checks of the invented households (demo/households.py, stage 3 E3-B).

The generator is loaded by path, as the other demo modules are, and never imports app/. Every
name and amount is fictitious.
"""

from __future__ import annotations

import calendar
import importlib.util
import sys
import time
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from types import ModuleType

import pytest

REPO = Path(__file__).resolve().parents[2]
HOUSEHOLDS = REPO / "demo" / "households.py"
INVENTED_MARKERS = ("Demo", "Ficticio", "Inventada", "Ejemplo", "Muestra")
CENT = Decimal("0.01")


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("households", HOUSEHOLDS)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["households"] = module  # dataclasses look the module up by name
    spec.loader.exec_module(module)
    return module


hh = _load()
Household = hh.Household


def _month(d: date) -> tuple[int, int]:
    return d.year, d.month


def _history_months(house: Household) -> list[tuple[int, int]]:
    """(year, month) of every month of the history, oldest first."""
    last = house.as_of.year * 12 + house.as_of.month - 1
    out = []
    for back in range(house.months - 1, -1, -1):
        year, month0 = divmod(last - back, 12)
        out.append((year, month0 + 1))
    return out


def test_same_seed_gives_the_same_data_and_other_seeds_differ() -> None:
    first = hh.household(7, 8)
    assert first == hh.household(7, 8)
    assert hh.household(8, 8) != first
    assert hh.sample(12, 42) == hh.sample(12, 42)


def test_true_recurring_charges_are_in_the_movements_in_their_month_and_amount() -> None:
    for months in hh.MONTH_CHOICES:
        for seed in range(1, 6):
            house = hh.household(
                seed, months, income="salary12", accounts=1, specials=False, rent=False
            )
            assert 3 <= len(house.recurring) <= 8
            names = {r.counterparty for r in house.recurring}
            assert hh.VARIABLE_BILL[0] in names
            assert hh.PRICE_RISE[0] in names
            for bill in house.recurring:
                for charge in bill.charges:
                    # Each true charge is one of the movements, with the same month and amount.
                    assert charge in house.movements
                    assert charge.counterparty == bill.counterparty
                    assert charge.kind == "recurring"
                    # The fixed day moves up to 3 days, clamped to the last day of the month.
                    last = calendar.monthrange(charge.trade_date.year, charge.trade_date.month)[1]
                    assert (
                        abs(charge.trade_date.day - bill.day) <= 3 or charge.trade_date.day == last
                    )
                months_seen = [_month(c.trade_date) for c in bill.charges]
                assert len(months_seen) == len(set(months_seen))
                gaps = {
                    (b.trade_date.year - a.trade_date.year) * 12
                    + b.trade_date.month
                    - a.trade_date.month
                    for a, b in zip(bill.charges, bill.charges[1:], strict=False)
                }
                if bill.periodicity == "monthly":
                    assert gaps <= {1}
                elif bill.periodicity == "quarterly":
                    assert gaps <= {3}
                else:
                    assert gaps <= {12}


def test_monthly_price_rise_and_variable_bill_behave_as_described() -> None:
    house = hh.household(3, 30, income="pension", accounts=1, specials=False)
    by_name = {r.counterparty: r for r in house.recurring}
    rise = by_name[hh.PRICE_RISE[0]]
    assert rise.price_rise
    amounts = [-c.amount for c in rise.charges]
    assert amounts[0] < amounts[-1]
    assert len(set(amounts)) == 2  # one rise, so exactly two prices
    variable = by_name[hh.VARIABLE_BILL[0]]
    assert variable.variable
    assert len({c.amount for c in variable.charges}) > 1


def test_amounts_have_two_decimals_and_no_movement_is_in_the_future() -> None:
    for house in hh.sample(60, 42):
        for m in house.movements:
            assert isinstance(m.amount, Decimal)
            assert m.amount.as_tuple().exponent == -2
            assert m.amount == m.amount.quantize(CENT)
            assert m.trade_date <= house.as_of
        for m in house.specials + house.extraordinary:
            assert m in house.movements


def test_counterparties_are_clearly_invented() -> None:
    names: set[str] = set()
    for house in hh.sample(40, 42):
        names |= {m.counterparty for m in house.movements}
    assert names
    for name in names:
        assert any(marker in name for marker in INVENTED_MARKERS), name
    assert names <= hh.COUNTERPARTIES


def test_rent_is_fixed_and_comes_in_the_first_five_days() -> None:
    house = hh.household(4, 14, rent=True)
    [rent] = [r for r in house.recurring if r.counterparty == hh.RENT[0]]
    assert [_month(c.trade_date) for c in rent.charges] == _history_months(house)
    assert all(1 <= c.trade_date.day <= 5 for c in rent.charges)
    assert len({c.amount for c in rent.charges}) == 1
    assert Decimal(400) <= -rent.charges[0].amount <= Decimal(1100)
    assert set(rent.charges) <= set(house.movements)
    without = hh.household(4, 14, rent=False)
    assert hh.RENT[0] not in {m.counterparty for m in without.movements}


def test_two_thirds_of_the_households_have_a_rent() -> None:
    names = [{r.counterparty for r in h.recurring} for h in hh.sample(300, 42)]
    assert 170 <= sum(hh.RENT[0] in found for found in names) <= 230  # 200, give or take 30


def test_each_household_has_its_level_of_purchases() -> None:
    levels = set()
    for house in hh.sample(50, 42):
        level = house.purchases_a_month
        levels.add(level)
        assert 20 <= level <= 120
        for month in _history_months(house):
            made = sum(
                1 for m in house.movements if m.kind == "purchase" and _month(m.trade_date) == month
            )
            # 25 per cent up or down, and half a purchase for the rounding
            assert abs(made - level) <= level * Decimal("0.25") + Decimal("0.5")
    assert max(levels) - min(levels) > 50


def test_purchases_and_extraordinary_and_special_months_follow_their_ranges() -> None:
    for seed in range(1, 6):
        house = hh.household(seed, 14, specials=True, income="salary14_separate")
        assert house.categories == hh.CATEGORIES
        assert len(house.categories) == 6
        for month in _history_months(house):
            purchases = [
                m for m in house.movements if m.kind == "purchase" and _month(m.trade_date) == month
            ]
            assert purchases
            assert {m.category for m in purchases} <= set(hh.CATEGORIES)
        for extra in house.extraordinary:
            assert Decimal(200) <= -extra.amount <= Decimal(3000)
        assert house.special_months == (8, 12)
        expected_specials = [m for m in _history_months(house) if m[1] in (8, 12)]
        assert [_month(s.trade_date) for s in house.specials] == expected_specials


def test_second_account_stops_ten_days_before_today_when_stale() -> None:
    as_of = date(2025, 12, 31)
    cutoff = as_of - timedelta(days=10)
    house = hh.household(11, 8, accounts=2, stale=True, as_of=as_of, income="self_employed")
    assert [a.id for a in house.accounts] == [1, 2]
    assert house.accounts[1].last_date == cutoff
    assert all(m.trade_date <= cutoff for m in house.movements if m.account == 2)
    assert any(m.account == 1 and m.trade_date > cutoff for m in house.movements)


def test_no_stale_second_account_keeps_data_until_today() -> None:
    house = hh.household(12, 4, accounts=2, stale=False, as_of=date(2025, 12, 31))
    assert max(m.trade_date for m in house.movements if m.account == 2) > date(2025, 12, 21)


def test_bad_options_are_rejected() -> None:
    with pytest.raises(ValueError, match="months"):
        hh.household(1, 3)
    with pytest.raises(ValueError, match="unknown options"):
        hh.household(1, 2, color="red")
    with pytest.raises(ValueError, match="unknown income"):
        hh.household(1, 2, income="lottery")
    with pytest.raises(ValueError, match="stale needs two accounts"):
        hh.household(1, 2, accounts=1, stale=True)


def test_price_rounding_helper_matches_a_hand_case() -> None:
    # 999 cents raised 5 %: 999 * 1.05 = 1048.95, which rounds to 1049 (ROUND_HALF_EVEN, cents).
    assert hh._scale(999, 105) == 1049
    # 1000 cents raised 5 %: exact, 1050 cents.
    assert hh._scale(1000, 105) == 1050


def test_sample_of_300_covers_every_combination_in_under_20_seconds() -> None:
    started = time.perf_counter()
    households = hh.sample(300, 42)
    elapsed = time.perf_counter() - started
    assert elapsed < 20
    assert len(households) == 300
    combos = {(h.months, h.income) for h in households}
    assert combos == {(m, i) for m in hh.MONTH_CHOICES for i in hh.INCOME_CHOICES}
