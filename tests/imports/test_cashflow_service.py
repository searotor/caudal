"""The cash-flow read service on the SPEC 5.10 example (phase 4b criteria 2 at service level, 8, 9)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal, localcontext
from typing import Any

import pytest

from app.cashflow.service import (
    SIMULATION_TEXT,
    CashflowParamError,
    CashflowService,
    CashflowServiceError,
    simulation_text,
)
from app.core.types import Actor, MovementType, Role
from app.db import models as m
from tests.imports.cashflow_support import add_movements, category_ids
from tests.imports.service_support import ADMIN, VIEWER, Env

GUEST = Actor(kind="user", id="3", role=Role.GUEST)
D = Decimal
MT = MovementType
MAR = date(2025, 3, 1)
MANUAL = m.CategorySource.MANUAL


@pytest.fixture
def book(env: Env) -> dict[str, int]:
    """The example of SPEC 5.10 (March 2025) with the two earlier months of the averages."""
    with env.factory.begin() as s:
        inst = m.Institution(name="Test Bank")
        s.add(inst)
        s.flush()

        def account(name: str, kind: m.AccountType, cash: bool) -> m.Account:
            row = m.Account(
                institution_id=inst.id, name=name, type=kind, currency="EUR",
                cash_tracking=cash, counts_as_liquidity=cash,
            )  # fmt: skip
            s.add(row)
            s.flush()
            return row

        c = account("C", m.AccountType.CURRENT, True)
        a = account("A", m.AccountType.SAVINGS, True)
        f = account("F", m.AccountType.FUND_ACCOUNT, False)
        fund = m.Instrument(
            isin="QZ0000000009", name="Qz Fund", kind="fund", asset_class="equity", currency="EUR"
        )
        s.add(fund)
        s.flush()
        s.add(
            m.Price(
                instrument_id=fund.id, on_date=date(2025, 3, 31), price=D("65.38"),
                currency="EUR", source=m.PriceSourceKind.IMPORT, needs_review=False,
                fetched_at="2026-12-20T00:00:00Z",
            )
        )  # fmt: skip
        ids = {"C": c.id, "A": a.id, "F": f.id, "fund": fund.id}
    cat = category_ids(env.factory)

    def mv(account: str, day: str, amount: str, kind: MovementType, **kw: Any) -> dict[str, Any]:
        return {"account": ids[account], "day": day, "amount": amount, "type": kind, **kw}

    def own(key: str) -> dict[str, Any]:
        return {"category_id": cat[key], "category_source": MANUAL}

    add_movements(
        env,
        [
            mv("C", "2025-01-15", "2400", MT.CONTRIBUTION),
            mv("C", "2025-01-20", "-1400", MT.WITHDRAWAL),
            mv("C", "2025-02-15", "2600", MT.CONTRIBUTION),
            mv("C", "2025-02-20", "-1200", MT.WITHDRAWAL),
            mv("C", "2025-03-01", "2500", MT.CONTRIBUTION, description="ACME PAYROLL MAR",
               **own("income.salary")),
            mv("C", "2025-03-02", "-800", MT.WITHDRAWAL, description="RENT FLAT 3B",
               **own("expense.housing.rent_mortgage")),
            mv("C", "2025-03-03", "-320.50", MT.WITHDRAWAL, description="QZ MARKET 0412",
               **own("expense.food.groceries")),
            mv("C", "2025-03-04", "20.50", MT.CONTRIBUTION, description="QZ MARKET REFUND",
               **own("expense.food.groceries")),
            mv("C", "2025-03-05", "-300", MT.WITHDRAWAL, description="TRANSFER TO FUND",
               **own("internal.own_assets")),
            mv("F", "2025-03-05", "-300", MT.BUY, instrument_id=ids["fund"], units=D(10),
               price=D(30)),
            mv("C", "2025-03-06", "-1000", MT.TRANSFER_OUT),
            mv("A", "2025-03-06", "1000", MT.TRANSFER_IN),
            mv("C", "2025-03-07", "-5", MT.FEE, **own("expense.bank_fees")),
            mv("A", "2025-03-08", "1.20", MT.INTEREST, **own("income.interest")),
            mv("C", "2025-03-09", "-150", MT.WITHDRAWAL, description="ATM 1234"),
        ],
    )  # fmt: skip
    from sqlalchemy import select, update

    with env.factory.begin() as s:  # pair the transfer
        out_id = s.scalar(select(m.Movement.id).where(m.Movement.type == MT.TRANSFER_OUT))
        in_id = s.scalar(select(m.Movement.id).where(m.Movement.type == MT.TRANSFER_IN))
        s.execute(update(m.Movement).where(m.Movement.id == out_id).values(transfer_peer_id=in_id))
        s.execute(update(m.Movement).where(m.Movement.id == in_id).values(transfer_peer_id=out_id))
    ids.update({f"cat:{k}": v for k, v in cat.items()})
    return ids


@pytest.fixture
def svc(env: Env, book: dict[str, int]) -> CashflowService:
    del book
    return CashflowService(env.factory, today=lambda: date(2025, 4, 10))


def test_the_example_month(svc: CashflowService, book: dict[str, int]) -> None:
    r = svc.month(date(2025, 3, 17), VIEWER)  # any day of the month
    s = r.stats
    assert (s.income, s.expense, s.savings) == (D("2501.20"), D("1255.00"), D("1246.20"))
    assert s.savings_rate is not None
    assert round(s.savings_rate * 100, 2) == D("49.82")
    cat = {k[4:]: v for k, v in book.items() if k.startswith("cat:")}
    assert s.expense_by_category[cat["expense.housing"]] == D("800.00")
    assert s.expense_by_category[cat["expense.housing.rent_mortgage"]] == D("800.00")
    assert s.expense_by_category[cat["expense.food"]] == D("300.00")
    assert s.expense_by_category[cat["expense.bank_fees"]] == D("5.00")
    assert s.expense_by_category[None] == D("150.00")
    assert s.income_by_category[cat["income.salary"]] == D("2500.00")
    assert (s.s_flows, s.s_results) == (D("1250.00"), D("-3.80"))
    assert r.first_month == date(2025, 1, 1)
    assert r.rolling3.avg_savings == D("1215.4")
    assert r.rolling3.period_rate is not None
    assert round(r.rolling3.period_rate, 10) == round(D("3646.2") / D("7501.2"), 10)  # 48.61 %
    assert r.rolling12.avg_savings is None  # fewer than 12 months of data
    prev = r.compare["prev"]
    assert prev["savings"] == D("-153.80")
    assert prev["savings_pct"] is not None
    assert round(prev["savings_pct"], 10) == round(D("-153.80") / D("1400"), 10)
    assert r.compare["prev_year"]["savings"] is None
    only_c = svc.month(MAR, VIEWER, account_id=book["C"]).stats
    assert only_c.income == D("2500.00")
    with pytest.raises(CashflowServiceError) as err:
        svc.month(MAR, VIEWER, account_id=99999)
    assert err.value.code == "E_ACCOUNT_NOT_FOUND"


def test_series_and_the_wealth_bridge(svc: CashflowService) -> None:
    months = svc.series(VIEWER, end_month=MAR, months=3)
    assert [s.month for s in months] == [date(2025, 1, 1), date(2025, 2, 1), MAR]
    assert [s.savings for s in months] == [D("1000"), D("1400"), D("1246.20")]
    default = svc.series(VIEWER, months=2)  # ends in the month of "today"
    assert [s.month for s in default] == [MAR, date(2025, 4, 1)]
    b = svc.bridge(MAR, VIEWER)
    assert (b.delta_value, b.savings, b.returns, b.other) == (
        D("1600"), D("1246.20"), D("353.80"), D("0"),
    )  # fmt: skip
    assert b.delta_value == b.savings + b.returns + b.other
    series = svc.bridge_series(VIEWER, end_month=MAR, months=3)
    assert len(series.months) == 3
    for part in series.months:
        assert part.delta_value == part.savings + part.returns + part.other
    assert (
        series.total.delta_value == series.total.savings + series.total.returns + series.total.other
    )
    assert series.total.delta_value == sum((p.delta_value for p in series.months), D(0))


def test_projection_follows_the_formula_and_carries_the_fixed_text(
    svc: CashflowService,
) -> None:
    p = svc.projection(VIEWER, savings_window=3, horizon_months=12)
    assert (p.start, p.savings_window, p.horizon_months, p.return_pct) == (MAR, 3, 12, D("3.00"))
    assert p.monthly_savings == D("1215.4")
    assert len(p.points) == 12
    with localcontext() as ctx:
        ctx.prec = 40
        i = D("1.03") ** (D(1) / 12) - 1
        want = p.p0
        zero = p.p0
        for point in p.points:
            want = want * (1 + i) + D("1215.4")
            zero = zero + D("1215.4")
            assert round(point.value, 2) == round(want, 2)
            assert round(point.value_zero_return, 2) == round(zero, 2)
    assert p.points[0].month == date(2025, 4, 1)
    assert p.text("es") == SIMULATION_TEXT["es"] == simulation_text("es")
    assert p.text("en") == SIMULATION_TEXT["en"]
    assert SIMULATION_TEXT["es"].startswith("Simulación con supuestos constantes elegidos por ti.")
    with pytest.raises(CashflowParamError):
        simulation_text("fr")
    # the 12-month average is not computable with three months of data: no projection
    none = svc.projection(VIEWER)
    assert none.monthly_savings is None
    assert none.points == ()
    flat = svc.projection(VIEWER, return_pct="0", savings_window=3, horizon_months=12)
    assert flat.points[-1].value == flat.points[-1].value_zero_return


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"return_pct": D("20.01")}, "E_PROJECTION_RETURN"),
        ({"return_pct": D("-20.01")}, "E_PROJECTION_RETURN"),
        ({"return_pct": D("NaN")}, "E_PROJECTION_RETURN"),
        ({"return_pct": D("Infinity")}, "E_PROJECTION_RETURN"),
        ({"return_pct": "1e3"}, "E_PROJECTION_RETURN"),
        ({"return_pct": "abc"}, "E_PROJECTION_RETURN"),
        ({"return_pct": True}, "E_PROJECTION_RETURN"),
        ({"savings_window": 6}, "E_PROJECTION_WINDOW"),
        ({"savings_window": "x"}, "E_PROJECTION_WINDOW"),
        ({"savings_window": True}, "E_PROJECTION_WINDOW"),
        ({"horizon_months": 11}, "E_PROJECTION_MONTHS"),
        ({"horizon_months": 601}, "E_PROJECTION_MONTHS"),
        ({"horizon_months": "-5"}, "E_PROJECTION_MONTHS"),
    ],
)
def test_projection_parameters_out_of_range_are_refused(
    svc: CashflowService, kwargs: dict[str, Any], code: str
) -> None:
    with pytest.raises(CashflowParamError) as err:
        svc.projection(VIEWER, **kwargs)
    assert err.value.code == code
    assert isinstance(err.value, CashflowServiceError)


def test_projection_limits_are_accepted(svc: CashflowService) -> None:
    for kwargs in (
        {"return_pct": "-20", "horizon_months": 12},
        {"return_pct": "20", "horizon_months": 600, "savings_window": 3},
        {"return_pct": 0, "savings_window": "3", "horizon_months": "24"},
    ):
        assert svc.projection(VIEWER, **kwargs).horizon_months == int(kwargs["horizon_months"])


def test_projection_defaults_come_from_the_settings(env: Env, svc: CashflowService) -> None:
    assert svc.projection_defaults(VIEWER) == (D("3.00"), 120, 12)
    with env.factory.begin() as s:
        s.add_all(
            [
                m.Setting(key="projection_return_pct", value='"1.5"'),
                m.Setting(key="projection_horizon_months", value="24"),
                m.Setting(key="projection_savings_window", value="3"),
            ]
        )
    assert svc.projection_defaults(VIEWER) == (D("1.5"), 24, 3)
    with env.factory.begin() as s:  # invalid stored values fall back to the defaults
        for key, value in (
            ("projection_return_pct", "99"),
            ("projection_horizon_months", "5"),
            ("projection_savings_window", "6"),
        ):
            row = s.get(m.Setting, key)
            assert row is not None
            row.value = value
    assert svc.projection_defaults(VIEWER) == (D("3.00"), 120, 12)


def test_ranges_of_months_and_series(svc: CashflowService) -> None:
    with pytest.raises(CashflowParamError):
        svc.series(VIEWER, months=0)
    with pytest.raises(CashflowParamError):
        svc.series(VIEWER, months=121)
    with pytest.raises(CashflowParamError):
        svc.month(date(1800, 1, 1), VIEWER)
    with pytest.raises(CashflowParamError):
        svc.bridge_series(VIEWER, months=0)


def test_guest_is_forbidden_on_every_read_viewer_and_admin_read(
    svc: CashflowService, env: Env
) -> None:
    calls = [
        lambda a: svc.month(MAR, a),
        lambda a: svc.series(a, end_month=MAR),
        lambda a: svc.bridge(MAR, a),
        lambda a: svc.bridge_series(a, end_month=MAR),
        lambda a: svc.projection(a),
        lambda a: svc.projection_defaults(a),
    ]
    for call in calls:
        with pytest.raises(PermissionError):
            call(GUEST)
        call(VIEWER)
        call(ADMIN)
    assert env is not None


# ---------------------------------------------------------------- phase 4b close (review fixes)


def test_the_bridge_total_is_summed_exactly_with_34_digit_values(
    svc: CashflowService, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S1: the default context keeps 28 digits; the total must not round (identity digit by digit)."""
    from app.core.calc.cashflow import exact_context
    from app.core.calc.model import WealthBridge

    def parts(_end: date, months: int) -> list[WealthBridge]:
        out = []
        with exact_context():
            for k in range(months):
                savings = D(f"{123456789012345678 + k}.1234567890123456")  # 34 digits
                returns = D(f"0.{k + 1:016d}")
                out.append(
                    WealthBridge(date(2025, 1 + k, 1), savings + returns, savings, returns, D(0))
                )
        return out

    with localcontext() as ctx:
        ctx.prec = 28  # the default context: summing here would round
        monkeypatch.setattr(svc, "_bridges", parts)
        series = svc.bridge_series(VIEWER, end_month=date(2025, 12, 1), months=12)
    t = series.total
    with exact_context():
        assert t.savings == sum((p.savings for p in series.months), D(0))
        assert t.delta_value == t.savings + t.returns + t.other  # no rounding in the sums
    assert len(t.savings.as_tuple().digits) >= 34


