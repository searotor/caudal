"""`BudgetEstimates` over a database: what it reads, its memory, and that the budget and the
forecast say the same (SPEC 16.3.2 to 16.3.4 and 16.3.8). Every name and amount is invented."""

from __future__ import annotations

import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from app.budget.estimates import BudgetEstimates, group_text
from app.budget.service import BudgetService
from app.cashflow.categories import Categories
from app.cashflow.keys import cp_key, text_key
from app.cashflow.service import CashflowService
from app.core.calc.budget import Analysis, Estimate, EstimateInput, EstimateLine, analyse
from app.core.calc.cashflow import add_months
from app.core.calc.model import Direction
from app.core.types import SYSTEM_ACTOR, Actor, MovementType, Role
from app.db import models as m
from app.db.engine import create_db_engine, make_session_factory, upgrade_to_head
from app.forecast.service import ForecastService

TODAY = date(2025, 6, 15)
SECRET = b"k" * 32
VIEWER = Actor("user", "2", Role.VIEWER)
GUEST = Actor("user", "3", Role.GUEST)
JULY = date(2025, 7, 1)
Add = Callable[..., int]


@dataclass
class World:
    factory: sessionmaker[Session]
    categories: dict[str, int]
    add: Add
    today: date = TODAY

    @property
    def estimates(self) -> BudgetEstimates:
        return BudgetEstimates(self.factory, secret=SECRET, today=lambda: self.today)

    def store(self, *rows: Any) -> None:
        with self.factory.begin() as session:
            session.add_all(rows)


@pytest.fixture
def world(tmp_path: Path) -> World:
    """November to May: a salary of 2000 on the 28th, a rent of 800 on the 1st and 300 of food on
    the 10th, half of it with the card. In June, the rent."""
    engine = create_db_engine(tmp_path / "budget.db")
    upgrade_to_head(engine)
    factory = make_session_factory(engine)
    with factory.begin() as session:
        session.add(m.Institution(id=1, name="Invented"))
        session.flush()
        for ident in (1, 2):
            session.add(m.Account(id=ident, institution_id=1, name=f"Account {ident}",
                                  currency="EUR", type=m.AccountType.CURRENT, cash_tracking=True,
                                  counts_as_liquidity=True, track_cashflow=True))  # fmt: skip
        found = session.execute(select(m.Category.system_key, m.Category.id))
        categories = {key: ident for key, ident in found if key}
    order = iter(range(1, 10_000))

    def add(
        on: str | date, amount: str, category: str | None, text: str | None, account: int = 1,
        **extra: Any,
    ) -> int:  # fmt: skip
        value = D(amount)
        row = m.Movement(
            account_id=account,
            type=MovementType.CONTRIBUTION if value > 0 else MovementType.WITHDRAWAL,
            trade_date=date.fromisoformat(on) if isinstance(on, str) else on,
            amount=value,
            currency="EUR",
            seq=next(order),
            origin=m.MovementOrigin.MANUAL,
            category_id=None if category is None else categories[category],
            category_source=None if category is None else "manual",
            counterparty=text,
            **extra,
        )
        with factory.begin() as session:
            session.add(row)
            session.flush()
            return row.id

    for k in range(7):
        month = add_months(date(2024, 11, 1), k)
        add(month.replace(day=28), "2000", "income.salary", "Demo Employer")
        add(month, "-800", "expense.housing.rent_mortgage", "Demo Landlord")
        add(month.replace(day=10), "-150", "expense.food.groceries", None)
        add(month.replace(day=10), "-150", "expense.food.restaurants", None, 2)
    add("2025-06-01", "-800", "expense.housing.rent_mortgage", "Demo Landlord")
    return World(factory, categories, add)


def line(found: Estimate, world: World, category: str, month: date = JULY) -> EstimateLine:
    wanted = (world.categories[category], month)
    [x] = [x for x in found.lines if (x.category_id, x.month) == wanted]
    return x


