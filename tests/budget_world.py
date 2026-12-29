"""An invented household of 26 months for the screens of the budget: a salary, bills on their
day, daily purchases that vary, and two Decembers that cost more (SPEC 16.3.14). It is the one of
the captures of the manual. Every name and amount is made up; nothing is random."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.calc.cashflow import add_months
from app.db import models as m

TODAY = date(2026, 11, 18)
FIRST = date(2024, 10, 1)
# category, who is paid, days of the month and what is spent in each of the last six months
DAILY = (
    ("expense.food.groceries", "Mercado Ejemplo", (3, 9, 15, 24), (372, 391, 365, 402, 398, 386)),
    ("expense.leisure", "Cine Muestra", (6, 20), (95, 120, 142, 84, 79, 92)),
    ("expense.transport.fuel", "Gasolinera Demo", (4, 19), (118, 109, 131, 122, 116, 113)),
    ("expense.shopping", "Moda Demo", (7, 22), (45, 96, 60, 88, 102, 74)),
    ("expense.health", "Farmacia Demo", (5, 21), (38, 52, 44, 61, 40, 55)),
)
BILLS = (  # day, category, who and how much in the last six months
    (2, "expense.housing.rent_mortgage", "Inmobiliaria Ficticia", (720,) * 6),
    (3, "expense.insurance.home", "Seguros Ejemplo", (45,) * 6),
    (24, "expense.housing.utilities", "Eléctrica Demo", (85, 97, 104, 102, 91, 95)),
)
NOW = (  # November, so far
    (3, "expense.food.groceries", "Mercado Ejemplo", 98),
    (9, "expense.food.groceries", "Súper Inventado", 71),
    (15, "expense.food.groceries", "Mercado Ejemplo", 93),
    (6, "expense.leisure", "Cine Muestra", 38),
    (8, "expense.leisure", "Bar Demo", 47),
    (14, "expense.leisure", "Casa Ficticia", 58),
    (4, "expense.transport.fuel", "Gasolinera Demo", 45),
    (7, "expense.shopping", "Moda Demo", 35),
    (5, "expense.health", "Farmacia Demo", 12),
    (2, "expense.housing.rent_mortgage", "Inmobiliaria Ficticia", 720),
    (3, "expense.insurance.home", "Seguros Ejemplo", 45),
    (16, None, "Quiosco Muestra", 9),
    (17, None, "Bar Demo", 15),
)
DECEMBER = (  # both years
    (5, "expense.gifts_donations", "Juguetería Demo", 180),
    (12, "expense.insurance.vehicle", "Autos Ejemplo Seguros", 221),
    (21, "expense.food.groceries", "Súper Inventado", 90),
)
# not foreseen, and not of the categories of every month
ONCE = (date(2026, 3, 17), "expense.shopping", "Electro Ficticio", 640)


def add_household(session: Session) -> None:
    session.add(m.Institution(id=1, name="Banco Inventado"))
    session.flush()
    for ident, name in ((1, "Cuenta del hogar"), (2, "Tarjeta")):
        session.add(
            m.Account(
                id=ident,
                institution_id=1,
                name=name,
                currency="EUR",
                type=m.AccountType.CURRENT if ident == 1 else m.AccountType.CREDIT_CARD,
                cash_tracking=True,
                counts_as_liquidity=ident == 1,
                track_cashflow=True,
            )
        )
    keys = dict(session.execute(select(m.Category.system_key, m.Category.id)).all())
    current = TODAY.replace(day=1)
    rows: list[tuple[date, Decimal, str | None, str]] = []
    month = FIRST
    while month < current:
        at = (month.year * 12 + month.month) % 6
        rows.append((month.replace(day=1), Decimal(2650), "income.salary", "Empresa Ficticia"))
        for key, who, days, spent in DAILY:
            for k, day in enumerate(days):
                share = Decimal(spent[at]) / len(days) + (Decimal("3.5") if k % 2 else -4)
                rows.append((month.replace(day=day), -share.quantize(Decimal("0.01")), key, who))
        for day, key, who, amounts in BILLS:
            rows.append((month.replace(day=day), -Decimal(amounts[at]), key, who))
        if month.month == 12:
            rows += [(month.replace(day=d), -Decimal(v), k, w) for d, k, w, v in DECEMBER]
        month = add_months(month, 1)
    rows.append((ONCE[0], -Decimal(ONCE[3]), ONCE[1], ONCE[2]))
    rows.append((current, Decimal(2650), "income.salary", "Empresa Ficticia"))
    rows += [(current.replace(day=d), -Decimal(v), k, w) for d, k, w, v in NOW]
    for seq, (on, amount, key, who) in enumerate(sorted(rows, key=lambda x: x[0]), start=1):
        card = key is not None and key.startswith("expense.shopping")
        session.add(
            m.Movement(
                account_id=2 if card else 1,
                type=m.MovementType.CONTRIBUTION if amount > 0 else m.MovementType.WITHDRAWAL,
                trade_date=on,
                amount=amount,
                currency="EUR",
                seq=seq,
                origin=m.MovementOrigin.MANUAL,
                category_id=None if key is None else keys[key],
                category_source=None if key is None else "manual",
                counterparty=who,
                description=who,
            )
        )
