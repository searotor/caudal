"""Support for the tests of internal transfers and charges (SPEC 6.6): the invented book of 6.6.7
built in the database, the statement of C as a CSV and a profile with ``otherwise: by_sign``."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy import select

from app.db import models as m
from tests.imports.cashflow_support import add_movements, category_ids
from tests.imports.service_support import ADMIN, Env, add_profile

D = Decimal

PROFILE = """\
schema: 1
name: Invented Bank M - statement by sign
kind: cash
file: {type: csv, delimiter: ";"}
table: {header: {row: 1}, order: ascending}
columns:
  date: "Date"
  external_id: "Ref"
  description: "Memo"
  counterparty: "Payee"
  amount: "Amount"
  balance: "Balance"
  currency: {const: "EUR"}
formats: {date: ["%Y-%m-%d"], decimal: ".", thousands: none}
amount: {mode: signed}
types: {otherwise: by_sign}
dedupe: [external_id]
cash:
  balance_check: true
"""

PROFILE_EXPLICIT = PROFILE.replace(
    "types: {otherwise: by_sign}",
    "types:\n  source: description\n  rules:\n    - {starts_with: 'sepa', type: withdrawal}\n"
    "  otherwise: by_sign",
).replace("Invented Bank M - statement by sign", "Invented Bank M - statement with a rule")

# The statement of C of 6.6.7: (name, date, amount). Rows are written in date order.
STATEMENT: list[tuple[str, str, str]] = [
    ("r1", "2025-03-03", "-1000.00"),
    ("r7", "2025-03-05", "-300.00"),
    ("r2", "2025-03-10", "-250.00"),
    ("r8", "2025-03-12", "-500.00"),
    ("r9", "2025-03-17", "-700.00"),
    ("r3", "2025-03-20", "80.00"),
    ("r4", "2025-03-25", "-99.99"),
    ("r5", "2025-03-28", "-500.00"),
    ("r6", "2025-03-29", "-40.00"),
]


def statement_csv(
    rows: list[tuple[str, str, str]] | None = None, *, memo: dict[str, str] | None = None
) -> bytes:
    """The CSV of the statement with a running balance that starts at zero."""
    lines = ["Date;Ref;Memo;Payee;Amount;Balance"]
    balance = D(0)
    for name, day, amount in rows if rows is not None else STATEMENT:
        balance += D(amount)
        text = (memo or {}).get(name, f"Invented memo {name}")
        lines.append(f"{day};{name.upper()};{text};Invented payee;{amount};{balance}")
    return ("\n".join(lines) + "\n").encode()


def build_book(env: Env) -> dict[str, int]:
    """Accounts C, A, F, S, a fund and the stored movements m1..m12 of 6.6.7 (no m11).

    Returns the ids by name: ``C A F S fund`` and ``m1 .. m12`` (equal to their number)."""
    with env.factory.begin() as s:
        inst = m.Institution(name="Test Bank")
        s.add(inst)
        s.flush()

        def account(name: str, kind: m.AccountType, cash: bool, **kw: Any) -> m.Account:
            row = m.Account(
                institution_id=inst.id, name=name, type=kind, currency="EUR",
                cash_tracking=cash, counts_as_liquidity=cash, **kw,
            )  # fmt: skip
            s.add(row)
            s.flush()
            return row

        c = account("C", m.AccountType.CURRENT, True)
        a = account("A", m.AccountType.SAVINGS, True)
        f = account("F", m.AccountType.FUND_ACCOUNT, False)
        sb = account("S", m.AccountType.BROKERAGE, False, settlement_account_id=c.id)
        fund = m.Instrument(
            isin="QZ0000000009", name="Qz Fund", kind="fund", asset_class="equity", currency="EUR"
        )
        s.add(fund)
        s.flush()
        ids = {"C": c.id, "A": a.id, "F": f.id, "S": sb.id, "fund": fund.id}
    cats = category_ids(env.factory)

    def leg(n: int, day: str, amount: str, **kw: Any) -> dict[str, Any]:
        mtype = "contribution" if D(amount) > 0 else "withdrawal"
        return {"id": n, "account": ids["A"], "type": mtype, "day": day, "amount": amount,
                "description": f"Stored memo m{n}", "counterparty": "Invented payee", **kw}  # fmt: skip

    def op(n: int, account: str, day: str, amount: str) -> dict[str, Any]:
        sign = "buy" if D(amount) < 0 else "sell"
        units = D(10) if sign == "buy" else D(-10)
        return {"id": n, "account": ids[account], "type": sign, "day": day, "amount": amount,
                "instrument_id": ids["fund"], "units": units, "price": abs(D(amount)) / 10,
                "description": f"Stored memo m{n}"}  # fmt: skip

    add_movements(
        env,
        [
            leg(1, "2025-03-04", "1000.00"),
            leg(2, "2025-03-12", "250.00"),
            leg(3, "2025-03-14", "250.00"),
            leg(4, "2025-03-21", "-80.00"),
            leg(5, "2025-03-25", "100.00"),
            leg(6, "2025-04-04", "500.00"),
            leg(7, "2025-03-29", "40.00", category_id=cats["income.refunds"],
                category_source=m.CategorySource.MANUAL),
            op(8, "F", "2025-03-07", "-300.00"),
            op(9, "S", "2025-03-12", "-500.00"),
            op(10, "F", "2025-03-18", "-700.00"),
            leg(12, "2025-03-19", "700.00"),
        ],
    )  # fmt: skip
    ids.update({f"m{n}": n for n in (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12)})
    return ids


def install_profile(env: Env, text: str = PROFILE) -> int:
    return add_profile(env, text)


def stored_rows(env: Env) -> list[dict[str, Any]]:
    """Every column of every stored movement, by id: to compare the book column by column."""
    with env.factory() as s:
        out = []
        for row in s.scalars(select(m.Movement).order_by(m.Movement.id)):
            out.append({c.key: getattr(row, c.key) for c in m.Movement.__table__.columns})  # type: ignore[attr-defined]
        return out


def match_rows(env: Env) -> list[m.MovementMatch]:
    with env.factory() as s:
        found = list(s.scalars(select(m.MovementMatch).order_by(m.MovementMatch.id)))
        s.expunge_all()
        return found


__all__ = [
    "ADMIN",
    "PROFILE",
    "PROFILE_EXPLICIT",
    "STATEMENT",
    "build_book",
    "install_profile",
    "match_rows",
    "statement_csv",
    "stored_rows",
]
