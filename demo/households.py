"""Invented households for the budget tests (stage 3, SPEC 16.3.2 to 16.3.4).

Standard library only, fully determined by the arguments. Every holder, account, counterparty and
amount here is fictitious: nothing comes from a real statement, bank or household. The same seed
and options always give the same data. Amounts are Decimal with two decimals, and no movement is
dated after `as_of`. The true recurring charges, extraordinary expenses and special months are
returned next to the movements, so the tests can check the budget against them.

Use from the repository root with `importlib` (demo/ is not a package), as the other demo modules.
"""

from __future__ import annotations

import calendar
import random
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any

MONTH_CHOICES = (2, 4, 8, 14, 30)
INCOME_CHOICES = ("salary12", "salary14_separate", "salary14_summed", "self_employed", "pension")
DEFAULT_AS_OF = date(2025, 12, 31)
STALE_DAYS = 10
OPTIONS = frozenset({"as_of", "income", "accounts", "specials", "stale", "rent"})
SPECIAL_MONTHS = (8, 12)
SALARY_DAY = 26
EXTRA_PAY_DAYS = (20, 20)  # June and December (the two extra pays of a 14-pay salary)
EXTRA_PAY_MONTHS = (6, 12)
PURCHASES_A_MONTH = (20, 120)  # the level of each household
PURCHASES_VARY = 25  # per cent, up or down, each month

# SPEC 4.2 category codes. The six purchase categories are the ones every household uses.
CATEGORIES = (
    "expense.food.groceries",
    "expense.food.restaurants",
    "expense.transport.fuel",
    "expense.transport.public_transport",
    "expense.shopping",
    "expense.health",
)
PURCHASE_COUNTERPARTY = {
    "expense.food.groceries": "QZ Market Demo",
    "expense.food.restaurants": "Restaurante Demo Sol",
    "expense.transport.fuel": "Gasolinera Demo Norte",
    "expense.transport.public_transport": "Transporte Demo Metro",
    "expense.shopping": "Moda Demo SL",
    "expense.health": "Farmacia Demo",
}
SALARY_PAYER = "Empleador Demo"
CLIENT = "Cliente Demo"
PENSION_PAYER = "Organismo Demo Pensiones"
TRAVEL = "Viajes Demo Sur"
REPAIRS = "Reparacion Demo Hogar"
UTILITY = "expense.housing.utilities"

# Bills that every household with recurring charges has: a monthly bill whose amount varies, and a
# monthly subscription that raises its price once inside the history.
VARIABLE_BILL = ("Recibo Demo Agua", "monthly", UTILITY)
PRICE_RISE = ("Streaming Ficticio SL", "monthly", "expense.leisure.subscriptions")
# The rent or housing payment that two thirds of the households have, besides those bills.
RENT = ("Alquiler Demo Vivienda", "monthly", "expense.housing.rent_mortgage")
RENT_CENTS = (40000, 110000)
RENT_DAY = 3  # it moves up to 2 days: always in the first 5
# The rest of the bills, drawn at random (3 to 8 bills in total, without the rent).
OTHER_BILLS = (
    ("Recibo Demo Internet", "monthly", UTILITY),
    ("Recibo Demo Gas", "quarterly", UTILITY),
    ("Recibo Demo Comunidad", "quarterly", "expense.housing.community_fees"),
    ("Seguro Demo Hogar", "annual", "expense.insurance"),
    ("Seguro Demo Vehiculo", "annual", "expense.insurance"),
    ("Impuesto Demo Vehiculo", "annual", "expense.taxes"),
)
COUNTERPARTIES = frozenset(
    [
        *PURCHASE_COUNTERPARTY.values(),
        SALARY_PAYER,
        CLIENT,
        PENSION_PAYER,
        TRAVEL,
        REPAIRS,
        VARIABLE_BILL[0],
        PRICE_RISE[0],
        RENT[0],
        *(name for name, _, _ in OTHER_BILLS),
    ]
)
ACCOUNT_NAMES = ("Cuenta corriente conjunta", "Tarjeta de crédito")


@dataclass(frozen=True)
class Account:
    id: int
    name: str
    last_date: date  # no movement of this account is dated after it


