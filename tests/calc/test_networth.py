"""Debt allocation and net worth (SPEC 5.13.6, 5.12; row 8c of 13, criteria 6 and 10). Invented
assets and loans; the figures are the hand example of SPEC 5.13.6, repeated in the comments."""

from __future__ import annotations

import itertools
from datetime import date
from decimal import Decimal as D
from typing import Any, Literal

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.core.calc import Calculator
from app.core.calc.assets import AssetInfo
from app.core.calc.model import LoanError
from app.core.calc.networth import (
    LoanAssetShare,
    allocate_debt,
    asset_positions,
    holder_net_worth,
    net_worth,
)
from app.core.calc.reports import value_by_group
from app.core.calc.series import MappingFxSeries
from app.core.types import MovementType, Scope, ScopeKind
from tests.calc.helpers import LedgerBuilder

PROPERTY = settings(max_examples=1000, deadline=None, suppress_health_check=[HealthCheck.too_slow])
ON = date(2025, 6, 30)
FX = MappingFxSeries("EUR", {"USD": [(date(2025, 1, 1), D("1.25"))]})  # 1 EUR = 1,25 USD
H, G, K = 1, 2, 3  # home, garage, car
M, R, CAR, PERSONAL = 10, 11, 12, 13  # mortgage, refurbishment, car loan, personal loan


def info(aid: int, asset_class: str, currency: str = "EUR", **kw: Any) -> AssetInfo:
    return AssetInfo(
        id=aid,
        asset_class=asset_class,  # type: ignore[arg-type]
        currency=currency,
        acquired_on=date(2020, 1, 1),
        acquisition_price=None,
        sold_on=None,
        model="none",
        series_id=None,
        table_key=None,
        use_start_on=None,
        reference_price=None,
        annual_rate=None,
        shares=kw.get("shares", {}),
    )


ASSETS = {
    H: (info(H, "real_estate"), D("270000.00")),
    G: (info(G, "real_estate"), D("30000.00")),
    K: (info(K, "vehicle"), D("14100.00")),
}
DEBTS = {
    M: ("EUR", D("180000.00")),
    R: ("EUR", D("20000.00")),
    CAR: ("EUR", D("15000.00")),
    PERSONAL: ("EUR", D("3000.00")),
}
BY_VALUE = [
    LoanAssetShare(M, H, None),
    LoanAssetShare(M, G, None),
    LoanAssetShare(R, H, None),
    LoanAssetShare(CAR, K, None),
]


def test_example_allocation_and_net_worth() -> None:
    """V_household 50 000,00; M (180 000,00) on H and G by value: w_H = 270 / 300 = 0,9 →
    162 000,00 to H and 18 000,00 to G. PN = 50 000 + 270 000 + 30 000 + 14 100 − 180 000 −
    20 000 − 15 000 − 3 000 = 146 100,00. H: equity 88 000,00, LTV 182 000 / 270 000 = 67,41 %;
    G: 12 000,00, 60,00 %; K: −900,00, LTV 15 000 / 14 100 = 1,063829… → 106,38 %, over value."""
    values = {aid: v for aid, (_, v) in ASSETS.items()}
    assert allocate_debt(D("180000.00"), BY_VALUE[:2], values) == {
        H: D("162000.00"),
        G: D("18000.00"),
    }
    point = net_worth(ON, D("50000.00"), ASSETS, DEBTS, "EUR", FX)
    assert point.net == D("146100.00")
    assert point.debts == D("218000.00")
    assert point.assets_by_class == {
        "real_estate": D("300000.00"),
        "vehicle": D("14100.00"),
        "other": D(0),
    }
    positions = {p.asset_id: p for p in asset_positions(ON, ASSETS, DEBTS, "EUR", FX, BY_VALUE)}
    assert (positions[H].debt_base, positions[H].equity_base, positions[H].ltv) == (
        D("182000.00"),
        D("88000.00"),
        D("67.41"),
    )
    assert (positions[G].equity_base, positions[G].ltv, positions[G].over_value) == (
        D("12000.00"),
        D("60.00"),
        False,
    )
    assert (positions[K].equity_base, positions[K].ltv, positions[K].over_value) == (
        D("-900.00"),
        D("106.38"),
        True,
    )


def test_example_fixed_shares() -> None:
    """M in 70/30: 126 000,00 to H and 54 000,00 to G (G: equity −24 000,00, LTV 180,00 %);
    PN does not change."""
    fixed = [LoanAssetShare(M, H, D(70)), LoanAssetShare(M, G, D(30)), *BY_VALUE[2:]]
    positions = {p.asset_id: p for p in asset_positions(ON, ASSETS, DEBTS, "EUR", FX, fixed)}
    assert positions[H].debt_base == D("126000.00") + D("20000.00")
    assert (positions[G].debt_base, positions[G].equity_base, positions[G].ltv) == (
        D("54000.00"),
        D("-24000.00"),
        D("180.00"),
    )
    assert positions[G].over_value
    assert net_worth(ON, D("50000.00"), ASSETS, DEBTS, "EUR", FX).net == D("146100.00")


