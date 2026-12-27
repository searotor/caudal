"""Reconciliation against declared positions (SPEC 5.7) and opening positions (SPEC 6.3)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from app.core.calc.engine import Calculator
from app.core.calc.flags import Flag
from app.core.calc.model import (
    DeclaredLine,
    DeclaredSnapshot,
    FxSeries,
    MovementRow,
    PriceSeries,
    ReconciliationLine,
    ReconciliationReport,
    Tolerances,
)
from app.core.calc.numeric import MONEY_SCALE, UNITS_SCALE, ZERO, in_calc_context, q
from app.core.types import Money, MovementType


def _value_warning(
    calc: Calculator,
    line: DeclaredLine,
    instrument_currency: str | None,
    as_of: date,
    tol: Tolerances,
) -> bool:
    """Informative check: declared value vs declared units x P(f) (SPEC 5.7)."""
    if line.value is None or line.units is None or line.instrument_id is None:
        return False
    if instrument_currency is not None and instrument_currency != line.currency:
        return False  # different currencies: not comparable without a rate
    price, price_on, flags = calc.price_on(line.instrument_id, as_of)
    if flags & Flag.UNPRICED or price_on is None:
        return False
    return abs(line.value - line.units * price) > tol.value


@in_calc_context
def reconcile(
    snapshot: DeclaredSnapshot,
    calc: Calculator,
    tol: Tolerances,
    instrument_currencies: dict[int, str] | None = None,
) -> ReconciliationReport:
    """Compare a declared snapshot with the computed state at the close of `as_of`.

    A declared line without units (value only) cannot be compared in units: its status is `ok`
    and only the informative value check applies. `instrument_currencies` (optional) lets the
    value check skip lines declared in a currency other than the instrument's.
    """
    account_id, as_of = snapshot.account_id, snapshot.as_of
    currencies = instrument_currencies or {}
    lines: list[ReconciliationLine] = []
    status: Literal["ok", "diff", "missing_in_ledger", "missing_in_file"]
    declared_instruments: set[int] = set()
    declared_cash: set[str] = set()
    for line in snapshot.lines:
        if line.instrument_id is not None:
            declared_instruments.add(line.instrument_id)
            computed = calc.units(account_id, line.instrument_id, as_of)
            warn = _value_warning(calc, line, currencies.get(line.instrument_id), as_of, tol)
            if line.units is None:
                status = "ok"
            elif computed == 0 and line.units != 0:
                status = "missing_in_ledger"
            else:
                status = "ok" if abs(line.units - computed) <= tol.units else "diff"
            lines.append(
                ReconciliationLine(
                    line.instrument_id,
                    line.currency,
                    line.units,
                    computed,
                    None,
                    None,
                    status,
                    warn,
                )
            )
        else:
            declared_cash.add(line.currency)
            balance = line.value if line.value is not None else line.units
            computed_cash = calc.cash_balance(account_id, line.currency, as_of)
            if balance is None:  # pragma: no cover - excluded by the table CHECK
                status = "ok"
            elif not calc.has_cash_pocket(account_id, line.currency, as_of) and balance != 0:
                status = "missing_in_ledger"
            else:
                status = "ok" if abs(balance - computed_cash) <= tol.cash else "diff"
            lines.append(
                ReconciliationLine(
                    None, line.currency, None, None, balance, computed_cash, status, False
                )
            )
    if snapshot.complete:
        for instrument_id in calc.position_instruments(account_id):
            if instrument_id in declared_instruments:
                continue
            computed = calc.units(account_id, instrument_id, as_of)
            if computed != 0:
                lines.append(
                    ReconciliationLine(
                        instrument_id,
                        currencies.get(instrument_id, ""),
                        None,
                        computed,
                        None,
                        None,
                        "missing_in_file",
                        False,
                    )
                )
        for currency in calc.cash_currencies(account_id):
            if currency in declared_cash:
                continue
            computed_cash = calc.cash_balance(account_id, currency, as_of)
            if computed_cash != 0:
                lines.append(
                    ReconciliationLine(
                        None, currency, None, None, None, computed_cash, "missing_in_file", False
                    )
                )
    return ReconciliationReport(account_id, as_of, lines, all(x.status == "ok" for x in lines))


def opening_cost_estimated(line: DeclaredLine) -> bool:
    """True if the opening lot of `line` gets `W_OPENING_COST_ESTIMATED` (no declared cost)."""
    return line.instrument_id is not None and line.cost is None


@in_calc_context
def opening_from_snapshot(
    snapshot: DeclaredSnapshot,
    prices: PriceSeries,
    *,
    base_currency: str | None = None,
    fx: FxSeries | None = None,
) -> list[MovementRow]:
    """Opening `adjustment` movements for a snapshot (SPEC 6.3 step 3).

    One adjustment per line dated `as_of`: instrument lines with declared units > 0 and
    `cost_override` = declared cost, else declared value, else units x price (line price or
    the last price on or before `as_of`); cash lines with the declared balance as `amount`.
    The rows are not persisted yet, so they carry placeholder ids -1, -2, ... (never valid
    database ids) and no peer. The caller sets `origin = 'reconciliation'`, the description and
    the `W_OPENING_COST_ESTIMATED` warning (see `opening_cost_estimated`), and only calls this
    for accounts without movements before `as_of`.

    `cost_override` is in the base currency: a line in another currency needs `base_currency`
    and `fx` (raises ValueError otherwise).
    """
    out: list[MovementRow] = []
    for line in snapshot.lines:
        if line.instrument_id is not None:
            if line.units is None or line.units <= 0:
                continue
            price = line.price
            if price is None:
                found = prices.last_on_or_before(line.instrument_id, snapshot.as_of)
                price = None if found is None else found[1]
            if line.cost is not None:
                cost: Decimal = line.cost
            elif line.value is not None:
                cost = line.value
            elif price is not None:
                cost = line.units * price
            else:
                cost = ZERO
            cost = q(_to_base(cost, line.currency, snapshot.as_of, base_currency, fx), MONEY_SCALE)
            out.append(
                _adjustment(
                    -(len(out) + 1), snapshot, line, q(line.units, UNITS_SCALE), price, ZERO, cost
                )
            )
        else:
            balance = line.value if line.value is not None else line.units
            if balance is None or balance == 0:
                continue
            out.append(
                _adjustment(
                    -(len(out) + 1), snapshot, line, None, None, q(balance, MONEY_SCALE), None
                )
            )
    return out


def _to_base(
    amount: Money, currency: str, on: date, base_currency: str | None, fx: FxSeries | None
) -> Money:
    """Without `base_currency` the line is taken as already in the base currency."""
    if base_currency is None or currency == base_currency:
        return amount
    if fx is None:
        raise ValueError("fx is required for a line in a currency other than the base")
    return amount * fx.to_base(currency, on)[1]


def _adjustment(
    placeholder_id: int,
    snapshot: DeclaredSnapshot,
    line: DeclaredLine,
    units: Decimal | None,
    price: Decimal | None,
    amount: Money,
    cost: Money | None,
) -> MovementRow:
    return MovementRow(
        id=placeholder_id,
        account_id=snapshot.account_id,
        instrument_id=line.instrument_id,
        type=MovementType.ADJUSTMENT,
        trade_date=snapshot.as_of,
        seq=-placeholder_id - 1,
        units=units,
        price=price,
        amount=amount,
        currency=line.currency,
        amount_base=None,
        fee=None,
        tax=None,
        cost_override=cost,
        cash_account_id=None,
        transfer_peer_id=None,
    )