def test_the_household_by_hand(world: World) -> None:
    """2000 a month come in and 800 + 300 go out. In June 300 of food are to come, 150 of each
    account, which are loaded up to the 1st and 10 May: the curve has everything on the 10th."""
    found = world.estimates.estimate(VIEWER)
    assert (found.history_months, found.provisional) == (7, False)
    assert {(found.total(x, "income"), found.total(x, "expense")) for x in found.months} == {
        (2000, 1100)
    }
    pace = world.estimates.pace(VIEWER, TODAY)
    assert (pace.expense.spent, pace.expense.closing) == (800, 1100)
    assert (pace.income.spent, pace.income.closing) == (0, 2000)
    # the user says that the card is up to date: nothing more of its 150 is expected
    world.store(m.AccountUpToDate(account_id=2, on_date=TODAY))
    assert world.estimates.pace(VIEWER, TODAY).expense.closing == 950


def test_a_month_not_loaded_does_not_take_the_projected_savings_away(world: World) -> None:
    """Twelve months of history, June to May, and the card with nothing since 10 April: 51
    days, when it has a payment each month and another of 33 in March. The window has eleven, of
    2000 - 800 - 300 - 33 / 11 = 897, and the projection of 12 months is still there."""
    world.add("2025-03-20", "-33", "expense.food.restaurants", None, 2)
    for k in range(5):
        month = add_months(date(2024, 6, 1), k)
        world.add(month.replace(day=28), "2000", "income.salary", "Demo Employer")
        world.add(month, "-800", "expense.housing.rent_mortgage", "Demo Landlord")
        world.add(month.replace(day=10), "-150", "expense.food.groceries", None)
        world.add(month.replace(day=10), "-150", "expense.food.restaurants", None, 2)
    with world.factory.begin() as session:
        session.execute(
            delete(m.Movement).where(
                m.Movement.account_id == 2, m.Movement.trade_date >= date(2025, 5, 1)
            )
        )
    found = world.estimates.estimate(VIEWER)
    assert (found.history_months, found.unloaded_months) == (11, 1)
    cashflow = CashflowService(world.factory, today=lambda: TODAY, estimates=world.estimates)
    assert cashflow.projection(VIEWER, savings_window=12).monthly_savings == 897


def test_a_guest_sees_nothing(world: World) -> None:
    estimates = world.estimates
    for call in (
        lambda: estimates.estimate(GUEST),
        lambda: estimates.pace(GUEST, TODAY),
        lambda: estimates.series(GUEST),
        lambda: estimates.outlook(GUEST, months=12),
    ):
        with pytest.raises(PermissionError):
            call()


def test_it_is_kept_until_the_next_write(world: World) -> None:
    estimates = world.estimates
    first = estimates.estimate(VIEWER)
    assert estimates.estimate(VIEWER) is first
    assert estimates.pace(VIEWER, TODAY) is estimates.pace(VIEWER, TODAY)
    assert estimates.series(VIEWER) is estimates.series(VIEWER)
    world.add("2025-05-20", "-70", "expense.food", None)
    assert estimates.estimate(VIEWER) is not first
    assert line(estimates.estimate(VIEWER), world, "expense.food").usual == D(2170) / 7


def test_answers_of_the_user(world: World) -> None:
    """What is not recurring is usual spending, by its text or by its group; what was accepted is
    used from its month on, and a limit is not an amount."""
    key = text_key(SECRET, "Demo Landlord", None)
    assert {s.key for s in world.estimates.series(VIEWER)} >= {("text", key)}
    housing = world.categories["expense.housing"]
    world.store(
        m.BudgetLine(category_id=housing, direction="expense", kind="limit", amount=D(5),
                     origin="edited", valid_from=JULY),
        m.BudgetLine(category_id=world.categories["expense.food"], direction="expense",
                     kind="usual", amount=D(250), origin="edited", valid_from=JULY),
        m.BudgetLine(category_id=None, direction="expense", kind="contingency", amount=D(40),
                     origin="edited", valid_from=JULY),
    )  # fmt: skip
    found = world.estimates.estimate(VIEWER)
    assert found.total(JULY, "expense") == 800 + 250 + 40
    assert found.total(date(2025, 6, 1), "expense") == 1100
    assert key is not None
    with world.factory.begin() as session:
        group = m.CounterpartyGroup(name="Landlord")
        session.add(group)
        session.flush()
        session.add(m.CounterpartyGroupKey(text_key=key, group_id=group.id))
        hashed = cp_key(SECRET, group_text(group.id, group.created_at), field="text")
    assert ("group", hashed) in {s.key for s in world.estimates.series(VIEWER)}
    world.store(
        m.RecurringAnswer(direction="expense", group_kind="group", group_key=hashed,
                          currency="EUR", answer="not_recurring", amount=D(800), answered_on=TODAY)
    )  # fmt: skip
    changed = line(world.estimates.estimate(VIEWER), world, "expense.housing")
    assert (changed.receipts, changed.usual) == (0, 800)