@dataclass(frozen=True)
class Movement:
    account: int
    trade_date: date
    description: str
    counterparty: str
    category: str
    amount: Decimal  # two decimals; negative for expenses
    kind: str  # income, extra_pay, recurring, purchase, extraordinary or special


@dataclass(frozen=True)
class Recurring:
    counterparty: str
    periodicity: str  # monthly, quarterly or annual
    day: int  # the fixed day of the month; each charge moves up to 3 days from it
    variable: bool
    price_rise: bool
    charges: tuple[Movement, ...]


@dataclass(frozen=True)
class Household:
    seed: int
    months: int
    as_of: date
    income: str
    accounts: tuple[Account, ...]
    movements: tuple[Movement, ...]
    categories: tuple[str, ...]
    recurring: tuple[Recurring, ...]
    purchases_a_month: int  # its level; each month is within PURCHASES_VARY per cent of it
    extraordinary: tuple[Movement, ...]
    special_months: tuple[int, ...]
    specials: tuple[Movement, ...]


def _money(cents: int) -> Decimal:
    return Decimal(cents).scaleb(-2)


def _scale(cents: int, hundredths: int) -> int:
    """cents * hundredths / 100, rounded to the cent with ROUND_HALF_EVEN."""
    scaled = (Decimal(cents) * Decimal(hundredths) / Decimal(100)).quantize(
        Decimal(1), rounding=ROUND_HALF_EVEN
    )
    return int(scaled)


def _month_add(first: date, k: int) -> date:
    years, index = divmod(first.month - 1 + k, 12)
    return date(first.year + years, index + 1, 1)


@dataclass
class _Window:
    rng: random.Random
    as_of: date
    firsts: tuple[date, ...]  # the first day of every month of the history
    two_accounts: bool
    cutoff: date | None  # the second account has no movement after this day

    def last_day(self, first: date) -> int:
        """Last day of the month that is inside the history (today for the current month)."""
        days = calendar.monthrange(first.year, first.month)[1]
        if first == self.as_of.replace(day=1):
            return min(days, self.as_of.day)
        return days

    def day_of(self, first: date, day: int) -> date:
        return date(first.year, first.month, min(max(day, 1), self.last_day(first)))

    def account_for(self, day: date) -> int:
        account = self.rng.choice((1, 2)) if self.two_accounts else 1
        if account == 2 and self.cutoff is not None and day > self.cutoff:
            return 1
        return account


def _salary(win: _Window, base: int, pays: str) -> list[Movement]:
    out: list[Movement] = []
    for first in win.firsts:
        extra = pays != "salary12" and first.month in EXTRA_PAY_MONTHS
        day = win.day_of(first, SALARY_DAY)
        if day > win.as_of:
            continue
        if extra and pays == "salary14_summed":
            amount = base * 2
            description = "Nomina mensual con paga extra"
        else:
            amount = base
            description = "Nomina mensual"
        out.append(
            Movement(1, day, description, SALARY_PAYER, "income.salary", _money(amount), "income")
        )
        if extra and pays == "salary14_separate":
            paid = win.day_of(first, EXTRA_PAY_DAYS[0])
            if paid <= win.as_of:
                out.append(
                    Movement(
                        1,
                        paid,
                        "Paga extra",
                        SALARY_PAYER,
                        "income.salary",
                        _money(base),
                        "extra_pay",
                    )
                )
    return out


def _self_employed(win: _Window) -> list[Movement]:
    out: list[Movement] = []
    for first in win.firsts:
        for _ in range(win.rng.randint(0, 2)):
            cents = win.rng.randint(30000, 250000)
            day = date(first.year, first.month, win.rng.randint(1, win.last_day(first)))
            out.append(
                Movement(
                    win.account_for(day),
                    day,
                    "Factura cliente",
                    CLIENT,
                    "income.self_employment",
                    _money(cents),
                    "income",
                )
            )
    return out


def _pension(win: _Window) -> list[Movement]:
    base = win.rng.randint(80000, 160000)
    out: list[Movement] = []
    for first in win.firsts:
        day = win.day_of(first, 1)
        if day <= win.as_of:
            out.append(
                Movement(
                    1,
                    day,
                    "Pension mensual",
                    PENSION_PAYER,
                    "income.pension_benefits",
                    _money(base),
                    "income",
                )
            )
    return out