def test_a_planned_expense_in_a_currency_without_a_rate_does_not_break_the_month(
    env: Env, svc: CashflowService, book: dict[str, int]
) -> None:
    """S4: it is left out of the planned amounts and reported as a warning."""
    with env.factory.begin() as s:
        s.add(
            m.PlannedItem(
                direction=m.PlannedDirection.EXPENSE,
                tracked_from=date(2025, 1, 1),
                name="Invented course",
                amount=D("100"),
                currency="USD",
                first_due=date(2025, 3, 20),
                recurrence=m.Recurrence.MONTHLY,
                category_id=book["cat:expense.housing.rent_mortgage"],
                active=True,
            )
        )
    r = svc.month(MAR, VIEWER)
    assert r.stats.income == D("2501.20")
    assert r.warnings == ("W_PLANNED_FX_MISSING",)
    assert svc.month(MAR, VIEWER).stats.planned_by_category == {}
    assert svc.series(VIEWER, end_month=MAR, months=3)[-1].income == D("2501.20")
    # in the base currency it still counts and there is no warning
    with env.factory.begin() as s:
        s.execute(m.PlannedItem.__table__.update().values(currency="EUR"))
    r = svc.month(MAR, VIEWER)
    assert r.warnings == ()
    assert r.stats.planned_by_category[book["cat:expense.housing.rent_mortgage"]] == D("100")


def test_the_months_parameter_must_be_an_integer(svc: CashflowService) -> None:
    """F4b-I2: a wrong type is a closed code, not a TypeError."""
    for bad in ("12", 3.5, None, True, [1]):
        with pytest.raises(CashflowParamError) as err:
            svc.series(VIEWER, months=bad)  # type: ignore[arg-type]
        assert err.value.code == "E_SERIES_RANGE"
        with pytest.raises(CashflowParamError):
            svc.bridge_series(VIEWER, months=bad)  # type: ignore[arg-type]