def test_special_answers_are_read(world: World) -> None:
    food = world.categories["expense.food"]
    for state, special in (("possible", 0), ("declined", 0), ("accepted", 90)):
        with world.factory.begin() as session:
            session.query(m.BudgetSpecial).delete()
            session.add(
                m.BudgetSpecial(
                    category_id=food,
                    direction="expense",
                    month_of_year=8,
                    amount=D(90),
                    state=state,
                    valid_from=TODAY.replace(day=1),
                )
            )
        found = world.estimates.estimate(VIEWER)
        assert line(found, world, "expense.food", date(2025, 8, 1)).special == special


def test_the_month_chosen_for_a_movement(world: World) -> None:
    """The salary of July arrives on 12 June, further than ten days: until the user says so it
    is another income of June."""
    paid = world.add("2025-06-12", "2000", "income.salary", "Demo Employer")
    assert world.estimates.pace(VIEWER, JULY).income.spent == 0
    with world.factory.begin() as session:
        session.get_one(m.Movement, paid).budget_month = JULY
    july = world.estimates.pace(VIEWER, JULY)
    assert (july.income.spent, july.income.closing) == (2000, 2000)
    june = world.estimates.pace(VIEWER, TODAY)
    assert (june.income.spent, june.income.closing) == (0, 2000)


def test_a_finished_month_has_the_plan_of_its_own_past(world: World) -> None:
    """In May the food of May (300) was expected; a purchase of 900 of June does not change it,
    and what was spent in May is what it closes with, once both accounts are up to date."""
    world.add("2025-06-05", "-900", "expense.food", None)
    world.store(*(m.AccountUpToDate(account_id=x, on_date=TODAY) for x in (1, 2)))
    may = world.estimates.pace(VIEWER, date(2025, 5, 20))
    assert (may.expense.budget, may.expense.spent, may.expense.closing) == (1100, 1100, 1100)
    assert (may.income.spent, may.income.closing, may.missing) == (2000, 2000, ())


def test_an_advance_counts_for_its_own_part(world: World) -> None:
    """A purchase of 500 for someone else, 40 of them of the user: only 40 are spent."""
    bought = world.add("2025-06-10", "-500", "expense.food", None)
    world.store(m.Advance(id=1, name="Invented advance", currency="EUR", state="open"))
    world.store(m.AdvanceItem(movement_id=bought, advance_id=1, own_amount=D(40)))
    assert world.estimates.pace(VIEWER, TODAY).expense.spent == 840


def test_an_archived_subcategory_stays_under_its_parent(world: World) -> None:
    with world.factory.begin() as session:
        category = session.get_one(m.Category, world.categories["expense.food.restaurants"])
        category.archived_at = "2025-06-01T00:00:00Z"
    assert line(world.estimates.estimate(VIEWER), world, "expense.food").usual == 300


def loan_and_deposit(world: World) -> None:
    """100 000 at 3 % in 240 payments of 554.60 on the 20th, and a deposit of 5000 of August."""
    world.store(
        m.Account(id=3, institution_id=1, name="Deposit", currency="EUR",
                  type=m.AccountType.TERM_DEPOSIT, cash_tracking=True, counts_as_liquidity=False,
                  maturity_on=date(2025, 8, 15)),
        m.Loan(id=1, name="Invented loan", purpose=m.LoanPurpose.MORTGAGE, currency="EUR",
               principal=D(100000), signed_on=date(2025, 5, 20),
               first_payment_on=date(2025, 6, 20), n_payments=240,
               frequency=m.LoanFrequency.MONTHLY, system=m.LoanSystem.FRENCH,
               day_count=m.LoanDayCount.D30_360, rate_type=m.LoanRateType.FIXED,
               initial_rate_pct=D(3), include_in_forecast=True),
    )  # fmt: skip
    world.add("2025-05-20", "5000", None, None, 3)