def _recurring(
    win: _Window, counterparty: str, periodicity: str, category: str, *, variable: bool, rise: bool
) -> Recurring:
    rng = win.rng
    base_day = rng.randint(1, 28)
    base = {"monthly": 2000, "quarterly": 6000, "annual": 30000}[periodicity]
    base = rng.randint(base, base * 4)
    phase = rng.randrange(12)
    rise_index = rng.randint(1, len(win.firsts) - 1) if rise else None
    rise_pct = rng.randint(3, 10)
    charges: list[Movement] = []
    for index, first in enumerate(win.firsts):
        if periodicity == "quarterly" and index % 3 != phase % 3:
            continue
        if periodicity == "annual" and index % 12 != phase:
            continue
        cents = base
        if rise_index is not None and index >= rise_index:
            cents = _scale(base, 100 + rise_pct)
        if variable:
            cents = _scale(base, rng.randint(60, 140))
        day = win.day_of(first, base_day + rng.randint(-3, 3))
        if day > win.as_of:
            continue
        charges.append(
            Movement(
                1,
                day,
                f"Recibo {counterparty}",
                counterparty,
                category,
                _money(-cents),
                "recurring",
            )
        )
    return Recurring(counterparty, periodicity, base_day, variable, rise, tuple(charges))


def _recurring_bills(win: _Window, count: int) -> list[Recurring]:
    pool = list(OTHER_BILLS)
    win.rng.shuffle(pool)
    chosen = [(*VARIABLE_BILL, True, False), (*PRICE_RISE, False, True)]
    chosen += [(*bill, False, False) for bill in pool[: count - 2]]
    return [
        _recurring(win, name, periodicity, category, variable=variable, rise=rise)
        for name, periodicity, category, variable, rise in chosen
    ]


def _rent(win: _Window) -> Recurring:
    """The same amount every month, in its first 5 days."""
    counterparty, periodicity, category = RENT
    amount = _money(-win.rng.randint(*RENT_CENTS))
    charges = [
        Movement(1, day, f"Recibo {counterparty}", counterparty, category, amount, "recurring")
        for first in win.firsts
        if (day := date(first.year, first.month, RENT_DAY + win.rng.randint(-2, 2))) <= win.as_of
    ]
    return Recurring(counterparty, periodicity, RENT_DAY, False, False, tuple(charges))


def _purchases(win: _Window, level: int) -> list[Movement]:
    out: list[Movement] = []
    for first in win.firsts:
        share = 100 + win.rng.randint(-PURCHASES_VARY, PURCHASES_VARY)
        for _ in range(_scale(level, share)):
            category = win.rng.choice(CATEGORIES)
            day = date(first.year, first.month, win.rng.randint(1, win.last_day(first)))
            cents = win.rng.randint(200, 15000)
            counterparty = PURCHASE_COUNTERPARTY[category]
            out.append(
                Movement(
                    win.account_for(day),
                    day,
                    f"Compra en {counterparty}",
                    counterparty,
                    category,
                    _money(-cents),
                    "purchase",
                )
            )
    return out


def _extraordinary(win: _Window, months: int) -> list[Movement]:
    """Up to three extraordinary expenses per (possibly partial) year of history."""
    years = (months + 11) // 12
    count = sum(win.rng.randint(0, 3) for _ in range(years))
    out: list[Movement] = []
    for _ in range(count):
        first = win.rng.choice(win.firsts)
        day = date(first.year, first.month, win.rng.randint(1, win.last_day(first)))
        cents = win.rng.randint(20000, 300000)
        out.append(
            Movement(
                win.account_for(day),
                day,
                "Gasto extraordinario",
                REPAIRS,
                "expense.housing.maintenance",
                _money(-cents),
                "extraordinary",
            )
        )
    return sorted(out, key=_order)


