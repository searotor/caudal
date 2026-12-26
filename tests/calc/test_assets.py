"""Value of an asset (SPEC 5.13.1; row 8c of 13, criterion 2). Invented assets and series; every
figure was computed by hand in SPEC 5.13.1 and is repeated in the comments."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal as D
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.core.calc.assets import (
    AssetInfo,
    DepreciationRow,
    ValuationRow,
    asset_value,
    depreciation_pct,
    series_cagr,
)
from app.core.calc.model import AssetError

PROPERTY = settings(max_examples=1000, deadline=None, suppress_health_check=[HealthCheck.too_slow])

# es_vehicle_age (SPEC 5.13.1, valid from 2026): k = 0 → 100; 1 → 84; … 12 → 10
VEHICLE = [
    DepreciationRow("es_vehicle_age", 2026, k, D(p))
    for k, p in enumerate([100, 84, 67, 56, 47, 39, 34, 28, 24, 19, 17, 13, 10])
]
SERIES = 5


class Points:
    """`IndexSeriesView` over invented points (the ones in review are left out, as in the view)."""

    def __init__(self, points: Mapping[int, Sequence[tuple[date, D]]]) -> None:
        self._points = {k: sorted(v) for k, v in points.items()}

    def last_on_or_before(self, series_id: int, d: date) -> tuple[date, D] | None:
        found = [p for p in self._points.get(series_id, []) if p[0] <= d]
        return found[-1] if found else None

    def points(self, series_id: int) -> Sequence[tuple[date, D]]:
        return self._points.get(series_id, [])


QUARTERLY = {
    SERIES: [
        (date(2024, 1, 1), D("150.0")),
        (date(2024, 4, 1), D("160.0")),
        (date(2024, 7, 1), D("170.0")),
        (date(2025, 1, 1), D("176.0")),
    ]
}


def asset(**kw: Any) -> AssetInfo:
    base: dict[str, Any] = {
        "id": 1,
        "asset_class": "real_estate",
        "currency": "EUR",
        "acquired_on": date(2024, 5, 10),
        "acquisition_price": D("250000.00"),
        "sold_on": None,
        "model": "index",
        "series_id": SERIES,
        "table_key": None,
        "use_start_on": None,
        "reference_price": None,
        "annual_rate": None,
        "shares": {},
    }
    base.update(kw)
    return AssetInfo(**base)


def value(
    a: AssetInfo,
    on: date,
    valuations: Sequence[ValuationRow] = (),
    points: Mapping[int, Sequence[tuple[date, D]]] = QUARTERLY,
) -> D:
    return asset_value(a, list(valuations), Points(points), VEHICLE, on).value


def test_index_model() -> None:
    """Home bought 2024-05-10 for 250 000,00: on 2024-06-30 I = 160 → 250 000,00; on 2024-08-01
    250 000 × 170 / 160 = 265 625,00; on 2025-03-01 250 000 × 176 / 160 = 275 000,00 (estimated,
    last data 2025-01-01). An appraisal of 270 000,00 on 2025-02-01 becomes the basis: on
    2025-03-01, 270 000 × 176 / 176 = 270 000,00. Without the point of 2024-04-01,
    I(2024-05-10) = 150 and 2025-03-01 gives 293 333,333… → 293 333,33."""
    home = asset()
    assert value(home, date(2024, 6, 30)) == D("250000.00")
    assert value(home, date(2024, 8, 1)) == D("265625.00")
    v = asset_value(home, [], Points(QUARTERLY), VEHICLE, date(2025, 3, 1))
    assert (v.value, v.estimated, v.basis, v.basis_on, v.data_on, v.warning) == (
        D("275000.00"),
        True,
        "acquisition",
        date(2024, 5, 10),
        date(2025, 1, 1),
        None,
    )
    appraisal = [ValuationRow(date(2025, 2, 1), D("270000.00"), "appraisal")]
    assert value(home, date(2025, 3, 1), appraisal) == D("270000.00")
    without = {SERIES: [p for p in QUARTERLY[SERIES] if p[0] != date(2024, 4, 1)]}
    assert value(home, date(2025, 3, 1), points=without) == D("293333.33")


def test_index_missing() -> None:
    """No point on or before the basis date: V = b_value with W_INDEX_MISSING."""
    v = asset_value(
        asset(acquired_on=date(2023, 6, 1)), [], Points(QUARTERLY), VEHICLE, date(2025, 3, 1)
    )
    assert (v.value, v.warning) == (D("250000.00"), "W_INDEX_MISSING")


def car(**kw: Any) -> AssetInfo:
    """Car first registered 2021-03-10, reference price 30 000,00, bought the same day for
    31 500,00 (at the same date the reference wins)."""
    return asset(
        asset_class="vehicle",
        acquired_on=date(2021, 3, 10),
        acquisition_price=D("31500.00"),
        model="age_table",
        series_id=None,
        table_key="es_vehicle_age",
        use_start_on=date(2021, 3, 10),
        reference_price=D("30000.00"),
        **kw,
    )


def test_age_table_model() -> None:
    """On 2025-03-10 (not «more than 4 years»): 56 % → 16 800,00; on 2025-06-01: 47 % →
    14 100,00. With an own estimate of 15 000,00 on 2025-07-01, on 2026-04-01 (more than 5
    years): 15 000 × 39 / 47 = 12 446,808… → 12 446,81."""
    k = car()
    first = asset_value(k, [], Points({}), VEHICLE, date(2025, 3, 10))
    assert (first.value, first.basis) == (D("16800.00"), "reference")
    assert value(k, date(2025, 6, 1)) == D("14100.00")
    own = [ValuationRow(date(2025, 7, 1), D("15000.00"), "own_estimate")]
    assert value(k, date(2026, 4, 1), own) == D("12446.81")


def test_depreciation_pct() -> None:
    u = date(2021, 3, 10)
    assert depreciation_pct(VEHICLE, "es_vehicle_age", u, u) == D(100)
    assert depreciation_pct(VEHICLE, "es_vehicle_age", u, date(2022, 3, 10)) == D(100)
    assert depreciation_pct(VEHICLE, "es_vehicle_age", u, date(2022, 3, 11)) == D(84)
    assert depreciation_pct(VEHICLE, "es_vehicle_age", u, date(2040, 1, 1)) == D(10)
    # the set with the largest valid_from_year ≤ the year (an invented 2028 version)
    newer = [
        *VEHICLE,
        DepreciationRow("es_vehicle_age", 2028, 0, D(100)),
        DepreciationRow("es_vehicle_age", 2028, 1, D(90)),
    ]
    assert depreciation_pct(newer, "es_vehicle_age", u, date(2027, 1, 1)) == D(39)
    assert depreciation_pct(newer, "es_vehicle_age", u, date(2028, 1, 1)) == D(90)
    with pytest.raises(AssetError):
        depreciation_pct(VEHICLE, "unknown", u, u)


def test_fixed_rate_model() -> None:
    """«Other» asset bought 2025-01-01 for 20 000,00 at t = −15 %: on 2026-01-01 (365 days)
    17 000,00; on 2027-01-01 (730 days) 20 000 × 0,85² = 14 450,00."""
    boat = asset(
        asset_class="other",
        acquired_on=date(2025, 1, 1),
        acquisition_price=D("20000.00"),
        model="fixed_rate",
        series_id=None,
        annual_rate=D("-15"),
    )
    assert value(boat, date(2026, 1, 1)) == D("17000.00")
    assert value(boat, date(2027, 1, 1)) == D("14450.00")
    assert value(boat, date(2025, 1, 1)) == D("20000.00")


def test_no_basis_sold_and_none_model() -> None:
    no_price = asset(acquisition_price=None, model="none", series_id=None)
    v = asset_value(no_price, [], Points({}), VEHICLE, date(2025, 1, 1))
    assert (v.value, v.warning, v.basis) == (D("0.00"), "W_ASSET_NO_VALUE", None)
    sold = asset(sold_on=date(2025, 1, 1))
    assert value(sold, date(2024, 12, 31)) > 0
    assert value(sold, date(2025, 1, 1)) == 0
    assert value(asset(), date(2024, 5, 9)) == 0
    plain = asset(model="none", series_id=None)
    v = asset_value(plain, [], Points({}), VEHICLE, date(2030, 1, 1))
    assert (v.value, v.estimated) == (D("250000.00"), False)


def test_series_cagr() -> None:
    """Last point 2025-01-01 = 176; 2020-01-01 = 110 (invented): (176 / 110)^(1/5) − 1 =
    1,6^0,2 − 1 = 0,0985605… → 9,86 %; without the point 10 years before: not computable."""
    points = [(date(2020, 1, 1), D(110)), (date(2022, 1, 1), D(140)), (date(2025, 1, 1), D(176))]
    assert series_cagr(points, 5) == D("9.86")
    assert series_cagr(points, 10) is None
    assert series_cagr([], 5) is None


# ---------------------------------------------------------------- criterion 2: properties

MODELS = st.sampled_from(["index", "age_table", "fixed_rate", "none"])
DAY = st.integers(0, 6000).map(lambda n: date(2015, 1, 1) + timedelta(days=n))
MONEY = st.integers(1, 10_000_000_00).map(lambda n: D(n) / 100)


@st.composite
def assets(draw: st.DrawFn) -> AssetInfo:
    model = draw(MODELS)
    acquired = draw(DAY)
    sold = draw(st.none() | st.integers(0, 4000).map(lambda n: acquired + timedelta(days=n)))
    return asset(
        acquired_on=acquired,
        acquisition_price=draw(st.none() | MONEY),
        sold_on=sold,
        model=model,
        series_id=SERIES if model == "index" else None,
        table_key="es_vehicle_age" if model == "age_table" else None,
        use_start_on=(acquired - timedelta(days=draw(st.integers(0, 2000))))
        if model == "age_table"
        else None,
        reference_price=draw(st.none() | MONEY) if model == "age_table" else None,
        annual_rate=D(draw(st.integers(-9999, 10000))) / 100 if model == "fixed_rate" else None,
    )


POINTS = st.lists(
    st.tuples(
        st.integers(0, 80).map(lambda n: date(2014 + n // 4, 1 + 3 * (n % 4), 1)),
        st.integers(1, 100_000).map(lambda n: D(n) / 10),
        st.booleans(),
    ),
    max_size=30,
)


@PROPERTY
@given(a=assets(), on=DAY, points=POINTS, when=st.integers(0, 3000), amount=MONEY)
def test_value_properties(
    a: AssetInfo, on: date, points: list[tuple[date, D, bool]], when: int, amount: D
) -> None:
    usable = {SERIES: [(d, v) for d, v, review in points if not review]}
    view = Points(usable)
    v = asset_value(a, [], view, VEHICLE, on)
    # 0 before the acquisition and from the sale
    if on < a.acquired_on or (a.sold_on is not None and on >= a.sold_on):
        assert v.value == 0
        return
    # with `none`, V = basis
    if a.model == "none" and v.basis is not None:
        assert not v.estimated
        assert v.value == (a.acquisition_price or D(0))
    # a valuation on d: V(d) is that valuation, in every model
    day = a.acquired_on + timedelta(days=when)
    if a.sold_on is None or day < a.sold_on:
        valued = asset_value(a, [ValuationRow(day, amount, "appraisal")], view, VEHICLE, day)
        assert valued.value == amount
        assert valued.basis == "valuation"
        assert not valued.estimated
    # points in review are not used: recomputed by hand from the points without review
    if a.model == "index" and v.basis is not None and v.warning is None:
        assert v.basis_on is not None
        usable_points = sorted(usable[SERIES])
        at_d = [x for d, x in usable_points if d <= on][-1]
        at_b = [x for d, x in usable_points if d <= v.basis_on][-1]
        b_value = a.acquisition_price
        assert b_value is not None
        assert v.value == (b_value * at_d / at_b).quantize(D("0.01"))
        assert v.data_on == max(d for d, _ in usable_points if d <= on)


def test_points_in_review_are_not_used() -> None:
    """A downloaded point of 2024-07-01 in review (a jump > 25 %) is not in the view: the value
    stays the one of the previous point until an administrator accepts it."""
    reviewed = {SERIES: [p for p in QUARTERLY[SERIES] if p[0] != date(2024, 7, 1)]}
    assert value(asset(), date(2024, 8, 1), points=reviewed) == D("250000.00")
    assert value(replace(asset()), date(2024, 8, 1)) == D("265625.00")