def test_budget_and_forecast_are_the_same_estimate(world: World) -> None:
    """Criterion 3.d: from one month to the next the estimated scenario moves what the budget
    says, less the principal of the loan and plus the deposit that matures. The first month, by
    what is left of it."""
    loan_and_deposit(world)
    forecast = ForecastService(world.factory, secret=SECRET, today=lambda: TODAY)
    data = forecast.scenarios(VIEWER)
    budget = world.estimates.estimate(VIEWER)
    june = world.estimates.pace(VIEWER, TODAY)
    # 554.60 of the 20th: 250 of interest and 304.60 of principal
    assert (june.principal.closing, budget.principal(budget.months[0])) == (D("304.60"),) * 2
    left = june.income.closing - june.income.spent - june.expense.closing + june.expense.spent
    assert left == 2000 - 300 - 250
    before = D(data["liquidity"]) - 5000  # without the deposit, which comes back in August
    for month, point in zip(budget.months, data["points"], strict=True):
        if month == budget.months[0]:
            net = left - june.principal.closing
        else:
            net = budget.total(month, "income") - budget.total(month, "expense")
            net -= budget.principal(month)
        deposit = 5000 if month == date(2025, 8, 1) else 0
        assert D(point["deposits"]) == deposit
        assert abs(D(point["estimated"]) - before - net - deposit) <= D("0.01")
        before = D(point["estimated"])
    assert data["unplanned"] == {
        "months": 7, "income": "2000.00", "expense": "1100.00",
        "accepted": False, "provisional": False,
    }  # fmt: skip
    world.store(
        m.BudgetLine(category_id=None, direction="expense", kind="contingency", amount=D(40),
                     origin="proposed", valid_from=TODAY.replace(day=1))
    )  # fmt: skip
    assert forecast.scenarios(VIEWER)["unplanned"]["accepted"]


def test_a_loan_kept_out_of_the_forecast_is_usual_spending(world: World) -> None:
    """Its interest of 100 a month, linked, is nowhere else: it repeats like any other charge."""
    world.store(
        m.Loan(id=1, name="Invented loan", purpose=m.LoanPurpose.OTHER, currency="EUR",
               principal=D(12000), signed_on=date(2024, 10, 5), first_payment_on=date(2024, 11, 5),
               n_payments=60, frequency=m.LoanFrequency.MONTHLY, system=m.LoanSystem.FRENCH,
               day_count=m.LoanDayCount.D30_360, rate_type=m.LoanRateType.FIXED,
               initial_rate_pct=D(10), include_in_forecast=False, charge_account_id=1)
    )  # fmt: skip
    for k in range(7):
        due = add_months(date(2024, 11, 5), k)
        world.store(
            m.LoanPaymentLink(
                loan_id=1, kind="installment", seq=k + 1, due_on=due,
                movement_id=world.add(due, "-250", None, "Invented bank"), status="applied",
                created_by="test", principal=D(150), interest=D(100), fee=D(0),
            )
        )  # fmt: skip
    found = world.estimates.estimate(VIEWER)
    interest = line(found, world, "expense.loan_interest")
    assert (interest.receipts, interest.usual) == (100, 0)
    whole = found.total(JULY, "expense")
    with world.factory.begin() as session:
        # the last one, not linked yet, is still its interest: the 254.96 of the
        # payment less its principal, and not all of it every month
        last = session.scalars(select(m.LoanPaymentLink).where(m.LoanPaymentLink.seq == 7)).one()
        session.get_one(m.Movement, last.movement_id).amount = D("-254.96")
        session.delete(last)
    left = world.estimates.estimate(VIEWER).total(JULY, "expense")
    assert whole - 20 < left < whole
    with world.factory.begin() as session:
        session.get_one(m.Loan, 1).include_in_forecast = True
    found = world.estimates.estimate(VIEWER)
    assert line(found, world, "expense.loan_interest").receipts != 100
    assert found.principal(JULY) > 0