def _specials(win: _Window) -> list[Movement]:
    out: list[Movement] = []
    for first in win.firsts:
        if first.month not in SPECIAL_MONTHS:
            continue
        day = date(first.year, first.month, win.rng.randint(1, win.last_day(first)))
        cents = win.rng.randint(30000, 120000)
        out.append(
            Movement(
                1,
                day,
                "Gasto de temporada",
                TRAVEL,
                "expense.leisure.travel",
                _money(-cents),
                "special",
            )
        )
    return out


def _order(movement: Movement) -> tuple[date, int, str, str, Decimal]:
    return (
        movement.trade_date,
        movement.account,
        movement.description,
        movement.counterparty,
        movement.amount,
    )


def household(seed: int, months: int, **options: Any) -> Household:
    """One invented household with `months` months of history ending on `as_of`.

    Options (all optional; the rest is drawn from the seed):
    - as_of: the last day of the history (default 2025-12-31);
    - income: one of INCOME_CHOICES;
    - accounts: 1 or 2;
    - specials: True for August and December special spending;
    - rent: True for a monthly rent or housing payment (two thirds of the households);
    - stale: True when the second account has no data in the last STALE_DAYS days (needs 2 accounts).
    """
    unknown = set(options) - OPTIONS
    if unknown:
        raise ValueError(f"unknown options: {sorted(unknown)}")
    if months not in MONTH_CHOICES:
        raise ValueError("months must be 2, 4, 8, 14 or 30")
    rng = random.Random(f"household:{seed}:{months}")
    as_of: date = options.get("as_of", DEFAULT_AS_OF)
    income = options["income"] if "income" in options else rng.choice(INCOME_CHOICES)
    if income not in INCOME_CHOICES:
        raise ValueError(f"unknown income: {income}")
    account_count = options["accounts"] if "accounts" in options else rng.choice((1, 2))
    if account_count not in (1, 2):
        raise ValueError("accounts must be 1 or 2")
    drawn_stale = rng.random() < 0.5
    stale = options.get("stale", account_count == 2 and drawn_stale)
    if stale and account_count == 1:
        raise ValueError("stale needs two accounts")
    specials = options["specials"] if "specials" in options else rng.random() < 0.5
    bills = rng.randint(3, 8)

    first_month = _month_add(as_of.replace(day=1), 1 - months)
    firsts = tuple(_month_add(first_month, k) for k in range(months))
    cutoff = as_of - timedelta(days=STALE_DAYS) if stale else None
    win = _Window(rng, as_of, firsts, account_count == 2, cutoff)

    base_income = rng.randint(140000, 320000)
    if income.startswith("salary"):
        pays = income
        incomes = _salary(win, base_income, pays)
    elif income == "self_employed":
        incomes = _self_employed(win)
    else:
        incomes = _pension(win)
    recurring = _recurring_bills(win, bills)
    rent = rng.randrange(3) < 2
    if options.get("rent", rent):
        recurring.append(_rent(win))
    level = rng.randint(*PURCHASES_A_MONTH)
    purchases = _purchases(win, level)
    extraordinary = _extraordinary(win, months)
    specials_list = _specials(win) if specials else []

    movements = [
        *incomes,
        *(m for r in recurring for m in r.charges),
        *purchases,
        *extraordinary,
        *specials_list,
    ]
    accounts = (
        Account(1, ACCOUNT_NAMES[0], as_of),
        Account(2, ACCOUNT_NAMES[1], cutoff or as_of) if account_count == 2 else None,
    )
    return Household(
        seed=seed,
        months=months,
        as_of=as_of,
        income=income,
        accounts=tuple(a for a in accounts if a is not None),
        movements=tuple(sorted(movements, key=_order)),
        categories=CATEGORIES,
        recurring=tuple(recurring),
        purchases_a_month=level,
        extraordinary=tuple(extraordinary),
        special_months=SPECIAL_MONTHS if specials else (),
        specials=tuple(specials_list),
    )


def sample(n: int, seed: int) -> list[Household]:
    """`n` households that go round the 25 combinations of months and income in turn."""
    combos = [(m, i) for m in MONTH_CHOICES for i in INCOME_CHOICES]
    out: list[Household] = []
    for k in range(n):
        months, income = combos[k % len(combos)]
        child = random.Random(f"sample:{seed}:{k}").getrandbits(32)
        out.append(household(child, months, income=income))
    return out
