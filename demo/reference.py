#!/usr/bin/env python3
"""Reference oracle for the invented demo ledger (SPEC 4.3, 5.2-5.6 and 5.4 bis; phase 1 criterion 4).

This module is an independent, deliberately simple implementation. It reads only the canonical
ledger dict described in demo/LEDGER_FORMAT.md, uses Decimal everywhere (never float) and does
not import anything from the application. It walks every calendar day, keeps the units of each
position and the balance of each cash box, and derives the external flows of every scope from
the value legs of each movement (SPEC 5.2).

Pockets (SPEC 4.3 and 5.2):

- Position (account, instrument); cash box (account, its own currency); R_a, the results pocket of
  an account (value always 0); EXTERIOR (weight 0 in every scope).
- The cash box of a movement is the cash_account_id if given, else the settlement account if the
  account has one, else its own cash box if cash_tracking, else EXTERIOR.
- A result without an instrument (interest, fee, tax) stays in its cash box. If the box is
  EXTERIOR, it goes through R_a with a leg EXTERIOR <-> R_a.

Scopes and flows:

- Weights: household = 1 for every pocket except EXTERIOR; account a = 1 for its positions, its
  own cash box and R_a; instrument i = 1 for the positions of i in any account.
- A leg x -> y of value v >= 0 gives f = (w(y) - w(x)) * v in each scope. I_d is the sum of
  positive f on day d and O_d the sum of negative f (kept negative, as in SPEC 5.5).
- Value legs: contribution, withdrawal and adjustment (EXTERIOR <-> cash); buy and sell (cash <->
  position, base amount); securities transfer (position -> destination position, m = |units| x
  price of the exit, converted at the exit day); cash transfer (box -> box); dividend and
  interest with an instrument (position -> cash box, net amount); fee or tax with an instrument
  and no units (cash -> position of -amount); unit adjustment with negative units (position ->
  EXTERIOR at market value); unpaired transfer_in (EXTERIOR -> position at market value).
- Results without legs: fees and taxes without instrument in a cash box, interest without
  instrument, fees in units (position loses the value of the units).
- In transit (SPEC 5.2 and 5.3): from the exit day up to the day before arrival, the value m of
  a paired transfer is counted in the destination pocket, and the leg is attributed on the exit
  day. On the arrival day the units or cash enter the destination and the transit ends.

Conventions:

- Foreign currency (fx_rates, per_eur = units of currency per EUR, last date <= day): EUR value =
  native / per_eur(currency), with per_eur(EUR) = 1. Base amounts of movements are rounded with
  ROUND_HALF_EVEN to 4 decimals (SPEC 5.1). Valuations are not rounded until the output.
- Daily Modified Dietz with flows at the start of the day for inflows and at the end for
  outflows: r_d = (V_d - V_{d-1} - I_d - O_d) / (V_{d-1} + I_d), and 0 when the denominator is
  not positive (SPEC 5.5).
- XIRR (SPEC 5.6): actual/365. Newton from 0.1 with the SPEC convergence test; if it fails,
  bisection on [-0.9999, 1000]; null when there is no sign change (XirrNoSolution).
- FIFO (SPEC 5.4): transfers take the oldest lots; destination lots keep cost and acquisition
  date, with units q(u_in * taken_k / u_out, 8) and the last fragment taking the remainder.
  A transfer_in without pair creates a lot with cost_override. A fee or a unit adjustment
  consumes lots; the realized result of a fee in units is its market value minus the consumed
  cost (SPEC 5.4), a negative unit adjustment realizes nothing (coste retirado).
- Splits (SPEC 4.3 and 5.4): `split_from` old units become `split_to` new units. The position
  becomes ROUND_HALF_EVEN(units * to / from, 8); lot k (in FIFO order) gets the rounded cumulative
  target of lots 1..k minus that of lots 1..k-1, and keeps its cost and acquisition date. No
  value moves (no legs). A price dated before the split is divided by to / from when it values a
  later day, so the value is continuous. A split goes first within its day.
- Income and realized figures (SPEC 5.4 bis) use base amounts, scope membership (household: all;
  account: account_id; instrument: instrument_id) and trade_date within the period. "realized"
  is the sum of the realized results of sells and fees in units.

Anything outside this scope raises OracleError instead of guessing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from typing import Any

PRECISION = 50
MONEY = Decimal("0.0001")
UNITS = Decimal("0.00000001")
PRICE = Decimal("0.00000001")
RATE = Decimal("0.0000000001")
ZERO = Decimal(0)
ONE = Decimal(1)
EXTERIOR: tuple[str] = ("EXTERIOR",)
ANNUAL_DAYS = 365

# SPEC 4.3 order within a day (ties are broken by seq, then id).
PRIORITY = {
    "split": -1,
    "contribution": 0,
    "transfer_in": 1,
    "buy": 2,
    "dividend": 3,
    "interest": 4,
    "adjustment": 5,
    "sell": 6,
    "transfer_out": 7,
    "fee": 8,
    "tax": 9,
    "withdrawal": 10,
}


class OracleError(Exception):
    """The ledger contains something this reference does not model, or is inconsistent."""


def _q(value: Decimal, step: Decimal) -> Decimal:
    return value.quantize(step, rounding=ROUND_HALF_EVEN)


def _money(value: Decimal) -> Decimal:
    return _q(value, MONEY)


def _text(value: Decimal, step: Decimal) -> str:
    return format(_q(value, step) + ZERO, "f")


@dataclass(frozen=True)
class Mv:
    """A movement as read from the ledger file."""

    id: int
    account: int
    instrument: int | None
    type: str
    day: date
    seq: int
    units: Decimal | None
    price: Decimal | None
    amount: Decimal
    currency: str
    amount_base: Decimal | None
    fee: Decimal | None
    tax: Decimal | None
    cost_override: Decimal | None
    cash_account: int | None
    peer: int | None
    split_from: int | None = None
    split_to: int | None = None

    @property
    def sort_key(self) -> tuple[date, int, int, int]:
        return (self.day, PRIORITY[self.type], self.seq, self.id)


@dataclass
class _Lot:
    units: Decimal
    cost: Decimal
    acquired: date


@dataclass
class _Scope:
    kind: str  # household | account | instrument
    ref: int | None
    flows: dict[date, tuple[Decimal, Decimal]] = field(default_factory=dict)
    values: dict[date, Decimal] = field(default_factory=dict)


def _opt_dec(text: str | None) -> Decimal | None:
    return None if text is None else Decimal(text)


class _Book:
    """Everything the oracle needs from one ledger dict, read once."""

    def __init__(self, ledger: dict[str, Any]) -> None:
        if ledger["schema"] != 1:
            raise OracleError("unsupported ledger schema")
        self.base = ledger["base_currency"]
        self.seed = ledger["seed"]
        self.period_start = date.fromisoformat(ledger["period"]["start"])
        self.period_end = date.fromisoformat(ledger["period"]["end"])
        self.accounts = {a["id"]: a for a in ledger["accounts"]}
        self.instrument_ids = sorted(i["id"] for i in ledger["instruments"])
        self.instrument_currency = {i["id"]: i["currency"] for i in ledger["instruments"]}
        self.prices: dict[int, dict[date, Decimal]] = {
            int(key): {date.fromisoformat(day): Decimal(px) for day, px in rows}
            for key, rows in ledger["prices"].items()
        }
        self.fx_series: dict[str, list[tuple[date, Decimal]]] = {
            cur: sorted((date.fromisoformat(day), Decimal(rate)) for day, rate in rows)
            for cur, rows in ledger["fx_rates"].items()
        }
        self.movements = [
            Mv(
                id=raw["id"],
                account=raw["account_id"],
                instrument=raw["instrument_id"],
                type=raw["type"],
                day=date.fromisoformat(raw["trade_date"]),
                seq=raw["seq"],
                units=_opt_dec(raw["units"]),
                price=_opt_dec(raw["price"]),
                amount=Decimal(raw["amount"]),
                currency=raw["currency"],
                amount_base=_opt_dec(raw["amount_base"]),
                fee=_opt_dec(raw["fee"]),
                tax=_opt_dec(raw["tax"]),
                cost_override=_opt_dec(raw["cost_override"]),
                cash_account=raw["cash_account_id"],
                peer=raw["transfer_peer_id"],
                split_from=raw.get("split_from"),
                split_to=raw.get("split_to"),
            )
            for raw in ledger["movements"]
        ]
        self.by_id = {mv.id: mv for mv in self.movements}
        for mv in self.movements:
            _check_split_shape(mv)
            if mv.account not in self.accounts:
                raise OracleError("movement points to an unknown account")
            if mv.instrument is not None and mv.instrument not in self.instrument_currency:
                raise OracleError("movement points to an unknown instrument")

    def fx(self, currency: str, day: date) -> Decimal:
        """per_eur of `currency` on `day` (last rate dated <= day); EUR is 1."""
        if currency == self.base:
            return ONE
        last: Decimal | None = None
        for rate_day, rate in self.fx_series.get(currency, []):
            if rate_day <= day:
                last = rate
            else:
                break
        if last is None:
            raise OracleError(f"no {currency} rate on or before {day}")
        return last

    def to_base(self, native: Decimal, currency: str, day: date) -> Decimal:
        """Native amount in base currency, not rounded (zero needs no rate)."""
        if native == 0 or currency == self.base:
            return native
        return native / self.fx(currency, day)

    def money_base(self, native: Decimal, currency: str, day: date) -> Decimal:
        return _money(self.to_base(native, currency, day))

    def base_amount(self, mv: Mv) -> Decimal:
        """Base-currency amount of a cash effect (SPEC 4.2 amount_base), rounded to 4 decimals."""
        if mv.amount_base is not None:
            return mv.amount_base
        return self.money_base(mv.amount, mv.currency, mv.day)

    def cash_box(self, mv: Mv) -> int | None:
        """SPEC 4.3: the account whose cash box receives the effect; None means EXTERIOR."""
        if mv.cash_account is not None:
            return mv.cash_account
        account = self.accounts[mv.account]
        if account["settlement_account_id"] is not None:
            return account["settlement_account_id"]
        if account["cash_tracking"]:
            return mv.account
        return None

    def check_pairs(self) -> None:
        for mv in self.movements:
            if mv.type not in ("transfer_out", "transfer_in"):
                continue
            if mv.type == "transfer_in" and mv.peer is None:
                if mv.instrument is None or mv.cost_override is None:
                    raise OracleError("unpaired cash transfer_in is not modelled")
                continue
            if mv.peer is None:
                raise OracleError(f"unpaired {mv.type} {mv.id} is not modelled")
            peer = self.by_id.get(mv.peer)
            if peer is None or peer.peer != mv.id:
                raise OracleError(f"transfer {mv.id} has an inconsistent peer")
            out, incoming = (mv, peer) if mv.type == "transfer_out" else (peer, mv)
            if out.type != "transfer_out" or incoming.type != "transfer_in":
                raise OracleError(f"transfer {mv.id} is paired with a {peer.type}")
            if not out.day <= incoming.day <= out.day + timedelta(days=31):
                raise OracleError("transfer arrival outside the 31-day window (SPEC 4.2)")
            if out.instrument is None and out.currency != incoming.currency:
                raise OracleError("cross-currency cash transfer is not modelled")


def _check_split_shape(mv: Mv) -> None:
    """A split has an instrument and a ratio a:b (integers 1..10^6, a != b) and nothing else."""
    if mv.type != "split":
        if mv.split_from is not None or mv.split_to is not None:
            raise OracleError("split ratio on a movement that is not a split")
        return
    terms = (mv.split_from, mv.split_to)
    if any(type(t) is not int or not 1 <= t <= 1_000_000 for t in terms):
        raise OracleError("split ratio terms must be integers in 1..1000000")
    if mv.split_from == mv.split_to:
        raise OracleError("split ratio 1:1")
    extras = (mv.units, mv.price, mv.fee, mv.tax, mv.cost_override, mv.cash_account, mv.peer)
    if mv.instrument is None or any(x is not None for x in extras) or mv.amount != 0:
        raise OracleError("split needs an instrument and no units, price, cash or peer")
    if mv.amount_base not in (None, ZERO):
        raise OracleError("split with a base amount")


def _split_ratio(mv: Mv) -> tuple[Decimal, Decimal]:
    assert mv.split_from is not None
    assert mv.split_to is not None
    return Decimal(mv.split_from), Decimal(mv.split_to)


# ---------------------------------------------------------------------------
# Pockets and the legs and state changes of one movement (SPEC 4.2 and 4.3).
# ---------------------------------------------------------------------------


def _bag_cash(box: int) -> tuple[str, int]:
    return ("cash", box)


def _bag_pos(account: int, instrument: int) -> tuple[str, int, int]:
    return ("pos", account, instrument)


def _bag_ra(account: int) -> tuple[str, int]:
    return ("ra", account)


def _leg(src: Any, dst: Any, value: Decimal) -> list[tuple[Any, Any, Decimal]]:
    """A transfer of value from src to dst; a negative value runs the other way."""
    if value > 0:
        return [(src, dst, value)]
    if value < 0:
        return [(dst, src, -value)]
    return []


def _effects(
    book: _Book, mv: Mv
) -> tuple[
    list[tuple[Any, Any, Decimal]], list[tuple[int, Decimal]], list[tuple[tuple[int, int], Decimal]]
]:
    """Return (legs, native cash deltas by box, unit deltas by (account, instrument))."""
    legs: list[tuple[Any, Any, Decimal]] = []
    cash: list[tuple[int, Decimal]] = []
    units: list[tuple[tuple[int, int], Decimal]] = []
    kind = mv.type
    securities = mv.instrument is not None
    account = mv.account
    box = book.cash_box(mv)
    value_bag: Any = EXTERIOR if box is None else _bag_cash(box)

    if kind in ("contribution", "withdrawal", "adjustment") and not securities:
        if mv.units is not None:
            raise OracleError("adjustment in units without instrument")
        if box is None:
            raise OracleError("contribution or withdrawal outside a cash box is not modelled")
        cash.append((box, mv.amount))
        legs += _leg(EXTERIOR, value_bag, book.base_amount(mv))
    elif kind == "buy":
        if mv.units is None or mv.units <= 0:
            raise OracleError("buy needs positive units")
        units.append(((account, mv.instrument), mv.units))  # type: ignore[arg-type]
        if box is not None:
            cash.append((box, mv.amount))
        legs += _leg(value_bag, _bag_pos(account, mv.instrument), -book.base_amount(mv))  # type: ignore[arg-type]
    elif kind == "sell":
        if mv.units is None or mv.units >= 0:
            raise OracleError("sell needs negative units")
        units.append(((account, mv.instrument), mv.units))  # type: ignore[arg-type]
        if box is not None:
            cash.append((box, mv.amount))
        legs += _leg(_bag_pos(account, mv.instrument), value_bag, book.base_amount(mv))  # type: ignore[arg-type]
    elif kind == "transfer_out" and securities:
        if mv.units is None or mv.units >= 0 or mv.price is None or mv.amount != 0:
            raise OracleError("securities transfer_out needs negative units and a market price")
        if mv.peer is None:
            raise OracleError("unpaired securities transfer_out is not modelled")
        peer = book.by_id[mv.peer]
        units.append(((account, mv.instrument), mv.units))  # type: ignore[arg-type]
        ins_currency = book.instrument_currency[mv.instrument]  # type: ignore[index]
        m = book.to_base(-mv.units * mv.price, ins_currency, mv.day)
        legs += _leg(
            _bag_pos(account, mv.instrument),  # type: ignore[arg-type]
            _bag_pos(peer.account, peer.instrument),  # type: ignore[arg-type]
            m,
        )
    elif kind == "transfer_in" and securities:
        if mv.units is None or mv.units <= 0 or mv.amount != 0:
            raise OracleError("securities transfer_in needs positive units and no cash")
        units.append(((account, mv.instrument), mv.units))  # type: ignore[arg-type]
        if mv.peer is None:  # unpaired: EXTERIOR -> position at market value (SPEC 4.3, 5.2)
            if mv.cost_override is None or mv.price is None:
                raise OracleError("unpaired transfer_in needs cost_override and a price")
            ins_currency = book.instrument_currency[mv.instrument]  # type: ignore[index]
            m = book.to_base(mv.units * mv.price, ins_currency, mv.day)
            legs += _leg(EXTERIOR, _bag_pos(account, mv.instrument), m)  # type: ignore[arg-type]
    elif kind == "transfer_out":  # cash transfer between own cash boxes
        if mv.peer is None or box is None:
            raise OracleError("cash transfer needs a peer and a cash box")
        peer = book.by_id[mv.peer]
        peer_box = book.cash_box(peer)
        if peer_box is None or mv.amount >= 0 or peer.amount != -mv.amount:
            raise OracleError("cash transfer legs do not mirror each other")
        cash.append((box, mv.amount))
        legs += _leg(value_bag, _bag_cash(peer_box), -book.base_amount(mv))
    elif kind == "transfer_in":  # cash leg; its value moved with the transfer_out
        if mv.peer is None or box is None or mv.amount <= 0:
            raise OracleError("cash transfer_in needs a peer, a cash box and a positive amount")
        cash.append((box, mv.amount))
    elif kind in ("dividend", "interest") and securities:
        if box is not None:
            cash.append((box, mv.amount))
        legs += _leg(_bag_pos(account, mv.instrument), value_bag, book.base_amount(mv))  # type: ignore[arg-type]
    elif kind == "interest":
        if box is not None:
            cash.append((box, mv.amount))
        else:  # result through R_a, paid outside (SPEC 5.2)
            legs += _leg(EXTERIOR, _bag_ra(account), -book.base_amount(mv))
    elif kind in ("fee", "tax") and mv.units is None:
        if box is not None:
            cash.append((box, mv.amount))
        if securities:
            legs += _leg(value_bag, _bag_pos(account, mv.instrument), -book.base_amount(mv))  # type: ignore[arg-type]
        elif box is None:
            legs += _leg(EXTERIOR, _bag_ra(account), -book.base_amount(mv))
    elif kind == "fee" and securities:  # fee in units: result -value, no transfer (SPEC 5.2)
        if mv.units is None or mv.units >= 0 or mv.amount != 0 or mv.price is None:
            raise OracleError("fee in units needs negative units, zero amount and a price")
        units.append(((account, mv.instrument), mv.units))  # type: ignore[arg-type]
    elif kind == "adjustment" and securities:  # negative unit adjustment: position -> EXTERIOR
        if mv.units is None or mv.units >= 0 or mv.price is None or mv.amount != 0:
            raise OracleError("unit adjustment must be negative, with a price and no cash")
        units.append(((account, mv.instrument), mv.units))  # type: ignore[arg-type]
        ins_currency = book.instrument_currency[mv.instrument]  # type: ignore[index]
        m = book.to_base(-mv.units * mv.price, ins_currency, mv.day)
        legs += _leg(_bag_pos(account, mv.instrument), EXTERIOR, m)  # type: ignore[arg-type]
    else:
        raise OracleError(f"movement type {kind} is not modelled here")
    return legs, cash, units


# ---------------------------------------------------------------------------
# FIFO lots (SPEC 5.4).
# ---------------------------------------------------------------------------


def _consume(lots: list[_Lot], units: Decimal) -> list[_Lot]:
    taken: list[_Lot] = []
    remaining = units
    while remaining > 0:
        if not lots:
            raise OracleError("more units leave the position than it holds")
        lot = lots[0]
        if lot.units <= remaining:
            taken.append(_Lot(lot.units, lot.cost, lot.acquired))
            remaining -= lot.units
            lots.pop(0)
        else:
            part = _money(lot.cost * remaining / lot.units)
            taken.append(_Lot(remaining, part, lot.acquired))
            lot.cost -= part
            lot.units -= remaining
            remaining = ZERO
    return taken


@dataclass
class _Fifo:
    lots: dict[tuple[int, int], list[_Lot]] = field(default_factory=dict)
    realized: dict[int, Decimal] = field(default_factory=dict)  # sell or fee-in-units id -> result
    fragments: dict[int, list[_Lot]] = field(default_factory=dict)  # transfer_out id -> taken
    done: set[int] = field(default_factory=set)

    def lots_of(self, key: tuple[int, int]) -> list[_Lot]:
        return self.lots.setdefault(key, [])


def _run_fifo(book: _Book, movements: list[Mv]) -> _Fifo:
    fifo = _Fifo()
    ordered = sorted(movements, key=lambda m: m.sort_key)

    def process(mv: Mv) -> None:
        if mv.id in fifo.done or mv.instrument is None:
            return
        fifo.done.add(mv.id)
        key = (mv.account, mv.instrument)
        lots = fifo.lots_of(key)
        if mv.type == "buy":
            assert mv.units is not None
            lots.append(_Lot(mv.units, -book.base_amount(mv), mv.day))
        elif mv.type == "sell":
            assert mv.units is not None
            taken = _consume(lots, -mv.units)
            consumed = sum((lot.cost for lot in taken), ZERO)
            fifo.realized[mv.id] = book.base_amount(mv) - consumed
        elif mv.type == "fee":
            assert mv.units is not None
            assert mv.price is not None
            taken = _consume(lots, -mv.units)
            consumed = sum((lot.cost for lot in taken), ZERO)
            market = book.money_base(
                -mv.units * mv.price, book.instrument_currency[mv.instrument], mv.day
            )
            fifo.realized[mv.id] = market - consumed
        elif mv.type == "adjustment":
            assert mv.units is not None
            _consume(lots, -mv.units)  # coste retirado: no realized result (SPEC 5.4)
        elif mv.type == "transfer_out":
            assert mv.units is not None
            fifo.fragments[mv.id] = _consume(lots, -mv.units)
        elif mv.type == "split":
            old, new = _split_ratio(mv)
            total_before = ZERO
            done_after = ZERO
            for lot in lots:
                total_before += lot.units
                target = _q(total_before * new / old, UNITS)
                lot.units = target - done_after
                done_after = target
                if lot.units <= 0:
                    raise OracleError("a reverse split leaves a lot without units")
        elif mv.type == "transfer_in":
            assert mv.units is not None
            if mv.peer is None:
                assert mv.cost_override is not None
                lots.append(_Lot(mv.units, mv.cost_override, mv.day))
                return
            if mv.peer not in fifo.fragments:
                process(book.by_id[mv.peer])
            taken = fifo.fragments[mv.peer]
            units_out = sum((lot.units for lot in taken), ZERO)
            remaining = mv.units
            for index, lot in enumerate(taken):
                if index == len(taken) - 1:
                    units = remaining
                else:
                    units = _q(mv.units * lot.units / units_out, UNITS)
                    remaining -= units
                lots.append(_Lot(units, lot.cost, lot.acquired))

    for mv in ordered:
        process(mv)
    return fifo


# ---------------------------------------------------------------------------
# Daily valuation and flows (SPEC 5.2 and 5.3).
# ---------------------------------------------------------------------------


def _weight(scope: _Scope, bag: tuple[Any, ...]) -> int:
    if bag == EXTERIOR:
        return 0
    if scope.kind == "household":
        return 1
    if scope.kind == "account":
        return 1 if bag[1] == scope.ref else 0
    if scope.kind == "instrument":
        return 1 if bag[0] == "pos" and bag[2] == scope.ref else 0
    raise OracleError("unknown scope")


def _daily(
    book: _Book, movements: list[Mv], scopes: list[_Scope], first: date, last: date
) -> dict[str, Any]:
    by_day: dict[date, list[Mv]] = {}
    for mv in sorted(movements, key=lambda m: m.sort_key):
        by_day.setdefault(mv.day, []).append(mv)
    cash_accounts = [a for a, acc in book.accounts.items() if acc["cash_tracking"]]
    units: dict[tuple[int, int], Decimal] = {}
    cash: dict[int, Decimal] = {a: ZERO for a in cash_accounts}
    last_price: dict[int, Decimal] = {}
    transit: list[tuple[tuple[Any, ...], Decimal, date]] = []  # (destination, value, arrival)
    day = first
    while day <= last:
        for ins, series in book.prices.items():
            if day in series:
                last_price[ins] = series[day]
        split_today: set[int] = set()
        for mv in by_day.get(day, []):
            if mv.type == "split":
                assert mv.instrument is not None
                key = (mv.account, mv.instrument)
                held = units.get(key, ZERO)
                if held <= 0:
                    raise OracleError("split of a position without units")
                old, new = _split_ratio(mv)
                units[key] = _q(held * new / old, UNITS)
                # A price quoted today is already post-split; an older one is rescaled once.
                quoted_today = day in book.prices.get(mv.instrument, {})
                rescale = not quoted_today and mv.instrument not in split_today
                if rescale and mv.instrument in last_price:
                    last_price[mv.instrument] = last_price[mv.instrument] * old / new
                split_today.add(mv.instrument)
                continue
            legs, cash_deltas, unit_deltas = _effects(book, mv)
            for key, delta in unit_deltas:
                units[key] = units.get(key, ZERO) + delta
            for box, delta in cash_deltas:
                if box not in cash:
                    raise OracleError("cash box of an account without cash tracking")
                cash[box] += delta
            for src, dst, value in legs:
                for scope in scopes:
                    flow = (_weight(scope, dst) - _weight(scope, src)) * value
                    if flow == 0:
                        continue
                    inflow, outflow = scope.flows.get(day, (ZERO, ZERO))
                    if flow > 0:
                        inflow += flow
                    else:
                        outflow += flow
                    scope.flows[day] = (inflow, outflow)
            if mv.type == "transfer_out" and mv.peer is not None and legs:
                peer = book.by_id[mv.peer]
                if peer.day > day:
                    transit.append((legs[0][1], legs[0][2], peer.day))
        bags: dict[tuple[Any, ...], Decimal] = {}
        for (account, instrument), held in units.items():
            if held == 0:
                continue
            if held < 0:
                raise OracleError("negative units")
            if instrument not in last_price:
                raise OracleError("position without any price on or before the day")
            value = held * last_price[instrument]
            bags[_bag_pos(account, instrument)] = book.to_base(
                value, book.instrument_currency[instrument], day
            )
        for account in cash_accounts:
            if cash[account] != 0:
                bags[_bag_cash(account)] = book.to_base(
                    cash[account], book.accounts[account]["currency"], day
                )
        for bag, value, arrival in transit:
            if arrival > day:
                bags[bag] = bags.get(bag, ZERO) + value
        transit = [item for item in transit if item[2] > day]
        for scope in scopes:
            total = ZERO
            for bag, value in bags.items():
                total += _weight(scope, bag) * value
            scope.values[day] = total
        day += timedelta(days=1)
    return {"units": units, "cash": cash, "last_price": last_price}


# ---------------------------------------------------------------------------
# Rates of return (SPEC 5.5 and 5.6).
# ---------------------------------------------------------------------------


def _twr(scope: _Scope, start: date, end: date) -> Decimal:
    growth = ONE
    day = start
    while day <= end:
        previous = scope.values[day - timedelta(days=1)]
        inflow, outflow = scope.flows.get(day, (ZERO, ZERO))
        denominator = previous + inflow
        if denominator > 0:
            rate = (scope.values[day] - previous - inflow - outflow) / denominator
            growth *= ONE + rate
        day += timedelta(days=1)
    return growth - ONE


def _npv(rate: Decimal, cash_flows: list[tuple[Decimal, Decimal]]) -> Decimal:
    base = ONE + rate
    return sum((amount * base ** (-years) for years, amount in cash_flows), ZERO)


def _npv_slope(rate: Decimal, cash_flows: list[tuple[Decimal, Decimal]]) -> Decimal:
    base = ONE + rate
    return sum((amount * (-years) * base ** (-years - 1) for years, amount in cash_flows), ZERO)


def _xirr(cash_flows: list[tuple[Decimal, Decimal]]) -> Decimal | None:
    """SPEC 5.6: Newton from 0.1; if it does not converge, bisection on [-0.9999, 1000]."""
    if not any(a > 0 for _, a in cash_flows) or not any(a < 0 for _, a in cash_flows):
        return None
    scale = sum((abs(a) for _, a in cash_flows), ZERO)
    rate = Decimal("0.1")
    for _ in range(50):
        slope = _npv_slope(rate, cash_flows)
        if slope == 0:
            break
        candidate = rate - _npv(rate, cash_flows) / slope
        if not Decimal("-0.9999") < candidate <= Decimal(1000):
            break
        if (
            abs(candidate - rate) < Decimal("1E-12")
            and abs(_npv(candidate, cash_flows)) < Decimal("1E-6") * scale
        ):
            return candidate
        rate = candidate
    low, high = Decimal("-0.9999"), Decimal(1000)
    f_low = _npv(low, cash_flows)
    f_high = _npv(high, cash_flows)
    if (f_low > 0) == (f_high > 0):
        return None
    for _ in range(400):
        if high - low < Decimal("1E-16"):
            break
        middle = (low + high) / 2
        f_middle = _npv(middle, cash_flows)
        if f_middle == 0:
            return middle
        if (f_middle > 0) == (f_low > 0):
            low, f_low = middle, f_middle
        else:
            high = middle
    return (low + high) / 2


# ---------------------------------------------------------------------------
# Public entry point.
# ---------------------------------------------------------------------------


def _years(start: date, end: date) -> list[tuple[str, date, date]]:
    periods = []
    for year in range(start.year, end.year + 1):
        first = max(start, date(year, 1, 1))
        last = min(end, date(year, 12, 31))
        periods.append((str(year), first, last))
    periods.append(("full", start, end))
    return periods


def _in_scope(scope: _Scope, mv: Mv) -> bool:
    if scope.kind == "household":
        return True
    if scope.kind == "account":
        return mv.account == scope.ref
    return mv.instrument == scope.ref


def _income(
    book: _Book,
    scope: _Scope,
    movements: list[Mv],
    realized: dict[int, Decimal],
    start: date,
    end: date,
) -> dict[str, Decimal]:
    gross = taxes = fees = trading = gains = ZERO
    for mv in movements:
        if not (start <= mv.day <= end) or not _in_scope(scope, mv):
            continue

        def base(native: Decimal | None, mv: Mv = mv) -> Decimal:
            return ZERO if native is None else book.money_base(native, mv.currency, mv.day)

        if mv.type in ("dividend", "interest"):
            gross += base(mv.amount) + base(mv.tax) + base(mv.fee)
            taxes += base(mv.tax)
            fees += base(mv.fee)
        elif mv.type == "tax":
            if mv.units is not None:
                raise OracleError("tax in units is not modelled")
            taxes += -base(mv.amount)
        elif mv.type == "fee":
            if mv.units is not None:
                assert mv.price is not None
                assert mv.instrument is not None
                fees += book.money_base(
                    -mv.units * mv.price, book.instrument_currency[mv.instrument], mv.day
                )
            else:
                fees += -base(mv.amount)
        if mv.type in ("buy", "sell"):
            trading += base(mv.fee) + base(mv.tax)
        if mv.id in realized:
            gains += realized[mv.id]
    return {
        "income_gross": gross,
        "taxes": taxes,
        "fees": fees,
        "income_net": gross - taxes - fees,
        "trading_costs": trading,
        "realized": gains,
    }


def compute_oracle(ledger: dict[str, Any], as_of: date | None = None) -> dict[str, Any]:
    """Compute holdings, cash, account values and performance of the ledger at `as_of`.

    `ledger` is the parsed JSON of demo/ledger/demo-ledger.json. The result is ready for
    json.dumps(sort_keys=True, indent=2) and uses the scales of LEDGER_FORMAT.md.
    """
    with localcontext() as ctx:
        ctx.prec = PRECISION
        ctx.rounding = ROUND_HALF_EVEN
        return _compute(ledger, as_of)


def _compute(ledger: dict[str, Any], as_of: date | None) -> dict[str, Any]:
    book = _Book(ledger)
    book.check_pairs()
    end = book.period_end if as_of is None else as_of
    movements = [mv for mv in book.movements if mv.day <= end]
    if not movements:
        raise OracleError("empty ledger")
    first = min(book.period_start, min(mv.day for mv in movements)) - timedelta(days=1)

    scopes = [_Scope("household", None)]
    scopes += [_Scope("account", account_id) for account_id in sorted(book.accounts)]
    scopes += [_Scope("instrument", ins) for ins in book.instrument_ids]
    state = _daily(book, movements, scopes, first, end)
    fifo = _run_fifo(book, movements)

    holdings: list[dict[str, str | int]] = []
    for (account, instrument), held in sorted(state["units"].items()):
        if held == 0:
            continue
        lots = fifo.lots.get((account, instrument), [])
        if sum((lot.units for lot in lots), ZERO) != held:
            raise OracleError("FIFO units disagree with the position")
        cost = sum((lot.cost for lot in lots), ZERO)
        price = state["last_price"][instrument]
        currency = book.instrument_currency[instrument]
        holdings.append(
            {
                "account_id": account,
                "instrument_id": instrument,
                "units": _text(held, UNITS),
                "cost": _text(cost, MONEY),
                "price": _text(price, PRICE),
                "value": _text(book.money_base(held * price, currency, end), MONEY),
            }
        )

    cash: list[dict[str, str | int]] = []
    for account in sorted(book.accounts):
        if book.accounts[account]["cash_tracking"]:
            currency = book.accounts[account]["currency"]
            balance = state["cash"][account]
            cash.append(
                {
                    "account_id": account,
                    "currency": currency,
                    "balance": _text(balance, MONEY),
                    "value": _text(book.money_base(balance, currency, end), MONEY),
                }
            )
    account_values = [
        {"account_id": scope.ref, "value": _text(_money(scope.values[end]), MONEY)}
        for scope in scopes
        if scope.kind == "account"
    ]

    performance: list[dict[str, Any]] = []
    for scope in scopes:
        for label, start, stop in _years(book.period_start, end):
            performance.append(_performance(book, scope, label, start, stop, fifo))

    return {
        "schema": 1,
        "seed": book.seed,
        "as_of": end.isoformat(),
        "base_currency": book.base,
        "holdings": holdings,
        "cash": cash,
        "account_values": account_values,
        "performance": performance,
    }


def _performance(
    book: _Book, scope: _Scope, label: str, start: date, stop: date, fifo: _Fifo
) -> dict[str, Any]:
    value_start = scope.values[start - timedelta(days=1)]
    value_end = scope.values[stop]
    net_flows = ZERO
    cash_flows: list[tuple[Decimal, Decimal]] = []
    if value_start != 0:
        cash_flows.append((ZERO, -value_start))
    day = start
    while day <= stop:
        inflow, outflow = scope.flows.get(day, (ZERO, ZERO))
        if inflow + outflow != 0:
            net_flows += inflow + outflow
            cash_flows.append((Decimal((day - start).days) / ANNUAL_DAYS, -(inflow + outflow)))
        day += timedelta(days=1)
    cash_flows.append((Decimal((stop - start).days) / ANNUAL_DAYS, value_end))

    days = (stop - start).days + 1
    twr = _twr(scope, start, stop)
    annualized: Decimal | None = None
    if days >= ANNUAL_DAYS:
        annualized = (ONE + twr) ** (Decimal(ANNUAL_DAYS) / Decimal(days)) - ONE
    xirr = _xirr(cash_flows)
    income = _income(book, scope, book.movements, fifo.realized, start, stop)
    return {
        "scope": {"kind": scope.kind, "ref": scope.ref},
        "period": label,
        "start": start.isoformat(),
        "end": stop.isoformat(),
        "value_start": _text(value_start, MONEY),
        "value_end": _text(value_end, MONEY),
        "net_flows": _text(net_flows, MONEY),
        "gain": _text(value_end - value_start - net_flows, MONEY),
        "twr": _text(twr, RATE),
        "twr_annualized": None if annualized is None else _text(annualized, RATE),
        "xirr": None if xirr is None else _text(xirr, RATE),
        "income_gross": _text(income["income_gross"], MONEY),
        "taxes": _text(income["taxes"], MONEY),
        "fees": _text(income["fees"], MONEY),
        "income_net": _text(income["income_net"], MONEY),
        "trading_costs": _text(income["trading_costs"], MONEY),
        "realized": _text(income["realized"], MONEY),
    }


if __name__ == "__main__":  # pragma: no cover - manual use: python3 demo/reference.py LEDGER.json
    import json
    import sys
    from pathlib import Path

    document = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    print(json.dumps(compute_oracle(document), indent=2, sort_keys=True, ensure_ascii=False))
