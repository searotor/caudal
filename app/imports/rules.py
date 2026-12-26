"""Movement rules of SPEC 4.3, shared by the manual entry and the profile importer.

Pure: no database. Each function returns violations as ``(code, field)`` pairs; the callers decide
how to report them (a ``MovementError`` in the manual entry, a row error in the preview). Codes
(closed list): ``E_REQUIRED``, ``E_FIELD_NOT_ALLOWED``, ``E_SIGN``, ``E_ZERO_AMOUNT``,
``E_RANGE``, ``E_SPLIT_RATIO``, ``E_CASH_EXTERNAL``, ``E_PAIR_INVALID``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Final

from app.core.types import CASH_PAIR_EARLY_DAYS, SPLIT_RATIO_MAX, MovementType

MT = MovementType
ZERO: Final = Decimal(0)
MAX_PAIR_DAYS: Final = 31
MATCH_EARLY_DAYS: Final = CASH_PAIR_EARLY_DAYS  # by hand, also without a value date

Violation = tuple[str, str | None]  # (code, field)


@dataclass(frozen=True, slots=True)
class MovementDraft:
    """The fields of a movement that SPEC 4.3 constrains."""

    type: MovementType
    has_instrument: bool
    units: Decimal | None = None
    price: Decimal | None = None
    amount: Decimal = ZERO
    amount_base: Decimal | None = None
    fee: Decimal | None = None
    tax: Decimal | None = None
    cost_override: Decimal | None = None
    cash_account_id: int | None = None
    has_peer: bool = False
    description: str | None = None
    split_from: int | None = None
    split_to: int | None = None


def _required(d: MovementDraft, out: list[Violation], *, instrument: bool) -> None:
    if instrument and not d.has_instrument:
        out.append(("E_REQUIRED", "instrument"))
    if not instrument and d.has_instrument:
        out.append(("E_FIELD_NOT_ALLOWED", "instrument"))


def _forbid(out: list[Violation], **fields: object) -> None:
    for name, value in fields.items():
        if value is not None:
            out.append(("E_FIELD_NOT_ALLOWED", name))


def check_movement(d: MovementDraft, *, cash_external: bool) -> list[Violation]:
    """Violations of the SPEC 4.3 table for one movement (empty list = valid).

    ``cash_external``: the movement's cash pocket is EXTERIOR (no ``cash_account_id``, no
    settlement account and the account does not track cash).
    """
    out: list[Violation] = []
    t = d.type
    amount = d.amount
    if d.price is not None and d.price <= 0:
        out.append(("E_RANGE", "price"))
    for name in ("fee", "tax", "cost_override"):
        value = getattr(d, name)
        if value is not None and value < 0:
            out.append(("E_RANGE", name))
    if d.cost_override is not None and not (
        (t is MT.ADJUSTMENT and d.units is not None and d.units > 0)
        or (t is MT.TRANSFER_IN and d.has_instrument and not d.has_peer)
    ):
        out.append(("E_FIELD_NOT_ALLOWED", "cost_override"))
    if t is not MT.SPLIT and (d.split_from is not None or d.split_to is not None):
        out.append(("E_FIELD_NOT_ALLOWED", "split_from"))

    if t in (MT.CONTRIBUTION, MT.WITHDRAWAL):
        _required(d, out, instrument=False)
        _forbid(out, units=d.units)
        _sign(out, amount, positive=t is MT.CONTRIBUTION)
        if cash_external:
            out.append(("E_CASH_EXTERNAL", "account_id"))
    elif t in (MT.BUY, MT.SELL):
        _required(d, out, instrument=True)
        if d.units is None:
            out.append(("E_REQUIRED", "units"))
        elif d.units == 0 or (d.units > 0) != (t is MT.BUY):
            out.append(("E_SIGN", "units"))
        if amount != 0 and (amount > 0) == (t is MT.BUY):
            out.append(("E_SIGN", "amount"))
    elif t in (MT.TRANSFER_IN, MT.TRANSFER_OUT):
        inward = t is MT.TRANSFER_IN
        if d.has_instrument:  # securities
            if d.units is None:
                out.append(("E_REQUIRED", "units"))
            elif d.units == 0 or (d.units > 0) != inward:
                out.append(("E_SIGN", "units"))
            if amount != 0:
                out.append(("E_RANGE", "amount"))
        else:  # cash between own pockets
            _forbid(out, units=d.units)
            _sign(out, amount, positive=inward)
            if cash_external:
                out.append(("E_CASH_EXTERNAL", "account_id"))
    elif t is MT.DIVIDEND:
        _required(d, out, instrument=True)
        _forbid(out, units=d.units)
        _sign(out, amount, positive=True)
    elif t is MT.INTEREST:
        _forbid(out, units=d.units)
        _sign(out, amount, positive=True)
    elif t in (MT.FEE, MT.TAX):
        if d.units is None:
            if amount == 0:
                out.append(("E_ZERO_AMOUNT", "amount"))
        else:
            if d.units >= 0:
                out.append(("E_SIGN", "units"))
            if not d.has_instrument:
                out.append(("E_REQUIRED", "instrument"))
            if amount > 0:
                out.append(("E_SIGN", "amount"))
    elif t is MT.ADJUSTMENT:
        if d.units is not None and d.units == 0:
            out.append(("E_ZERO_AMOUNT", "units"))
        if d.units is not None and not d.has_instrument:
            out.append(("E_REQUIRED", "instrument"))
        if not (d.description or "").strip():
            out.append(("E_REQUIRED", "description"))
    elif t is MT.SPLIT:
        _check_split(d, out)
    return out


def _sign(out: list[Violation], amount: Decimal, *, positive: bool) -> None:
    if amount == 0:
        out.append(("E_ZERO_AMOUNT", "amount"))
    elif (amount > 0) != positive:
        out.append(("E_SIGN", "amount"))


def _check_split(d: MovementDraft, out: list[Violation]) -> None:
    _required(d, out, instrument=True)
    if d.split_from is None:
        out.append(("E_REQUIRED", "split_from"))
    if d.split_to is None:
        out.append(("E_REQUIRED", "split_to"))
    for name in ("split_from", "split_to"):
        value = getattr(d, name)
        if value is not None and not 1 <= value <= SPLIT_RATIO_MAX:
            out.append(("E_SPLIT_RATIO", name))
    if d.split_from is not None and d.split_from == d.split_to:
        out.append(("E_SPLIT_RATIO", "split_to"))
    _forbid(
        out,
        units=d.units,
        price=d.price,
        fee=d.fee,
        tax=d.tax,
        cost_override=d.cost_override,
        cash_account_id=d.cash_account_id,
    )
    if d.amount != 0:
        out.append(("E_RANGE", "amount"))
    if d.amount_base not in (None, ZERO):
        out.append(("E_RANGE", "amount_base"))
    if d.has_peer:
        out.append(("E_FIELD_NOT_ALLOWED", "transfer_peer_id"))


# --------------------------------------------------------------------------- pairing


@dataclass(frozen=True, slots=True)
class PairLeg:
    type: MovementType
    has_instrument: bool
    units: Decimal | None
    amount: Decimal
    currency: str
    day: date
    value_day: date | None = None  # cash: also compared (0.1.0.dev10)


def transfer_days(
    out_trade: date,
    out_value: date | None,
    in_trade: date,
    in_value: date | None,
    max_days: int,
    early_days: int,
) -> int | None:
    """How many days apart the two sides of a cash transfer are, or None if they do not pair.

    By trade date the entry is at most ``max_days`` after the exit and at most
    ``CASH_PAIR_EARLY_DAYS`` before it. An entry dated before its exit needs either a value date
    that puts it in order (a bank that books the exit late usually keeps the value date) or a
    pair made by hand (``early_days``). The days are the nearest of the trade and value dates
    that are in order, else how many days early the entry is (0.1.0.dev10)."""
    gap = (in_trade - out_trade).days
    if gap > max_days or -gap > CASH_PAIR_EARLY_DAYS:
        return None
    outs = {out_trade} | ({out_value} if out_value is not None else set())
    ins = {in_trade} | ({in_value} if in_value is not None else set())
    ordered = [(i - o).days for o in outs for i in ins if 0 <= (i - o).days <= max_days]
    if ordered:
        return min(ordered)
    if 0 < -gap <= early_days:
        return -gap
    return None


def pairing_error(a: PairLeg, b: PairLeg) -> str | None:
    """Why ``a`` and ``b`` cannot be paired transfers (SPEC 4.2 pairing rules), or ``None``.

    One ``transfer_out`` and one ``transfer_in`` of the same kind (both securities or both cash);
    cash: ``amount_out = -amount_in`` in the same currency; securities: units leave and arrive.
    Dates: securities, the entry not before the exit and at most 31 days later; cash, the same
    comparing also the value dates, or the entry up to ``MATCH_EARLY_DAYS`` before the exit.
    The code says which rule fails (0.1.0.dev10): E_PAIR_TYPES, E_PAIR_KIND, E_PAIR_UNITS,
    E_PAIR_CURRENCY, E_PAIR_AMOUNT or E_PAIR_DATES.
    """
    if {a.type, b.type} != {MT.TRANSFER_OUT, MT.TRANSFER_IN}:
        return "E_PAIR_TYPES"
    out, inn = (a, b) if a.type is MT.TRANSFER_OUT else (b, a)
    if out.has_instrument != inn.has_instrument:
        return "E_PAIR_KIND"
    if out.has_instrument:
        if not (
            out.units is not None and out.units < 0 and inn.units is not None and inn.units > 0
        ):
            return "E_PAIR_UNITS"
        if inn.day < out.day or inn.day - out.day > timedelta(days=MAX_PAIR_DAYS):
            return "E_PAIR_DATES"
        return None
    if out.currency != inn.currency:
        return "E_PAIR_CURRENCY"
    if out.amount != -inn.amount:
        return "E_PAIR_AMOUNT"
    days = transfer_days(
        out.day, out.value_day, inn.day, inn.value_day, MAX_PAIR_DAYS, MATCH_EARLY_DAYS
    )
    if days is None:
        return "E_PAIR_DATES"
    return None
