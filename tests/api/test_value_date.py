"""Balance, interest and Budget by the value date; order, filters of the list and reconciliation
by the movement date (1.0.1). Invented data."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select

from app.api.services import build_services
from app.core.calc.cashflow import add_months, month_end, month_start
from app.core.types import SYSTEM_ACTOR
from app.db import models as m
from app.db.repository import SqlLedgerRepository
from app.db.value_cache import CACHE_VERSION, discard_old_values

from .conftest import Harness
from .test_category_suggestions import _created, post

JSON = {"Accept": "application/json"}


def _get(h: Harness, path: str) -> Any:
    r = h.call("admin", "GET", path, headers=JSON)
    assert r.status_code == 200, r.text
    return r.json()


def _account(h: Harness, bank_name: str = "Banco Inventado") -> int:
    bank = _created(h, "/institutions", {"name": bank_name})
    body = {
        "institution_id": bank, "name": "Cuenta de prueba", "type": "current",
        "currency": "EUR", "track_cashflow": True,
    }  # fmt: skip
    return _created(h, "/accounts", body)


def _move(h: Harness, account: int, on: date, amount: str, value: date | None = None) -> int:
    body = {
        "account_id": account,
        "type": "withdrawal" if amount.startswith("-") else "contribution",
        "trade_date": on.isoformat(), "amount": amount, "description": "INVENTADO",
    }  # fmt: skip
    if value is not None:
        body["value_date"] = value.isoformat()
    return _created(h, "/movements", body)


def test_the_balance_counts_a_movement_on_its_value_date(ingress: Harness) -> None:
    h = ingress
    today = h.services.today()
    account = _account(h)
    _move(h, account, today - timedelta(days=9), "1000.00")
    # spent today, booked by the bank in two days; and the other way round
    early = _move(h, account, today + timedelta(days=2), "-30.00", today)
    _move(h, account, today - timedelta(days=1), "-500.00", today + timedelta(days=3))
    figures = {
        "account": _get(h, f"/accounts/{account}")["balance"]["amount"],
        "summary": _get(h, "/")["net_worth"],
        "liquidity": _get(h, "/")["liquidity"],
        "forecast": _get(h, "/forecast/scenarios.json")["liquidity"],
    }
    assert {k: Decimal(str(v)) for k, v in figures.items()} == dict.fromkeys(figures, Decimal(970))
    # stored as it came
    row = next(i for i in _get(h, "/movements")["items"] if i["id"] == early)
    assert (row["trade_date"], row["value_date"]) == (
        (today + timedelta(days=2)).isoformat(),
        today.isoformat(),
    )
    page = h.call("admin", "GET", "/movements", headers={"Accept": "text/html"}).text
    assert page.count('class="muted nowrap">') == 2
    # moving the value date moves the balance, also when it goes back
    changed = {
        "account_id": account,
        "type": "withdrawal",
        "trade_date": (today + timedelta(days=2)).isoformat(),
        "value_date": (today + timedelta(days=1)).isoformat(),
        "amount": "-30.00",
        "description": "INVENTADO",
    }
    r = post(h, "admin", f"/movements/{early}", changed)
    assert r.status_code == 200, r.text
    assert Decimal(str(_get(h, f"/accounts/{account}")["balance"]["amount"])) == 1000
    assert Decimal(str(_get(h, "/")["net_worth"])) == 1000


def test_the_budget_counts_it_in_the_month_of_the_value_date(ingress: Harness) -> None:
    h = ingress
    last = add_months(month_start(h.services.today()), -2)
    end, following = month_end(last), add_months(last, 1)
    account = _account(h)
    moved = _move(h, account, following, "-40.00", end)
    _move(h, account, following, "-7.00")

    def expense(month: date) -> Decimal:
        data = _get(h, f"/cashflow/{month:%Y-%m}")
        return Decimal(str(data["stats"]["expense"]))

    assert (expense(last), expense(following)) == (40, 7)
    # the links of the figures list the same movements; the filter of the list, the bank's date
    span = f"from={last}&to={end}"
    assert [i["id"] for i in _get(h, f"/movements?{span}")["items"]] == [moved]
    assert _get(h, f"/movements?{span}&uncategorized=true")["total"] == 1
    assert _get(h, f"/movements?date_from={last}&date_to={end}")["total"] == 0


def test_a_value_date_more_than_a_year_away_is_not_used(ingress: Harness) -> None:
    h = ingress
    account, day = _account(h), h.services.today() - timedelta(days=9)
    _move(h, account, day, "100.00", date(1900, 1, 1))
    [row] = SqlLedgerRepository(h.services.factory).load(h.services.today()).movements
    assert row.trade_date == day


def test_a_pair_with_a_wrong_value_date_keeps_its_movement_dates(ingress: Harness) -> None:
    """The exit falls back to its movement date; with it, the value date of the entry would come
    five days before the exit, so both keep their movement dates."""
    h = ingress
    day = h.services.today() - timedelta(days=30)
    first, second = _account(h), _account(h, "Otra")
    with h.services.factory.begin() as s:
        rows = [
            m.Movement(
                account_id=account, type=kind, trade_date=day, value_date=value,
                amount=Decimal(amount), currency="EUR", origin="manual",
            )
            for account, kind, value, amount in (
                (first, "transfer_out", day - timedelta(days=700), "-50"),
                (second, "transfer_in", day - timedelta(days=5), "50"),
            )
        ]  # fmt: skip
        s.add_all(rows)
        s.flush()
        rows[0].transfer_peer_id, rows[1].transfer_peer_id = rows[1].id, rows[0].id
    loaded = SqlLedgerRepository(h.services.factory).load(h.services.today()).movements
    assert [r.trade_date for r in loaded] == [day, day]


def test_reconciliation_and_order_keep_the_movement_date(ingress: Harness) -> None:
    h = ingress
    account, day = _account(h), date(2025, 3, 10)
    _move(h, account, day, "100.00", day + timedelta(days=5))
    repo = SqlLedgerRepository(h.services.factory)
    assert not repo.load(day).movements
    [row] = repo.load(day, dates="movement").movements
    assert row.trade_date == day
    [row] = repo.load(day + timedelta(days=5)).movements
    assert row.trade_date == day + timedelta(days=5)


def test_the_update_only_discards_the_derived_values(ingress: Harness) -> None:
    """A database of 1.0.0: its cache was computed by movement date. The first start empties it
    once and touches nothing else."""
    h = ingress
    factory = h.services.factory
    today = h.services.today()
    account = _account(h)
    _move(h, account, today - timedelta(days=9), "1000.00")
    _move(h, account, today + timedelta(days=2), "-30.00", today)
    _get(h, "/")

    def stored() -> list[tuple[Any, ...]]:
        with factory() as s:
            rows = s.execute(select(*m.Movement.__table__.columns).order_by(m.Movement.id))
            return [tuple(r) for r in rows]

    before = stored()
    with factory.begin() as s:
        assert s.scalar(select(func.count()).select_from(m.DailyAccountValue))
        version = s.get(m.Setting, "daily_values_version")
        assert version is not None and version.value == str(CACHE_VERSION)
        s.delete(version)
        for value in s.scalars(select(m.DailyAccountValue)):
            value.value = Decimal(12345)  # what an older version computed
    assert discard_old_values(factory) is True
    with factory() as s:
        assert not s.scalar(select(func.count()).select_from(m.DailyAccountValue))
        assert not s.scalar(select(func.count()).select_from(m.DailyFlow))
    assert discard_old_values(factory) is False
    assert stored() == before
    h.services.summary.invalidate()
    assert h.services.summary.summary(SYSTEM_ACTOR)["net_worth"] == 970
    assert build_services  # it runs in `build_services`, checked by the version row above