def test_allocation_rules() -> None:
    with pytest.raises(LoanError) as err:
        allocate_debt(D(100), [LoanAssetShare(M, H, D(70)), LoanAssetShare(M, G, None)], {})
    assert err.value.code == "E_LOAN_ASSET_SHARES"
    with pytest.raises(LoanError):
        allocate_debt(D(100), [LoanAssetShare(M, H, D(70)), LoanAssetShare(M, G, D(20))], {})
    # Σ V = 0: equal parts, the last asset by id gets the rest
    zero = [LoanAssetShare(M, a, None) for a in (3, 1, 2)]
    assert allocate_debt(D("100.00"), zero, {}) == {1: D("33.33"), 2: D("33.33"), 3: D("33.34")}
    assert allocate_debt(D("100.00"), [], {}) == {}


def test_net_worth_converts_currencies() -> None:
    """At 1,25 USD per EUR (0,8 EUR per USD) a USD asset of 1 000,00 counts 800,00 and a USD loan
    of 100,00, 80,00."""
    point = net_worth(
        ON, D(0), {1: (info(1, "other", "USD"), D("1000.00"))}, {2: ("USD", D("100.00"))}, "EUR", FX
    )
    assert (point.assets_by_class["other"], point.debts, point.net) == (
        D("800.00"),
        D("80.00"),
        D("720.00"),
    )


def test_value_by_group_with_assets_and_debts() -> None:
    """SPEC 5.12 with the example of 5.13.6: financial groups 50 000,00, asset_real_estate
    300 000,00, asset_vehicle 14 100,00, debt −218 000,00; total 146 100,00. Without assets
    nor loans the groups are those of 0.1.0.dev5."""
    book = LedgerBuilder()
    book.account(1)
    book.move(1, MovementType.CONTRIBUTION, "2025-01-02", "50000.00")
    calc = Calculator(book.build())
    financial = calc.value(Scope(ScopeKind.HOUSEHOLD), ON)
    point = net_worth(ON, financial, ASSETS, DEBTS, "EUR", FX)
    groupings: tuple[Literal["kind", "asset_class"], ...] = ("kind", "asset_class")
    for group in groupings:
        groups = value_by_group(calc, ON, group, wealth=point)
        assert groups == {
            "cash": D("50000.00"),
            "asset_real_estate": D("300000.00"),
            "asset_vehicle": D("14100.00"),
            "debt": D("-218000.00"),
        }
        assert sum(groups.values(), D(0)) == point.net == D("146100.00")
        empty = net_worth(ON, financial, {}, {}, "EUR", FX)
        assert value_by_group(calc, ON, group, wealth=empty) == value_by_group(calc, ON, group)


# ---------------------------------------------------------------- criterion 6: properties

CENTS = st.integers(0, 100_000_000).map(lambda n: D(n) / 100)


@PROPERTY
@given(
    debt=CENTS,
    values=st.lists(CENTS, min_size=1, max_size=6),
    fixed=st.booleans(),
    cuts=st.lists(st.integers(1, 999_999), max_size=5),
)
def test_allocation_adds_up_exactly(debt: D, values: list[D], fixed: bool, cuts: list[int]) -> None:
    ids = list(range(1, len(values) + 1))
    if fixed:
        points = sorted(set(cuts))[: len(ids) - 1]
        if len(points) != len(ids) - 1:
            return
        bounds = [0, *points, 1_000_000]
        shares = [D(b - a) / 10_000 for a, b in itertools.pairwise(bounds)]
        rows = [LoanAssetShare(1, a, s) for a, s in zip(ids, shares, strict=True)]
    else:
        rows = [LoanAssetShare(1, a, None) for a in ids]
    out = allocate_debt(debt, rows, dict(zip(ids, values, strict=True)))
    assert sum(out.values(), D(0)) == debt
    assert set(out) == set(ids)


@PROPERTY
@given(
    financial=st.integers(-1_000_000, 10_000_000).map(lambda n: D(n) / 100),
    assets=st.lists(
        st.tuples(st.sampled_from(["real_estate", "vehicle", "other"]), CENTS, st.integers(0, 100)),
        max_size=5,
    ),
    loans=st.lists(st.tuples(CENTS, st.integers(0, 100)), max_size=5),
    split=st.integers(0, 100),
)
def test_net_worth_identity_and_holders(
    financial: D,
    assets: list[tuple[str, D, int]],
    loans: list[tuple[D, int]],
    split: int,
) -> None:
    """PN = V_household + Σ V_a − Σ D_l; with two holders whose shares add up to 100 % in
    everything, Σ by holders = household."""
    asset_values = {
        n: (
            info(
                n, cls, shares={1: D(p), 2: D(100 - p)} if 0 < p < 100 else {1 + p // 100: D(100)}
            ),
            v,
        )
        for n, (cls, v, p) in enumerate(assets, 1)
    }
    debts = {n: ("EUR", v) for n, (v, _) in enumerate(loans, 1)}
    holders = {
        n: ({1: D(p), 2: D(100 - p)} if 0 < p < 100 else {1 + p // 100: D(100)})
        for n, (_, p) in enumerate(loans, 1)
    }
    point = net_worth(ON, financial, asset_values, debts, "EUR", FX)
    expected = financial + sum((v for _, v, _ in assets), D(0)) - sum((v for v, _ in loans), D(0))
    assert point.net == expected
    one = financial * D(split) / 100
    parts = [
        holder_net_worth(ON, h, f, asset_values, debts, holders, "EUR", FX)
        for h, f in ((1, one), (2, financial - one))
    ]
    assert sum(parts, D(0)) == point.net