def test_a_name_that_pays_and_is_paid(world: World) -> None:
    """A yearly insurance of the employer: the salary of the month is not shown as yearly."""
    for on in ("2023-06-20", "2024-06-20"):
        world.add(on, "-120", "expense.insurance", "Demo Employer")
    estimates = world.estimates
    budget = BudgetService(
        world.factory, secret=SECRET, estimates=estimates,
        categories=Categories(world.factory), today=lambda: TODAY,
    )  # fmt: skip
    income: tuple[str, Direction] = ("income.salary", "income")
    expense: tuple[str, Direction] = ("expense.insurance", "expense")
    for (key, side), expected in ((income, ("2000.00", None)), (expense, ("120.00", "10.00"))):
        ident = world.categories[key]
        [pending] = budget.category(VIEWER, TODAY, ident, side)["pending"]
        assert (pending["amount"], pending["monthly"]) == expected


def test_who_asks_at_the_same_time_waits_for_one_calculation(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The estimate, the pace and the series share it."""
    calls: list[date] = []

    def slow(data: EstimateInput) -> Analysis:
        calls.append(data.today)
        time.sleep(0.2)
        return analyse(data)

    monkeypatch.setattr("app.budget.estimates.analyse", slow)
    estimates = world.estimates
    asked: list[Callable[[], object]] = [
        lambda: estimates.estimate(VIEWER),
        lambda: estimates.pace(VIEWER, TODAY),
        lambda: estimates.series(VIEWER),
    ] * 3
    with ThreadPoolExecutor(len(asked)) as pool:
        assert all(x.result() is not None for x in [pool.submit(f) for f in asked])
    assert calls == [TODAY]


def test_the_conservative_and_planned_scenarios_do_not_change(world: World) -> None:
    """Only the loan is planned: 554.60 less each month, and the deposit in August."""
    loan_and_deposit(world)
    data = ForecastService(world.factory, secret=SECRET, today=lambda: TODAY).scenarios(VIEWER)
    cash = D(data["liquidity"]) - 5000
    for k, point in enumerate(data["points"], start=1):
        value = cash - D("554.60") * k + (5000 if k >= 3 else 0)
        assert D(point["conservative"]) == D(point["planned"]) == value


def test_the_monthly_savings_are_those_of_the_budget(world: World) -> None:
    """2000 - 800 - 300 = 900, and 345.40 with the whole payment of the loan; with a window of
    twelve months and seven of history there is no projection, as before."""
    service = CashflowService(world.factory, today=lambda: TODAY)
    found = service.projection(SYSTEM_ACTOR, savings_window=3)
    assert found.monthly_savings == 900
    loan_and_deposit(world)
    shared = CashflowService(world.factory, today=lambda: TODAY, estimates=world.estimates)
    for each in (service, shared):
        found = each.projection(SYSTEM_ACTOR, savings_window=3)
        assert found.monthly_savings is not None
        assert abs(found.monthly_savings - D("345.40")) <= D("0.000001")
    assert service.projection(SYSTEM_ACTOR, savings_window=12).monthly_savings is None


def test_a_salary_paid_early_is_not_added_twice_to_the_forecast(world: World) -> None:
    """On the 21st the salary of the 28th is expected. It came on the 20th, linked to nothing: the
    balance has 2000 more and the month 2000 less to come. The only change is that the account
    is now loaded up to the 20th, so its 150 of food of the 10th are not expected any more."""
    world.today = date(2025, 6, 21)
    forecast = ForecastService(world.factory, secret=SECRET, today=lambda: world.today)
    before = [D(p["estimated"]) for p in forecast.scenarios(VIEWER)["points"]]
    world.add("2025-06-20", "2000", "income.salary", "Demo Employer")
    after = [D(p["estimated"]) for p in forecast.scenarios(VIEWER)["points"]]
    assert after == [x + 150 for x in before]
