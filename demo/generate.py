#!/usr/bin/env python3
"""Deterministic generator of FULLY INVENTED demo data for Caudal.

Every holder, entity, account, fund, ETF, ETC, stock, ISIN, ticker, price, movement and
file layout in this module is fictitious. No real file or real statement was used as source or model.

ISIN codes use the prefix "QZ" (ISO 3166 user-assigned range, never assigned to a
country) and a check digit computed with the ISO 6166 Luhn variant.

Determinism: all randomness comes from random.Random seeded with strings derived from
the seed. Dates are fixed (2021-01-01 to 2025-12-31). Money is handled with Decimal and
rounded with ROUND_HALF_EVEN (SPEC 4.1 scales: money 4, units 8, price 8). No float is
ever written. XLSX archives are stored (not deflated) with fixed timestamps and metadata.

Usage:
    python3 demo/generate.py --out demo/output --seed 42 [--large]

Binary and OOXML containers are written by app/imports/binfmt.py (standard library only).
"""

from __future__ import annotations

import argparse
import csv
import html
import io
import json
import random
import re
import sys
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_DOWN, ROUND_HALF_EVEN, Decimal
from pathlib import Path
from typing import Any

# Same directory as this script: `python3 demo/generate.py` puts demo/ on sys.path.
import yaml  # PyYAML (a project dependency): reads demo/rules.yaml only
from cashflow import compute as cashflow_compute
from cashflow import load_rules
from opening import CUTOFF, build_opening_expected, trim_ledger
from ppxml import project_ledger, render_xml
from reference import compute_oracle
from reports import compute as reports_compute

sys.path.append(str(Path(__file__).resolve().parents[1]))  # the writers live in the application
from app.imports.binfmt import xls_bytes, xlsx_package, xlsx_sheet_xml

DEFAULT_SEED = 42
START = date(2021, 1, 1)
END = date(2025, 12, 31)
DEFAULT_OUT = Path(__file__).resolve().parent / "output"
RULES_FILE = Path(__file__).resolve().parent / "rules.yaml"  # example categorization rules (5.10)

# Scales of SPEC 4.1 and cents for file amounts (what banks print).
MONEY = Decimal("0.0001")
CENTS = Decimal("0.01")
UNITS = Decimal("0.00000001")
FUND_UNIT_STEP = Decimal("0.0001")
ONE = Decimal("1")
ZERO = Decimal("0")
WITHHOLDING_RATE = Decimal("0.19")
QUARTER_MONTHS = (3, 6, 9, 12)
FIXED_ZIP_TIME = (2021, 1, 1, 0, 0, 0)

PriceSeries = dict[date, Decimal]
Prices = dict[str, PriceSeries]


def money(value: Decimal) -> Decimal:
    return value.quantize(MONEY, rounding=ROUND_HALF_EVEN)


def cents(value: Decimal) -> Decimal:
    return value.quantize(CENTS, rounding=ROUND_HALF_EVEN)


# ---------------------------------------------------------------------------
# ISIN helpers (ISO 6166): letters -> two digits (A=10 ... Z=35), then Luhn.
# ---------------------------------------------------------------------------

_ISIN_BODY = re.compile(r"[A-Z]{2}[A-Z0-9]{9}")
_ISIN_FULL = re.compile(r"[A-Z]{2}[A-Z0-9]{9}[0-9]")


def _expand_letters(body: str) -> str:
    return "".join(str(ord(c) - 55) if c.isalpha() else c for c in body)


def isin_check_digit(body: str) -> int:
    """Return the ISIN check digit for the first 11 characters of an ISIN."""
    if not _ISIN_BODY.fullmatch(body):
        raise ValueError("ISIN body must be 2 letters followed by 9 alphanumerics")
    total = 0
    # Rightmost digit of the body is doubled because the check digit sits in position 0.
    for i, ch in enumerate(reversed(_expand_letters(body))):
        digit = int(ch)
        if i % 2 == 0:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return (10 - total % 10) % 10


def is_valid_isin(isin: str) -> bool:
    """Validate the format and the ISO 6166 check digit of a 12-character ISIN."""
    if not _ISIN_FULL.fullmatch(isin):
        return False
    return isin_check_digit(isin[:11]) == int(isin[11])


def make_isin(country: str, nsin: str) -> str:
    body = country + nsin
    return body + str(isin_check_digit(body))


# ---------------------------------------------------------------------------
# Static fictitious domain: holders, accounts, instruments.
# ---------------------------------------------------------------------------

HOLDERS = {"AE": "Ana Ejemplo", "LM": "Luis Muestra"}
# Ticker format of docs/SPEC.md (instrument table): ^[A-Z0-9.^=-]{1,20}$.
_TICKER = re.compile(r"[A-Z0-9.^=-]{1,20}")


@dataclass(frozen=True)
class Account:
    code: str
    entity: str
    name: str
    account_type: str  # SPEC 4.2 values: current, savings, term_deposit, brokerage, fund_account
    owners: tuple[tuple[str, int], ...]  # (holder code, percent of ownership)


ACCOUNTS = (
    Account(
        "CC01", "Banco Ficticio", "Cuenta corriente conjunta", "current", (("AE", 50), ("LM", 50))
    ),
    Account("AH01", "Banco Ficticio", "Cuenta ahorro privativa", "savings", (("AE", 100),)),
    Account("DP01", "Banco Ficticio", "Deposito a plazo privativo", "term_deposit", (("LM", 100),)),
    Account(
        "FD01", "Gestora Inventada", "Fondos conjunta", "fund_account", (("AE", 50), ("LM", 50))
    ),
    Account("BR01", "Broker Demo", "Valores conjunta", "brokerage", (("AE", 50), ("LM", 50))),
    # Credit card (SPEC 4.2, decision 28): purchases are withdrawals, the monthly settlement is a
    # paired cash transfer from CC01; the balance is negative between a settlement and the next.
    Account(
        "TC01", "Banco Ficticio", "Tarjeta de crédito", "credit_card", (("AE", 50), ("LM", 50))
    ),
)
ACCOUNT_BY_CODE = {acc.code: acc for acc in ACCOUNTS}

# Opening cash balance of the bank accounts. The statements do not carry an opening row:
# the importer derives it from the first row (cash.opening_balance: from_first_row).
OPENING_BALANCE: dict[str, Decimal] = {
    "CC01": Decimal("5000.00"),
    "AH01": Decimal("3000.00"),
    "TC01": Decimal("-240.00"),  # the card already owed this when the statement starts
}


@dataclass(frozen=True)
class Instrument:
    key: str
    isin: str
    name: str
    kind: str  # fund | etf
    start_price: Decimal
    lot_step: Decimal  # FUND_UNIT_STEP for fund units, ONE for whole ETF units


INSTRUMENTS = (
    Instrument(
        "F1",
        make_isin("QZ", "FIC000001"),
        "Fondo Ficticio Global Indexado",
        "fund",
        Decimal("10.0000"),
        FUND_UNIT_STEP,
    ),
    Instrument(
        "F2",
        make_isin("QZ", "FIC000002"),
        "Fondo Inventado Renta Fija Corto Plazo",
        "fund",
        Decimal("20.0000"),
        FUND_UNIT_STEP,
    ),
    Instrument(
        "F3",
        make_isin("QZ", "FIC000003"),
        "Fondo Demo Mixto Prudente",
        "fund",
        Decimal("15.0000"),
        FUND_UNIT_STEP,
    ),
    Instrument(
        "F4",
        make_isin("QZ", "FIC000004"),
        "Fondo Muestra Dividendo Europa",
        "fund",
        Decimal("8.0000"),
        FUND_UNIT_STEP,
    ),
    Instrument(
        "F5",
        make_isin("QZ", "FIC000005"),
        "Fondo Ejemplo Monetario Plus",
        "fund",
        Decimal("100.0000"),
        FUND_UNIT_STEP,
    ),
    Instrument(
        "E1",
        make_isin("QZ", "FIC000011"),
        "ETF Demo Mundo Acciones",
        "etf",
        Decimal("45.0000"),
        ONE,
    ),
    Instrument(
        "E2", make_isin("QZ", "FIC000012"), "ETF Demo Bonos Euro", "etf", Decimal("60.0000"), ONE
    ),
    Instrument(
        "E3", make_isin("QZ", "FIC000013"), "ETF Demo Small Caps", "etf", Decimal("30.0000"), ONE
    ),
)
INSTRUMENT_BY_KEY = {ins.key: ins for ins in INSTRUMENTS}

# Annual gross rate of the savings account (fictitious schedule).
SAVINGS_RATES = {
    2021: Decimal("0.0050"),
    2022: Decimal("0.0100"),
    2023: Decimal("0.0175"),
    2024: Decimal("0.0125"),
    2025: Decimal("0.0100"),
}
# Quarterly dividend per unit of E1 (fictitious).
DIVIDEND_PER_UNIT = {
    2021: Decimal("0.1200"),
    2022: Decimal("0.1400"),
    2023: Decimal("0.1500"),
    2024: Decimal("0.1600"),
    2025: Decimal("0.1700"),
}


def _sanity_checks() -> None:
    for acc in ACCOUNTS:
        assert sum(p for _, p in acc.owners) == 100, acc.code
        for code, _ in acc.owners:
            assert code in HOLDERS, code
    for ins in INSTRUMENTS:
        assert is_valid_isin(ins.isin), ins.isin
    assert len({ins.isin for ins in INSTRUMENTS}) == len(INSTRUMENTS)
    tickers = [ins.ticker for ins in EXTRA_INSTRUMENTS if ins.ticker is not None]
    for ticker in tickers:
        assert _TICKER.fullmatch(ticker), ticker
        assert ticker.startswith("QZ"), ticker
    assert len(set(tickers)) == len(tickers)


# ---------------------------------------------------------------------------
# Calendar helpers.
# ---------------------------------------------------------------------------


def weekdays(start: date, end: date) -> Iterator[date]:
    day = start
    while day <= end:
        if day.weekday() < 5:
            yield day
        day += timedelta(days=1)


def business_day(day: date) -> date:
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day


# ---------------------------------------------------------------------------
# Prices: random walk in basis points, quantized with Decimal (scale 4 in the file).
# ---------------------------------------------------------------------------


def build_prices(seed: int) -> Prices:
    days = list(weekdays(START, END))
    prices: Prices = {}
    for ins in INSTRUMENTS:
        rng = random.Random(f"{seed}:price:{ins.isin}")
        price = ins.start_price
        series: PriceSeries = {}
        for index, day in enumerate(days):
            if index:
                step = rng.randint(-95, 105)  # basis points per trading day
                factor = Decimal(10000 + step) / Decimal(10000)
                price = (price * factor).quantize(Decimal("0.0001"), rounding=ROUND_HALF_EVEN)
            assert price > 0
            series[day] = price
        prices[ins.key] = series
    return prices


# ---------------------------------------------------------------------------
# Ledger: operations and FIFO lots.
# ---------------------------------------------------------------------------


@dataclass
class Lot:
    units: Decimal
    cost: Decimal
    acquired: date


@dataclass
class Op:
    account: str
    day: date
    ref: str
    label: str  # operation type text written in the source files
    kind: str  # semantic kind: buy, sell, transfer_in, transfer_out, contribution, ...
    text: str  # description written in the source files
    amount: Decimal  # signed cash effect on the account (0 for transfers of securities)
    isin: str | None = None
    units: Decimal | None = None
    price: Decimal | None = None
    value: Decimal | None = None  # market value of a securities transfer (file amount)
    tax: Decimal | None = None  # withholding, positive, shown in its own column
    pair: int | None = None  # groups the two legs of an own-account transfer (ledger peer link)
    party: str | None = (
        None  # counterparty: in cash statements and in the ledger JSON (never a calc input)
    )
    currency: str = "EUR"


def _take_fifo(lots: list[Lot], units: Decimal) -> list[Lot]:
    """Remove `units` from the oldest lots; return the removed fragments with their cost."""
    taken: list[Lot] = []
    remaining = units
    while remaining > 0:
        lot = lots[0]
        if lot.units <= remaining:
            taken.append(Lot(lot.units, lot.cost, lot.acquired))
            remaining -= lot.units
            lots.pop(0)
        else:
            part_cost = money(lot.cost * remaining / lot.units)
            taken.append(Lot(remaining, part_cost, lot.acquired))
            lot.units -= remaining
            lot.cost -= part_cost
            remaining = ZERO
    return taken


class Ledger:
    def __init__(self, prices: Prices) -> None:
        self.prices = prices
        self.ops: list[Op] = []
        self.lots: dict[tuple[str, str], list[Lot]] = defaultdict(list)
        self._seq: dict[str, int] = defaultdict(int)
        self._pairs = 0

    def _ref(self, account: str) -> str:
        self._seq[account] += 1
        return f"{account}-{self._seq[account]:06d}"

    def _new_pair(self) -> int:
        self._pairs += 1
        return self._pairs

    def price(self, key: str, day: date) -> Decimal:
        return self.prices[key][day]

    def held(self, account: str, key: str) -> Decimal:
        return sum((lot.units for lot in self.lots[(account, key)]), ZERO)

    def balance(self, account: str) -> Decimal:
        return OPENING_BALANCE.get(account, ZERO) + sum(
            (op.amount for op in self.ops if op.account == account), ZERO
        )

    def cash(
        self,
        account: str,
        day: date,
        label: str,
        kind: str,
        text: str,
        amount: Decimal,
        party: str | None = None,
    ) -> Op:
        op = Op(account, day, self._ref(account), label, kind, text, amount, party=party)
        self.ops.append(op)
        return op

    def cash_transfer(
        self,
        src: str,
        dst: str,
        day: date,
        amount: Decimal,
        label_out: str,
        text_out: str,
        label_in: str,
        text_in: str,
        party_out: str | None = None,
        party_in: str | None = None,
    ) -> None:
        """Own-account cash transfer: transfer_out in the source, transfer_in in the target."""
        pair = self._new_pair()
        leg_out = self.cash(src, day, label_out, "transfer_out", text_out, -amount, party_out)
        leg_out.pair = pair
        leg_in = self.cash(dst, day, label_in, "transfer_in", text_in, amount, party_in)
        leg_in.pair = pair

    def buy(self, account: str, key: str, day: date, budget: Decimal, label: str) -> None:
        ins = INSTRUMENT_BY_KEY[key]
        px = self.price(key, day)
        # Whole units never exceed the budget, hence ROUND_DOWN on the unit count.
        units = (budget / px).quantize(ins.lot_step, rounding=ROUND_DOWN)
        if units <= 0:
            return
        amount = cents(units * px)
        self.lots[(account, key)].append(Lot(units, money(amount), day))
        self.ops.append(
            Op(
                account,
                day,
                self._ref(account),
                label,
                "buy",
                ins.name,
                -amount,
                ins.isin,
                units,
                px,
            )
        )

    def sell(self, account: str, key: str, day: date, units: Decimal, label: str) -> None:
        ins = INSTRUMENT_BY_KEY[key]
        px = self.price(key, day)
        if not 0 < units <= self.held(account, key):
            raise ValueError("cannot sell more units than held")
        _take_fifo(self.lots[(account, key)], units)
        proceeds = cents(units * px)
        self.ops.append(
            Op(
                account,
                day,
                self._ref(account),
                label,
                "sell",
                ins.name,
                proceeds,
                ins.isin,
                units,
                px,
            )
        )

    def switch(self, account: str, key_from: str, key_to: str, day: date, share: Decimal) -> None:
        """Move a share of a holding to another fund: cost and acquisition dates are kept."""
        ins_from = INSTRUMENT_BY_KEY[key_from]
        ins_to = INSTRUMENT_BY_KEY[key_to]
        px_from = self.price(key_from, day)
        px_to = self.price(key_to, day)
        units_out = (self.held(account, key_from) * share).quantize(
            FUND_UNIT_STEP, rounding=ROUND_DOWN
        )
        value = cents(units_out * px_from)
        taken = _take_fifo(self.lots[(account, key_from)], units_out)
        pair = self._new_pair()
        out_op = Op(
            account,
            day,
            self._ref(account),
            "TRASPASO SALIDA",
            "transfer_out",
            ins_from.name,
            ZERO,
            ins_from.isin,
            units_out,
            px_from,
            value,
        )
        out_op.pair = pair
        self.ops.append(out_op)

        units_in = (value / px_to).quantize(ins_to.lot_step, rounding=ROUND_DOWN)
        remaining = units_in
        new_lots: list[Lot] = []
        for index, lot in enumerate(taken):
            if index == len(taken) - 1:
                units = remaining
            else:
                # SPEC 5.4: units_k = q(u_in * taken_k / u_out, 8); the last fragment takes the rest.
                units = (units_in * lot.units / units_out).quantize(UNITS, rounding=ROUND_HALF_EVEN)
                remaining -= units
            assert units > 0
            new_lots.append(Lot(units, lot.cost, lot.acquired))
        self.lots[(account, key_to)].extend(new_lots)
        in_op = Op(
            account,
            day,
            self._ref(account),
            "TRASPASO ENTRADA",
            "transfer_in",
            ins_to.name,
            ZERO,
            ins_to.isin,
            units_in,
            px_to,
            value,
        )
        in_op.pair = pair
        self.ops.append(in_op)

    def income(
        self,
        account: str,
        day: date,
        key: str | None,
        label: str,
        kind: str,
        text: str,
        gross: Decimal,
        party: str | None = None,
    ) -> None:
        """Dividend or interest with withholding: the row amount is net, tax is shown apart."""
        tax = cents(gross * WITHHOLDING_RATE)
        isin = INSTRUMENT_BY_KEY[key].isin if key else None
        self.ops.append(
            Op(
                account,
                day,
                self._ref(account),
                label,
                kind,
                text,
                gross - tax,
                isin,
                tax=tax,
                party=party,
            )
        )

    def dividend(self, account: str, key: str, day: date, per_unit: Decimal) -> None:
        held = self.held(account, key)
        if held <= 0:
            return
        gross = cents(held * per_unit)
        self.income(account, day, key, "DIVIDENDO", "dividend", INSTRUMENT_BY_KEY[key].name, gross)

    def savings_interest(self, account: str, day: date, annual_rate: Decimal) -> None:
        gross = cents(self.balance(account) * annual_rate / Decimal(12))
        if gross <= 0:
            return
        withheld = cents(gross * WITHHOLDING_RATE)
        self.cash(account, day, "INTERES", "interest", "Intereses de la cuenta", gross)
        self.cash(account, day, "RETENCION", "tax", "Retencion sobre intereses", -withheld)


# ---------------------------------------------------------------------------
# Scenario: schedule of events, executed in date order.
# ---------------------------------------------------------------------------


def build_schedule() -> dict[date, list[str]]:
    sched: dict[date, list[str]] = defaultdict(list)
    sched[business_day(date(2022, 5, 10))].append("fd_switch")
    sched[business_day(date(2023, 6, 1))].append("dp_open")
    sched[business_day(date(2023, 6, 12))].append("br_fee_refund")
    sched[business_day(date(2023, 9, 20))].append("fd_partial_sale")
    sched[business_day(date(2024, 4, 16))].append("br_partial_sale")
    sched[business_day(date(2024, 6, 1))].append("dp_interest")
    sched[business_day(date(2025, 6, 1))].append("dp_interest")
    sched[business_day(date(2023, 2, 14))].append("cc_misc")
    sched[business_day(date(2024, 3, 14))].append("cc_fund_charge")
    for year in range(START.year, END.year + 1):
        for month in range(1, 13):
            sched[business_day(date(year, month, 3))].append("fd_monthly")
            sched[business_day(date(year, month, 5))].append("cc_rent")
            sched[business_day(date(year, month, 10))].append("br_monthly")
            sched[business_day(date(year, month, 12))].append("cc_groceries")
            sched[business_day(date(year, month, 27))].append("cc_income")
            sched[business_day(date(year, month, 28))].append("ah_interest")
            if month in QUARTER_MONTHS:
                sched[business_day(date(year, month, 1))].append("quarter_fees")
                sched[business_day(date(year, month, 20))].append("br_dividend")
                sched[business_day(date(year, month, 26))].append("cc_interest")
            sched[business_day(date(year, month, 2))].append("tc_subscription")
            sched[business_day(date(year, month, 6))].append("tc_restaurant")
            sched[business_day(date(year, month, 11))].append("tc_fuel")
            sched[business_day(date(year, month, 15))].append("tc_shop")
            sched[business_day(date(year, month, 17))].append("tc_pharmacy")
            sched[business_day(date(year, month, 20))].append("tc_misc")
            if (year, month) != (END.year, END.month):
                sched[business_day(date(year, month, 25))].append("tc_settlement")
            if month in (6, 12):
                sched[business_day(date(year, month, 14))].append("cc_refund")
                sched[business_day(date(year, month, 15))].append("fd_extra")
                sched[business_day(date(year, month, 18))].append("tc_shop_refund")
    return sched


def _month_index(day: date) -> int:
    return (day.year - START.year) * 12 + day.month - 1


def _handle(ledger: Ledger, event: str, day: date) -> None:
    if event == "cc_income":
        ledger.cash(
            "CC01",
            day,
            "INGRESO",
            "contribution",
            "Nomina mensual ficticia",
            Decimal("2000.00"),
            party="Empresa Ficticia SL",
        )
    elif event == "cc_rent":
        ledger.cash(
            "CC01",
            day,
            "RECIBO",
            "withdrawal",
            "Recibo alquiler piso demo",
            Decimal("-650.00"),
            party="Inmobiliaria Ficticia SA",
        )
    elif event == "cc_groceries":
        # Amount varies by month in a fixed cycle (no randomness): 120.00 to 186.80.
        step = Decimal(_month_index(day) % 7)
        ledger.cash(
            "CC01",
            day,
            "TARJETA",
            "withdrawal",
            "Compra QZ MARKET",
            cents(-(Decimal("120.00") + Decimal("11.30") * step)),
            party="QZ Market Demo",
        )
    elif event == "cc_refund":
        ledger.cash(
            "CC01",
            day,
            "DEVOLUCION",
            "contribution",
            "Devolucion QZ MARKET",
            Decimal("20.50"),
            party="QZ Market Demo",
        )
    elif event == "cc_interest":
        ledger.cash(
            "CC01",
            day,
            "INTERESES",
            "interest",
            "Intereses cuenta corriente",
            Decimal("1.37"),
            party="Banco Ficticio",
        )
    elif event == "cc_misc":
        ledger.cash(
            "CC01",
            day,
            "VARIOS",
            "withdrawal",
            "Movimiento sin clasificar ficticio",
            Decimal("-33.33"),
            party="Entidad Muestra",
        )
    elif event == "cc_fund_charge":
        # Charge in the current account for a fund bought in an account without cash: no transfer
        # (SPEC 5.10 example, row 5), so it is `internal` by rule and never counts as spending.
        ledger.cash(
            "CC01",
            day,
            "CARGO",
            "withdrawal",
            "Cargo suscripcion fondo (compra sin traspaso)",
            Decimal("-400.00"),
            party="Gestora Inventada",
        )
    elif event.startswith("tc_"):
        _handle_card(ledger, event, day)
    elif event == "ah_interest":
        ledger.savings_interest("AH01", day, SAVINGS_RATES[day.year])
    elif event == "fd_monthly":
        ledger.cash_transfer(
            "CC01",
            "FD01",
            day,
            Decimal("250.00"),
            "TRANSF. A FONDOS",
            "Compra de fondos (traspaso a la gestora)",
            "TRANSFERENCIA RECIBIDA",
            "Transferencia desde cuenta corriente",
            party_out="Gestora Inventada",
        )
        ledger.buy("FD01", "F1", day, Decimal("150.00"), "SUSCRIPCION")
        ledger.buy("FD01", "F2", day, Decimal("100.00"), "SUSCRIPCION")
    elif event == "fd_extra":
        ledger.cash_transfer(
            "CC01",
            "FD01",
            day,
            Decimal("500.00"),
            "TRANSF. A FONDOS",
            "Compra de fondos (traspaso a la gestora)",
            "TRANSFERENCIA RECIBIDA",
            "Transferencia desde cuenta corriente",
            party_out="Gestora Inventada",
        )
        key = "F4" if day.month == 6 else "F3"
        ledger.buy("FD01", key, day, Decimal("500.00"), "SUSCRIPCION")
    elif event == "quarter_fees":
        ledger.cash(
            "CC01",
            day,
            "COMISION",
            "fee",
            "Comision de mantenimiento",
            Decimal("-6.00"),
            party="Banco Ficticio",
        )
        ledger.cash(
            "FD01", day, "COMISION", "fee", "Comision trimestral de custodia", Decimal("-2.50")
        )
    elif event == "fd_switch":
        ledger.switch("FD01", "F4", "F5", day, Decimal("0.5"))
    elif event == "fd_partial_sale":
        units = (ledger.held("FD01", "F2") * Decimal("0.40")).quantize(
            FUND_UNIT_STEP, rounding=ROUND_DOWN
        )
        ledger.sell("FD01", "F2", day, units, "REEMBOLSO")
    elif event == "br_monthly":
        key = ("E1", "E2", "E3")[_month_index(day) % 3]
        ledger.cash_transfer(
            "CC01",
            "BR01",
            day,
            Decimal("150.00"),
            "TRANSF. A BROKER",
            "Transferencia a broker",
            "TRANSFERENCIA RECIBIDA",
            "Transferencia desde cuenta corriente",
            party_out="Broker Demo",
        )
        ledger.buy("BR01", key, day, Decimal("150.00"), "COMPRA")
        ledger.cash("BR01", day, "COMISION", "fee", "Comision por orden", Decimal("-1.50"))
    elif event == "br_fee_refund":
        ledger.cash(
            "BR01", day, "DEVOLUCION COMISION", "fee", "Devolucion de comision", Decimal("1.50")
        )
    elif event == "br_dividend":
        ledger.dividend("BR01", "E1", day, DIVIDEND_PER_UNIT[day.year])
    elif event == "br_partial_sale":
        units = (ledger.held("BR01", "E3") / Decimal(3)).quantize(ONE, rounding=ROUND_DOWN)
        ledger.sell("BR01", "E3", day, units, "VENTA")
    elif event == "dp_open":
        ledger.cash(
            "DP01",
            day,
            "CONSTITUCION DEPOSITO",
            "contribution",
            "Constitucion de deposito a 36 meses",
            Decimal("10000.00"),
        )
    elif event == "dp_interest":
        ledger.income(
            "DP01", day, None, "INTERES ANUAL", "interest", "Intereses anuales", Decimal("225.00")
        )
    else:  # pragma: no cover - defensive
        raise ValueError(f"unknown event {event}")


def _handle_card(ledger: Ledger, event: str, day: date) -> None:
    """Credit card TC01 (decision 28): purchases and a refund, and the monthly settlement."""
    step = _month_index(day)
    if event == "tc_subscription":
        ledger.cash(
            "TC01", day, "COMPRA", "withdrawal", "Cuota streaming ficticia",
            Decimal("-9.99"), party="Streaming Ficticio SL",
        )  # fmt: skip
    elif event == "tc_restaurant":
        ledger.cash(
            "TC01", day, "COMPRA", "withdrawal", "Restaurante ficticio",
            cents(-(Decimal("22.40") + Decimal("3.10") * (step % 5))),
            party="Restaurante Demo Sol",
        )  # fmt: skip
    elif event == "tc_fuel":
        ledger.cash(
            "TC01", day, "COMPRA", "withdrawal", "Gasolinera ficticia",
            cents(-(Decimal("45.00") + Decimal("2.50") * (step % 4))),
            party="Gasolinera Demo Norte",
        )  # fmt: skip
    elif event == "tc_shop":
        ledger.cash(
            "TC01", day, "COMPRA", "withdrawal", "Tienda de moda ficticia",
            cents(-(Decimal("35.90") + Decimal("4.70") * (step % 6))),
            party="Moda Demo SL",
        )  # fmt: skip
    elif event == "tc_shop_refund":
        ledger.cash(
            "TC01", day, "DEVOLUCION", "contribution", "Devolucion tienda de moda",
            Decimal("19.95"), party="Moda Demo SL",
        )  # fmt: skip
    elif event == "tc_pharmacy":
        ledger.cash(
            "TC01", day, "COMPRA", "withdrawal", "Farmacia ficticia",
            Decimal("-12.35"), party="Farmacia Demo",
        )  # fmt: skip
    elif event == "tc_misc":
        ledger.cash(
            "TC01", day, "COMPRA", "withdrawal", "Compra varios ficticia",
            cents(-(Decimal("8.00") + Decimal("1.10") * (step % 3))),
            party="Comercio Muestra",
        )  # fmt: skip
    elif event == "tc_settlement":
        # Pays everything owed so far from the current account: a paired transfer (SPEC 4.3).
        owed = -ledger.balance("TC01")
        assert owed > 0, day
        ledger.cash_transfer(
            "CC01",
            "TC01",
            day,
            owed,
            "TRANSF. A TARJETA",
            "Liquidacion tarjeta de credito",
            "LIQUIDACION",
            "Liquidacion de la tarjeta",
            party_out="Banco Ficticio",
            party_in="Banco Ficticio",
        )
    else:  # pragma: no cover - defensive
        raise ValueError(f"unknown card event {event}")


def run_ledger(prices: Prices) -> Ledger:
    ledger = Ledger(prices)
    sched = build_schedule()
    for day in sorted(sched):
        assert START <= day <= END, day
        for event in sched[day]:
            _handle(ledger, event, day)
    return ledger


# ---------------------------------------------------------------------------
# Number and date formatting (text only, never float).
# ---------------------------------------------------------------------------


def fmt_num(value: Decimal, places: int, decimal_sep: str = ".", thousands_sep: str = "") -> str:
    step = Decimal(1).scaleb(-places)
    rounded = value.quantize(step, rounding=ROUND_HALF_EVEN)
    text = format(abs(rounded), f".{places}f")
    int_part, _, frac = text.partition(".")
    if thousands_sep:
        int_part = f"{int(int_part):,}".replace(",", thousands_sep)
    body = int_part + (decimal_sep + frac if places else "")
    return ("-" if rounded < 0 else "") + body


def fmt_date(day: date, pattern: str) -> str:
    return day.strftime(pattern)


def csv_text(rows: list[list[str]], delimiter: str) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=delimiter, lineterminator="\n")
    writer.writerows(rows)
    return buf.getvalue()


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _file_amount(op: Op) -> Decimal:
    """Unsigned amount as shown in files with `amount.mode: by_type` (sign comes from the type)."""
    if op.value is not None:
        return op.value
    return abs(op.amount)


# ---------------------------------------------------------------------------
# Output formats. Each writer gets the book's own rows, writes the file and returns the expected
# import result of that file, computed from the same rows (the file is never read back).
# ---------------------------------------------------------------------------

ES_MONTHS = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")
ES_CLASS = {
    "equity": "Renta variable",
    "fixed_income": "Renta fija",
    "mixed": "Mixto",
    "money_market": "Monetario",
}
# Which bank-file writes own which accounts; the transfer legs are classified with this map.
FILE_ACCOUNTS = {
    "fondos_gestora_operaciones.csv": ("FD01",),
    "banco_cuenta_corriente.csv": ("CC01",),
    "banco_cuenta_ahorro.csv": ("AH01",),
    "tarjeta_credito_extracto.csv": ("TC01",),
    "operaciones_broker.xls": ("BR01",),
    "extracto_deposito.xlsx": ("DP01",),
    "posiciones_2025-12-31.xlsx": ("FD01", "BR01"),
    "precios_historicos.xls": (),
    "fondos_gestora_operaciones_grande.csv": ("FD01",),
    "fondos_gestora_efectivo.csv": ("FD01",),
    "extracto_deposito_efectivo.csv": ("DP01",),
    "operaciones_broker_efectivo.xlsx": ("BR01",),
}
PRICE_BLANK_EVERY = 211  # price cell "-" (no quote): the row is skipped
PRICE_CANCELLED_EVERY = 151  # cancelled quote (kept price, observation "Anulada"): ignored


def fmt_es_date(day: date) -> str:
    """Spanish abbreviated month, as in the statements of the demo (`%d %b %Y`, month_names: es)."""
    return f"{day.day:02d} {ES_MONTHS[day.month - 1]} {day.year}"


def fmt_eur_text(value: Decimal) -> str:
    """Broker amount: thousands '.', decimal ',', '€' suffix, negatives in parentheses."""
    body = fmt_num(abs(cents(value)), 2, ",", ".") + "€"
    return f"({body})" if value < 0 else body


def _signed_units(op: Op) -> Decimal:
    """Units with the ledger sign: sells and transfers out are negative (LEDGER_FORMAT)."""
    assert op.units is not None
    return -op.units if op.kind in ("sell", "transfer_out") else op.units


def _pair_members(ledger: Ledger) -> dict[int, list[Op]]:
    members: dict[int, list[Op]] = defaultdict(list)
    for op in ledger.ops:
        if op.pair is not None:
            members[op.pair].append(op)
    return members


def _transfer_counts(ledger: Ledger, file_name: str, ops: list[Op]) -> dict[str, int]:
    """Own-account legs of `ops` whose peer is in this file (pairs) or in another file."""
    members = _pair_members(ledger)
    own = set(FILE_ACCOUNTS[file_name])
    in_file = 0
    other = 0
    for op in ops:
        if op.pair is None:
            continue
        peers = [p for p in members[op.pair] if p is not op]
        assert len(peers) == 1, op.pair
        peer_account = peers[0].account
        if peer_account in own:
            in_file += 1
        else:
            other += 1
            assert any(peer_account in accs for accs in FILE_ACCOUNTS.values()), peer_account
    return {"paired_in_file": in_file // 2, "paired_with_other_files": other}


def _import_type(op: Op) -> str:
    """Movement type as the importer classifies the row (SPEC 4.3): a positive fee or tax is a
    refund (`fee_refund`, `tax_refund`), written in the file as a credit of the fee."""
    if op.kind in ("fee", "tax") and op.amount > 0:
        return f"{op.kind}_refund"
    return op.kind


def _totals(ops: list[Op]) -> list[dict[str, object]]:
    """Count and signed amount per (currency, movement type), as the import preview shows them."""
    counts: dict[tuple[str, str], int] = defaultdict(int)
    sums: dict[tuple[str, str], Decimal] = defaultdict(lambda: ZERO)
    for op in ops:
        key = (op.currency, _import_type(op))
        counts[key] += 1
        sums[key] += op.amount
    return [
        {
            "currency": cur,
            "type": kind,
            "count": counts[(cur, kind)],
            "amount": dec_text(sums[(cur, kind)], MONEY_TEXT),
        }
        for cur, kind in sorted(counts)
    ]


def _unit_totals(ops: list[Op]) -> list[dict[str, str]]:
    acc: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for op in ops:
        if op.isin is not None and op.units is not None:
            acc[op.isin] += _signed_units(op)
    return [
        {"isin": isin, "units": dec_text(units, UNITS_TEXT)} for isin, units in sorted(acc.items())
    ]


def _transaction_expect(
    ledger: Ledger,
    file_name: str,
    profile: str,
    ops: list[Op],
    *,
    ignored: int = 0,
    skipped: int = 0,
) -> dict[str, object]:
    return {
        "schema": 1,
        "file": file_name,
        "profile": profile,
        "kind": "transactions",
        "first_import": True,
        "rows": {
            "ok": len(ops),
            "duplicate": 0,
            "ignored": ignored,
            "skipped": skipped,
            "error": 0,
        },
        "totals": _totals(ops),
        "units": _unit_totals(ops),
        "transfers": _transfer_counts(ledger, file_name, ops),
        "opening_balance": None,
        "balance_check": None,
        "prices": None,
        "positions": None,
        "cash": None,
    }


def _cash_expect(
    ledger: Ledger, file_name: str, profile: str, account: str, ops: list[Op], ignored: int = 0
) -> dict[str, object]:
    """Cash statement: totals, the opening-balance proposal and the balance check of every row."""
    opening = OPENING_BALANCE.get(account, ZERO)
    return {
        "schema": 1,
        "file": file_name,
        "profile": profile,
        "kind": "cash",
        "first_import": True,
        "rows": {"ok": len(ops), "duplicate": 0, "ignored": ignored, "skipped": 0, "error": 0},
        "totals": _totals(ops),
        "units": None,
        "transfers": _transfer_counts(ledger, file_name, ops),
        "opening_balance": {"account": account, "amount": dec_text(opening, MONEY_TEXT)}
        if opening
        else None,
        "balance_check": {"rows": len(ops), "mismatches": 0},
        "last_balance": {
            "account_id": LEDGER_ACCOUNT_IDS[account],
            "currency": "EUR",
            "date": ops[-1].day.isoformat(),
            "amount": dec_text(opening + sum((op.amount for op in ops), ZERO), MONEY_TEXT),
        },
        "prices": None,
        "positions": None,
        "cash": None,
    }


def write_fund_operations(
    ledger: Ledger, ops: list[Op], path: Path, *, file_name: str, profile: str
) -> dict[str, object]:
    """CSV, semicolon, comma decimal, dd/mm/yyyy, unsigned amounts (sign from the type)."""
    header = [
        "Fecha de operación",
        "Fecha valor",
        "Referencia",
        "Operación",
        "ISIN",
        "Fondo",
        "Concepto",
        "Participaciones",
        "Valor liquidativo",
        "Importe",
        "Divisa",
    ]
    rows = [header]
    for op in ops:
        is_security = op.isin is not None
        rows.append(
            [
                fmt_date(op.day, "%d/%m/%Y"),
                fmt_date(op.day, "%d/%m/%Y"),
                op.ref,
                op.label,
                op.isin or "",
                op.text if is_security else "",
                "" if is_security else op.text,
                fmt_num(op.units, 4, ",", ".") if op.units is not None else "",
                fmt_num(op.price, 4, ",", ".") if op.price is not None else "",
                fmt_num(_file_amount(op), 2, ",", "."),
                "EUR",
            ]
        )
    rows.append(["Total operaciones", str(len(ops))])
    _write(path, csv_text(rows, ";").encode("utf-8"))
    return _transaction_expect(ledger, file_name, profile, ops)


def write_credit_card_csv(ledger: Ledger, path: Path) -> dict[str, object]:
    """CSV, UTF-8, comma delimiter, dd/mm/yyyy dates, point decimal, signed amounts and the running
    balance of the card (negative while it owes money). Purchases and refunds are rows of the
    card; the settlement is a row too (type LIQUIDACION) and pairs with the current account."""
    ops = [o for o in ledger.ops if o.account == "TC01"]
    rows = [["Fecha", "Referencia", "Operación", "Concepto", "Comercio", "Importe", "Saldo"]]
    running = OPENING_BALANCE.get("TC01", ZERO)
    for op in ops:
        running += op.amount
        rows.append(
            [
                fmt_date(op.day, "%d/%m/%Y"),
                op.ref,
                op.label,
                op.text,
                op.party or "",
                fmt_num(op.amount, 2, "."),
                fmt_num(running, 2, "."),
            ]
        )
    _write(path, csv_text(rows, ",").encode("utf-8"))
    return _cash_expect(
        ledger, "tarjeta_credito_extracto.csv", "tarjeta_credito_csv.yaml", "TC01", ops
    )


def write_current_account(ledger: Ledger, path: Path) -> dict[str, object]:
    """CSV, ISO-8859-1: metadata lines (label;value), a header found by its text, counterparty,
    debit and credit columns, a running balance, and the value date only when it changes."""
    ops = [o for o in ledger.ops if o.account == "CC01"]
    lines = [
        ["Entidad", "Banco Ficticio (datos de demostracion inventados)"],
        ["Producto", "Cuenta corriente conjunta"],
        ["Divisa", "EUR"],
        ["Periodo", "01.01.2021 - 31.12.2025"],
        [],
    ]
    rows = [
        [
            "Fecha",
            "Fecha valor",
            "Referencia",
            "Tipo",
            "Concepto",
            "Contraparte",
            "Debe",
            "Haber",
            "Saldo",
        ]
    ]
    running = OPENING_BALANCE.get("CC01", ZERO)
    previous: date | None = None
    for op in ops:
        running += op.amount
        debit = fmt_num(-op.amount, 2, ",") if op.amount < 0 else ""
        credit = fmt_num(op.amount, 2, ",") if op.amount > 0 else ""
        value_date = fmt_date(op.day, "%d.%m.%Y") if op.day != previous else ""
        previous = op.day
        rows.append(
            [
                fmt_date(op.day, "%d.%m.%Y"),
                value_date,
                op.ref,
                op.label,
                op.text,
                op.party or "",
                debit,
                credit,
                fmt_num(running, 2, ","),
            ]
        )
    text = csv_text(lines, ";") + csv_text(rows, ";")
    _write(path, text.encode("iso-8859-1"))
    return _cash_expect(
        ledger, "banco_cuenta_corriente.csv", "cuenta_bancaria_csv.yaml", "CC01", ops
    )


SAVINGS_CODES = {"INTERES": "INT", "RETENCION": "RET"}


def write_savings_fixed(ledger: Ledger, path: Path) -> dict[str, object]:
    """Fixed layout, no header: `|` separated, C/D indicator, newest row first, footer line."""
    ops = [o for o in ledger.ops if o.account == "AH01"]
    running = OPENING_BALANCE.get("AH01", ZERO)
    lines: list[str] = []
    for op in ops:
        running += op.amount
        fields = [
            fmt_date(op.day, "%Y%m%d"),
            SAVINGS_CODES.get(op.label, op.label),
            op.ref,
            op.text,
            "C" if op.amount > 0 else "D",
            fmt_num(abs(op.amount), 2, "."),
            fmt_num(running, 2, "."),
        ]
        lines.append("|".join(fields))
    lines.reverse()
    lines.append(f"Total registros|{len(ops)}")
    _write(path, ("\n".join(lines) + "\n").encode("iso-8859-15"))
    return _cash_expect(ledger, "banco_cuenta_ahorro.csv", "cuenta_ahorro_csv.yaml", "AH01", ops)


def write_broker_html(ledger: Ledger, path: Path) -> dict[str, object]:
    """Static HTML table saved as .xls: one block per year, each opened by its contract row.

    Amounts carry the account sign with thousands '.', decimal ',', '€' and parentheses for
    negatives. Each block closes with a subtotal row (no type: skipped), and a note row ends the
    file (ignored).
    """
    ops = [o for o in ledger.ops if o.account == "BR01"]
    columns = [
        "Fecha",
        "Tipo",
        "Código ISIN",
        "Descripción",
        "Títulos",
        "Precio",
        "Importe",
        "Retención",
        "Divisa",
        "Referencia",
    ]
    width = len(columns)
    body = []
    years = sorted({op.day.year for op in ops})
    for year in years:
        block = [op for op in ops if op.day.year == year]
        body.append(
            "<tr>"
            + "".join(
                f"<td>{html.escape(c)}</td>"
                for c in ["Contrato: BR01", "", "", f"Ejercicio {year}"] + [""] * (width - 4)
            )
            + "</tr>"
        )
        body.append("<tr>" + "".join(f"<th>{html.escape(c)}</th>" for c in columns) + "</tr>")
        for op in block:
            is_dividend = op.kind == "dividend"
            cells = [
                fmt_date(op.day, "%Y-%m-%d"),
                op.label,
                op.isin or "",
                op.text,
                fmt_num(op.units, 0) if op.units is not None and not is_dividend else "",
                fmt_num(op.price, 4, ",", ".") if op.price is not None else "",
                fmt_eur_text(op.amount),
                fmt_num(op.tax, 2, ",") if op.tax is not None else "-",
                "EUR",
                op.ref,
            ]
            body.append("<tr>" + "".join(f"<td>{html.escape(c)}</td>" for c in cells) + "</tr>")
        subtotal = sum((op.amount for op in block), ZERO)
        footer = ["", "", "", f"Total ejercicio {year}", "", "", fmt_eur_text(subtotal), "", "", ""]
        body.append("<tr>" + "".join(f"<td>{html.escape(c)}</td>" for c in footer) + "</tr>")
    note = ["", "NOTA", "", "Fichero de demostracion: datos inventados", "", "", "", "", "", ""]
    body.append("<tr>" + "".join(f"<td>{html.escape(c)}</td>" for c in note) + "</tr>")
    document = (
        "<!DOCTYPE html>\n"
        '<html lang="es">\n<head>\n<meta charset="utf-8">\n'
        "<title>Operaciones de demostracion (datos inventados)</title>\n"
        "</head>\n<body>\n<table>\n" + "\n".join(body) + "\n</table>\n</body>\n</html>\n"
    )
    _write(path, document.encode("utf-8"))
    return _transaction_expect(
        ledger,
        "operaciones_broker.xls",
        "operaciones_broker_html.yaml",
        ops,
        ignored=1,
        skipped=len(years),
    )


def write_deposit_xlsx(ledger: Ledger, path: Path) -> dict[str, object]:
    """XLSX written by hand: a title row, a blank row, two merged header rows, and amounts with
    the bank's sign (the opposite of the account's, hence `invert: true`)."""
    ops = [o for o in ledger.ops if o.account == "DP01"]
    rows: list[list[object]] = [
        ["Cuenta", "Deposito a plazo privativo"],
        [],
        ["Fecha", "Referencia", "Concepto", "Importe", None, "Retención", "Divisa"],
        [None, None, None, "Bruto", "Neto", None, None],
    ]
    merges = ["A3:A4", "B3:B4", "C3:C4", "D3:E3", "F3:F4", "G3:G4"]
    for op in ops:
        tax = op.tax
        gross = op.amount + (tax or ZERO)
        rows.append(
            [
                fmt_date(op.day, "%d/%m/%Y"),
                op.ref,
                op.label,
                cents(-gross),
                cents(-op.amount),
                cents(tax) if tax is not None else None,
                "EUR",
            ]
        )
    _write(path, xlsx_package([("Depósito", xlsx_sheet_xml(rows, merges))]))
    expect = _transaction_expect(
        ledger, "extracto_deposito.xlsx", "extracto_deposito_xlsx.yaml", ops
    )
    return expect


# ---------------------------------------------------------------------------
# Cash statements of the accounts (phase 4, SPEC 5.7). Each row is also an operation of another
# file (same reference), and the duplicate key of a batch includes the batch kind, so a `cash`
# batch cannot recognise the rows of a `transactions` batch. Every row of the three new statements
# is therefore `ignore`d by its profile: it moves the balance that is checked and reconciled, and
# creates no movement. Importing the statement only stores its last balance as a snapshot
# (`ImportResult.movements == 0`). Rows with no cash effect (zero amount, e.g. the two legs of a
# fund switch) are left out.
# ---------------------------------------------------------------------------

STATEMENT_HEADER = ["Fecha", "Referencia", "Operación", "Concepto", "Importe", "Saldo"]
# Tolerances of SPEC 5.7 (phase 4): units and cash.
RECONCILIATION_TOLERANCE = {"units": "0.001", "cash": "0.01"}


def _cash_statement_lines(ledger: Ledger, account: str) -> list[tuple[Op, Decimal]]:
    """Operations with a cash effect and the running balance after each one."""
    running = OPENING_BALANCE.get(account, ZERO)
    lines: list[tuple[Op, Decimal]] = []
    for op in ledger.ops:
        if op.account != account or op.amount == 0:
            continue
        running += op.amount
        lines.append((op, running))
    return lines


def _statement_expect(
    file_name: str,
    profile: str,
    account: str,
    lines: list[tuple[Op, Decimal]],
    kept_kinds: frozenset[str],
) -> dict[str, object]:
    """Expected import of a cash statement. Rows of `kept_kinds` (none in the demo) would be cash
    movements of the statement; the rest are `ignore`d by the profile, because the operations
    file carries them, and only move the balance that is checked (SPEC 5.7)."""
    kept = [op for op, _ in lines if op.kind in kept_kinds]
    last_op, last_balance = lines[-1]
    return {
        "schema": 1,
        "file": file_name,
        "profile": profile,
        "kind": "cash",
        "first_import": True,
        "rows": {
            "ok": len(kept),
            "duplicate": 0,
            "ignored": len(lines) - len(kept),
            "skipped": 0,
            "error": 0,
        },
        "totals": _totals(kept),
        "units": None,
        "transfers": {"paired_in_file": 0, "paired_with_other_files": 0},
        "opening_balance": None,
        "balance_check": {"rows": len(lines), "mismatches": 0},
        "last_balance": {
            "account_id": LEDGER_ACCOUNT_IDS[account],
            "currency": "EUR",
            "date": last_op.day.isoformat(),
            "amount": dec_text(last_balance, MONEY_TEXT),
        },
        "prices": None,
        "positions": None,
        "cash": None,
    }


def write_fund_cash_csv(ledger: Ledger, path: Path) -> dict[str, object]:
    """CSV, semicolon, UTF-8, ISO dates, point decimal: the cash of the fund account."""
    lines = _cash_statement_lines(ledger, "FD01")
    rows: list[list[str]] = [STATEMENT_HEADER]
    for op, running in lines:
        rows.append(
            [
                op.day.isoformat(),
                op.ref,
                op.label,
                op.text,
                fmt_num(op.amount, 2, "."),
                fmt_num(running, 2, "."),
            ]
        )
    _write(path, csv_text(rows, ";").encode("utf-8"))
    return _statement_expect(
        "fondos_gestora_efectivo.csv",
        "fondos_gestora_efectivo_csv.yaml",
        "FD01",
        lines,
        frozenset(),
    )


def write_deposit_cash_csv(ledger: Ledger, path: Path) -> dict[str, object]:
    """CSV, comma delimiter, UTF-8, dd-mm-yyyy dates: the cash of the term deposit account."""
    lines = _cash_statement_lines(ledger, "DP01")
    rows: list[list[str]] = [STATEMENT_HEADER]
    for op, running in lines:
        rows.append(
            [
                fmt_date(op.day, "%d-%m-%Y"),
                op.ref,
                op.label,
                op.text,
                fmt_num(op.amount, 2, "."),
                fmt_num(running, 2, "."),
            ]
        )
    _write(path, csv_text(rows, ",").encode("utf-8"))
    return _statement_expect(
        "extracto_deposito_efectivo.csv",
        "extracto_deposito_efectivo_csv.yaml",
        "DP01",
        lines,
        frozenset(),
    )


def write_broker_cash_xlsx(ledger: Ledger, path: Path) -> dict[str, object]:
    """XLSX with a title block, an account row («Cuenta») and a header; Spanish-style dates."""
    lines = _cash_statement_lines(ledger, "BR01")
    rows: list[list[Any]] = [
        ["Extracto de efectivo (datos inventados)"],
        ["Cuenta", ACCOUNT_BY_CODE["BR01"].name],
        [],
        [*STATEMENT_HEADER, "Divisa"],
    ]
    for op, running in lines:
        rows.append(
            [
                fmt_date(op.day, "%d/%m/%Y"),
                op.ref,
                op.label,
                op.text,
                cents(op.amount),
                cents(running),
                "EUR",
            ]
        )
    _write(path, xlsx_package([("Efectivo", xlsx_sheet_xml(rows))]))
    return _statement_expect(
        "operaciones_broker_efectivo.xlsx",
        "operaciones_broker_efectivo_xlsx.yaml",
        "BR01",
        lines,
        frozenset(),
    )


# ---------------------------------------------------------------------------
# Positions at a date (phase 4). Values come from the reference oracle at that date, never from
# the generator's own lots. Each sheet is one account (sheet name = account name); cash is the
# «EFECTIVO» line. The expected reconciliation (SPEC 5.7) is written next to the file.
# ---------------------------------------------------------------------------


def _last_acquisition(ledger: Ledger, code: str, isin: str, as_of: date) -> date:
    """Day of the last purchase or transfer in of the holding (informative «Fecha» column)."""
    days = [
        op.day
        for op in ledger.ops
        if op.account == code
        and op.isin == isin
        and op.kind in ("buy", "transfer_in")
        and op.day <= as_of
    ]
    return max(days)


def write_positions_file(
    ledger: Ledger,
    oracle_at: dict[str, Any],
    as_of: date,
    path: Path,
    *,
    file_name: str,
    profile: str,
    with_cost: bool,
) -> dict[str, object]:
    """One sheet per account of the bank, at `as_of`, with the reference oracle's figures."""
    sheets: list[tuple[str, str]] = []
    positions: list[dict[str, str]] = []
    cash_rows: list[dict[str, str]] = []
    reconciliation: list[dict[str, object]] = []
    width = 9 if with_cost else 8
    for acc in ACCOUNTS:
        account_id = LEDGER_ACCOUNT_IDS[acc.code]
        header: list[Any] = [
            "Producto",
            "Clase",
            "Descripción",
            "Participaciones",
            "Precio",
            "Fecha",
            "Fecha",
            "Valor de mercado (EUR)",
        ]
        if with_cost:
            header.append("Coste (EUR)")
        rows: list[list[Any]] = [
            ["Posiciones a fecha (datos inventados)"],
            [f"Fecha de valoración: {fmt_es_date(as_of)}"],
            [],
            header,
        ]
        total = ZERO
        held_rows = []
        for held in oracle_at["holdings"]:
            if (
                held["account_id"] != account_id
                or held["instrument_id"] not in INSTRUMENT_BY_LEDGER_ID
            ):
                continue
            held_rows.append(held)
        units_declared: list[dict[str, object]] = []
        for held in sorted(
            held_rows, key=lambda h: INSTRUMENT_BY_LEDGER_ID[h["instrument_id"]].isin
        ):
            ins = INSTRUMENT_BY_LEDGER_ID[held["instrument_id"]]
            units = Decimal(held["units"])
            price = Decimal(held["price"])
            value = cents(Decimal(held["value"]))
            cost = Decimal(held["cost"])
            acquired = _last_acquisition(ledger, acc.code, ins.isin, as_of)
            cells: list[object] = [
                ins.name,
                ES_CLASS[ASSET_CLASS[ins.key]],
                f"Código ISIN {ins.isin}",
                units,
                price,
                fmt_es_date(acquired),
                fmt_es_date(as_of),
                value,
            ]
            if with_cost:
                cells.append(cost)
            rows.append(cells)
            total += value
            entry = {
                "sheet": acc.name,
                "isin": ins.isin,
                "units": dec_text(units, UNITS_TEXT),
                "value": dec_text(value, MONEY_TEXT),
            }
            if with_cost:
                entry["cost"] = dec_text(cost, MONEY_TEXT)
            positions.append(entry)
            units_declared.append(
                {
                    "isin": ins.isin,
                    "declared": dec_text(units, UNITS_TEXT),
                    "calculated": dec_text(Decimal(held["units"]), UNITS_TEXT),
                    "delta": dec_text(units - Decimal(held["units"]), UNITS_TEXT),
                    "ok": abs(units - Decimal(held["units"]))
                    <= Decimal(RECONCILIATION_TOLERANCE["units"]),
                }
            )
        cash_line = next(c for c in oracle_at["cash"] if c["account_id"] == account_id)
        balance = Decimal(cash_line["balance"])
        assert balance == cents(balance), (acc.code, as_of)  # cash is written in cents
        declared_cash = cents(balance)
        cash_cells: list[object] = ["EFECTIVO", None, None, None, None, None, None, declared_cash]
        total_cells: list[object] = [
            "Total valoración",
            None,
            None,
            None,
            None,
            None,
            None,
            cents(total + declared_cash),
        ]
        if with_cost:
            cash_cells.append(None)
            total_cells.append(None)
        rows.append(cash_cells)
        rows.append(total_cells)
        cash_rows.append({"sheet": acc.name, "value": dec_text(declared_cash, MONEY_TEXT)})
        reconciliation.append(
            {
                "account_id": account_id,
                "sheet": acc.name,
                "cash": {
                    "declared": dec_text(declared_cash, MONEY_TEXT),
                    "calculated": dec_text(balance, MONEY_TEXT),
                    "delta": dec_text(declared_cash - balance, MONEY_TEXT),
                    "ok": abs(declared_cash - balance) <= Decimal(RECONCILIATION_TOLERANCE["cash"]),
                },
                "units": units_declared,
            }
        )
        assert len(rows[-1]) == width, width
        sheets.append((acc.name, xlsx_sheet_xml(rows)))
    _write(path, xlsx_package(sheets))
    return {
        "schema": 1,
        "file": file_name,
        "profile": profile,
        "kind": "positions",
        "first_import": True,
        "as_of": as_of.isoformat(),
        "rows": {
            "ok": len(positions) + len(cash_rows),
            "duplicate": 0,
            "ignored": 0,
            "skipped": 0,
            "error": 0,
        },
        "totals": None,
        "units": None,
        "transfers": None,
        "opening_balance": None,
        "balance_check": None,
        "prices": None,
        "positions": positions,
        "cash": cash_rows,
        "reconciliation": {
            "tolerance": RECONCILIATION_TOLERANCE,
            "accounts": reconciliation,
        },
    }


def write_prices_xls(prices: Prices, path: Path) -> dict[str, object]:
    """BIFF8 `.xls`: one block per instrument, opened by a «ISIN:» row (sections); a «-» price is
    a missing quote (skipped); an «Anulada» observation marks a cancelled quote (ignored)."""
    rows: list[list[object]] = [
        ["Cotizaciones historicas (datos inventados)"],
        ["Divisa", "EUR"],
        [],
        ["Fecha", "Cierre", "Observación"],
    ]
    by_instrument: list[dict[str, object]] = []
    ok_total = 0
    for key_index, ins in enumerate(INSTRUMENTS):
        rows.append([f"ISIN: {ins.isin}"])
        ok = skipped = ignored = 0
        for index, day in enumerate(sorted(prices[ins.key])):
            price: object = prices[ins.key][day]
            observation: str | None = None
            if (index * 7 + key_index) % PRICE_BLANK_EVERY == 0:
                price, skipped = "-", skipped + 1
            elif index % PRICE_CANCELLED_EVERY == 75:
                observation, ignored = "Anulada", ignored + 1
            else:
                ok += 1
            rows.append([day, price, observation])
        ok_total += ok
        by_instrument.append({"isin": ins.isin, "ok": ok, "ignored": ignored, "skipped": skipped})
    _write(path, xls_bytes(rows, sheet_name="Cotizaciones"))
    return {
        "schema": 1,
        "file": "precios_historicos.xls",
        "profile": "precios_gestora_xls.yaml",
        "kind": "prices",
        "first_import": True,
        "rows": {
            "ok": ok_total,
            "duplicate": 0,
            "ignored": sum(int(i["ignored"]) for i in by_instrument),  # type: ignore[call-overload]
            "skipped": sum(int(i["skipped"]) for i in by_instrument),  # type: ignore[call-overload]
            "error": 0,
        },
        "totals": None,
        "units": None,
        "transfers": None,
        "opening_balance": None,
        "balance_check": None,
        "prices": {"count": ok_total, "by_instrument": by_instrument},
        "positions": None,
        "cash": None,
    }


def build_large_ops(seed: int, prices: Prices, rows: int) -> list[Op]:
    """Volume file (`--large`): buys of the five bank funds at the book's prices, and a custody
    fee every tenth row. Days ascend, so the file is in chronological order."""
    days = list(weekdays(START, END))
    funds = [ins for ins in INSTRUMENTS if ins.kind == "fund"]
    ops: list[Op] = []
    for index in range(rows):
        day = days[index * len(days) // rows]
        if index % 10 == 9:
            ops.append(
                Op(
                    "FD01",
                    day,
                    f"LG-{index + 1:06d}",
                    "COMISION",
                    "fee",
                    "Comision trimestral de custodia",
                    Decimal("-2.50"),
                )
            )
            continue
        ins = funds[index % len(funds)]
        px = prices[ins.key][day]
        budget = Decimal(100 + (index + seed) % 29)
        units = (budget / px).quantize(FUND_UNIT_STEP, rounding=ROUND_DOWN)
        amount = -cents(units * px)
        ops.append(
            Op(
                "FD01",
                day,
                f"LG-{index + 1:06d}",
                "SUSCRIPCION",
                "buy",
                ins.name,
                amount,
                ins.isin,
                units,
                px,
            )
        )
    return ops


def write_prices(prices: Prices, path: Path) -> None:
    """Fixed-format CSV of closing prices (SPEC 7): instrument;date;price;currency."""
    rows = [["instrument", "date", "price", "currency"]]
    days = sorted(next(iter(prices.values())))
    for day in days:
        for ins in INSTRUMENTS:
            rows.append([ins.isin, day.isoformat(), fmt_num(prices[ins.key][day], 4), "EUR"])
    _write(path, csv_text(rows, ";").encode("utf-8"))


# ---------------------------------------------------------------------------
# Expected final state (oracle for tests). Scales: money 4, units 8, price 8.
# ---------------------------------------------------------------------------


def final_positions(ledger: Ledger, prices: Prices, account: str) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for ins in sorted(INSTRUMENTS, key=lambda i: i.isin):
        lots = ledger.lots.get((account, ins.key), [])
        units = sum((lot.units for lot in lots), ZERO)
        if units <= 0:
            continue
        cost = sum((lot.cost for lot in lots), ZERO)
        price = prices[ins.key][END]
        value = cents(units * price)
        rows.append(
            {
                "isin": ins.isin,
                "name": ins.name,
                "units": fmt_num(units, 8),
                "fifo_cost": fmt_num(cost, 4),
                "price": fmt_num(price, 8),
                "price_date": END.isoformat(),
                "market_value": fmt_num(value, 4),
            }
        )
    return rows


def build_expected(ledger: Ledger, prices: Prices, seed: int) -> dict[str, object]:
    accounts: list[dict[str, object]] = []
    for acc in ACCOUNTS:
        accounts.append(
            {
                "code": acc.code,
                "entity": acc.entity,
                "name": acc.name,
                "account_type": acc.account_type,
                "owners": [
                    {"holder": code, "name": HOLDERS[code], "percent": str(pct)}
                    for code, pct in acc.owners
                ],
                "cash_opening": fmt_num(OPENING_BALANCE.get(acc.code, ZERO), 4),
                "cash_balance": fmt_num(ledger.balance(acc.code), 4),
                "positions": final_positions(ledger, prices, acc.code),
            }
        )
    return {
        "schema": 1,
        "description": "Expected final state of the invented demo portfolio (not real data)",
        "seed": seed,
        "period": {"start": START.isoformat(), "end": END.isoformat()},
        "as_of": END.isoformat(),
        "scales": {"money": 4, "units": 8, "price": 8, "rounding": "ROUND_HALF_EVEN"},
        "accounts": accounts,
    }


# ---------------------------------------------------------------------------
# Canonical ledger (demo/LEDGER_FORMAT.md) and reference oracle (demo/reference.py).
# ---------------------------------------------------------------------------

ASSET_CLASS = {
    "F1": "equity",
    "F2": "fixed_income",
    "F3": "mixed",
    "F4": "equity",
    "F5": "money_market",
    "E1": "equity",
    "E2": "fixed_income",
    "E3": "equity",
}
# 36 months after the constitution of the term deposit (2023-06-01).
TERM_DEPOSIT_MATURITY = {"DP01": date(2026, 6, 1)}
MONEY_TEXT = 4
UNITS_TEXT = 8
PRICE_TEXT = 8
RATE_TEXT = 10


def dec_text(value: Decimal, places: int) -> str:
    """Fixed-scale decimal as a string (SPEC 4.1). Never float."""
    step = Decimal(1).scaleb(-places)
    return format(value.quantize(step, rounding=ROUND_HALF_EVEN) + ZERO, "f")


def _opening_movements(ledger: Ledger) -> list[Op]:
    """Opening balances: adjustment dated the day before the account's first movement."""
    openings: list[Op] = []
    for acc in ACCOUNTS:
        balance = OPENING_BALANCE.get(acc.code)
        if not balance:
            continue
        first = min(op.day for op in ledger.ops if op.account == acc.code)
        day = first - timedelta(days=1)
        openings.append(
            Op(acc.code, day, "", "Saldo inicial", "adjustment", "Saldo inicial", balance)
        )
    return openings


# SPEC 5.10 (decision 28): track_cashflow defaults to current, savings and credit-card accounts;
# the same types count as liquidity (a card's negative balance is a short-term debt).
CASHFLOW_TYPES = ("current", "savings", "credit_card")


def _ledger_movements(ledger: Ledger) -> list[dict[str, object]]:
    account_ids = {acc.code: index for index, acc in enumerate(ACCOUNTS, start=1)}
    instrument_ids = {ins.isin: index for index, ins in enumerate(INSTRUMENTS, start=1)}
    sources = _opening_movements(ledger) + ledger.ops
    seq_counter: dict[tuple[str, date], int] = defaultdict(int)
    rows: list[dict[str, object]] = []
    legs_by_pair: dict[int, list[int]] = defaultdict(list)
    for movement_id, op in enumerate(sources, start=1):
        seq = seq_counter[(op.account, op.day)]
        seq_counter[(op.account, op.day)] += 1
        units = op.units
        if units is not None and op.kind in ("sell", "transfer_out"):
            # The generator keeps the number of units sold or moved out as a positive quantity.
            units = -units
        if op.pair is not None:
            legs_by_pair[op.pair].append(movement_id)
        rows.append(
            {
                "id": movement_id,
                "account_id": account_ids[op.account],
                "instrument_id": instrument_ids[op.isin] if op.isin is not None else None,
                "type": op.kind,
                "trade_date": op.day.isoformat(),
                "seq": seq,
                "units": None if units is None else dec_text(units, UNITS_TEXT),
                "price": None if op.price is None else dec_text(op.price, PRICE_TEXT),
                "amount": dec_text(op.amount, MONEY_TEXT),
                "currency": "EUR",
                "amount_base": None,
                "fee": None,
                "tax": None if op.tax is None else dec_text(op.tax, MONEY_TEXT),
                "cost_override": None,
                "cash_account_id": None,
                "transfer_peer_id": None,
                "description": op.text,
                "counterparty": op.party,
            }
        )
    for pair, legs in legs_by_pair.items():
        assert len(legs) == 2, pair
        first, second = legs
        rows[first - 1]["transfer_peer_id"] = second
        rows[second - 1]["transfer_peer_id"] = first
    return rows


# ---------------------------------------------------------------------------
# Ledger-only scenario (seed-dependent). These accounts and instruments are written only to the
# canonical ledger and the oracle, never to the bank or broker files. They exercise SPEC 4.3 and
# 5.2-5.4 bis cases the bank files do not reach: an account without cash (EXTERIOR pocket), a
# brokerage settling in another account's cash, transfers in transit, fees and unit adjustments,
# an unpaired transfer_in with cost_override, a USD instrument with an fx series, and listed
# instruments with tickers (an ETC in EUR and a stock in USD) for the price providers.
# ---------------------------------------------------------------------------

EXTRA_LAST_EVENT_DAY = date(2025, 12, 20)
WITHHOLDING_USD = Decimal("0.15")


@dataclass(frozen=True)
class ExtraAccount:
    key: str
    institution: str
    name: str
    account_type: str
    currency: str
    cash_tracking: bool
    settlement: str | None
    owner: str  # holder code, 100 % ownership


EXTRA_ACCOUNTS = (
    ExtraAccount(
        "X06", "Banco Inventado Extra", "Cuenta corriente extra", "current", "EUR", True, None, "AE"
    ),
    ExtraAccount(
        "X07", "Gestora Sin Caja", "Fondos sin caja", "fund_account", "EUR", False, None, "LM"
    ),
    ExtraAccount(
        "X08",
        "Corredor Demo Extra",
        "Valores con liquidacion",
        "brokerage",
        "EUR",
        False,
        "X06",
        "LM",
    ),
    ExtraAccount(
        "X09", "Corredor Demo Extra", "Valores en dolares", "brokerage", "USD", True, None, "AE"
    ),
    ExtraAccount(
        "X10", "Banco Inventado Extra", "Ahorro extra", "savings", "EUR", True, None, "LM"
    ),
)
EXTRA_CASH_KEYS = ("X06", "X09", "X10")
# Result of a settlement account goes to its cash box; accounts without cash map to nothing.
SETTLES_IN = {"X08": "X06"}


@dataclass(frozen=True)
class ExtraInstrument:
    key: str
    isin: str
    name: str
    kind: str
    asset_class: str
    currency: str
    start_price: Decimal
    lot_step: Decimal
    ticker: str | None = None


EXTRA_INSTRUMENTS = (
    ExtraInstrument(
        "G6",
        make_isin("QZ", "FIC000021"),
        "Fondo Inventado Sin Caja Global",
        "fund",
        "equity",
        "EUR",
        Decimal("12.0000"),
        FUND_UNIT_STEP,
    ),
    ExtraInstrument(
        "G7",
        make_isin("QZ", "FIC000022"),
        "Fondo Demo Liquidez Sin Caja",
        "fund",
        "money_market",
        "EUR",
        Decimal("50.0000"),
        FUND_UNIT_STEP,
    ),
    ExtraInstrument(
        "G8",
        make_isin("QZ", "FIC000031"),
        "ETF Ejemplo Liquidacion Mundo",
        "etf",
        "equity",
        "EUR",
        Decimal("40.0000"),
        ONE,
    ),
    ExtraInstrument(
        "G9",
        make_isin("QZ", "FIC000041"),
        "ETF Ficticio Tecnologia Dolar",
        "etf",
        "equity",
        "USD",
        Decimal("80.0000"),
        ONE,
        ticker="QZTECH",
    ),
    ExtraInstrument(
        "G10",
        make_isin("QZ", "FIC000051"),
        "ETC Ficticio Oro Demo",
        "etc",
        "commodity",
        "EUR",
        Decimal("95.0000"),
        ONE,
        ticker="QZGLD",
    ),
    ExtraInstrument(
        "G11",
        make_isin("QZ", "FIC000061"),
        "Accion Ficticia Acme Corp",
        "stock",
        "equity",
        "USD",
        Decimal("120.0000"),
        ONE,
        ticker="QZACME",
    ),
)
EXTRA_BY_KEY = {ins.key: ins for ins in EXTRA_INSTRUMENTS}
EXTRA_BY_ISIN = {ins.isin: ins for ins in EXTRA_INSTRUMENTS}


@dataclass(frozen=True)
class Split:
    """Corporate action of SPEC 4.3 and decision 8: old units become `split_to` new units."""

    key: str  # ledger-only instrument, held by `account` on `day`
    account: str
    day: date  # ex date: the split is the first movement of the day
    split_from: int  # old units
    split_to: int  # new units


# A 1:10 split of a fund (units x10, quotes /10) and a 10:1 reverse split of an ETF (units /10,
# quotes x10). Both instruments are ledger-only, so the bank files and the positions file keep
# their bytes. Quotes stay unadjusted (LEDGER_FORMAT.md).
SPLITS = (
    Split("G6", "X07", date(2023, 4, 3), 1, 10),
    Split("G8", "X08", date(2024, 6, 3), 10, 1),
)
LARGE_ROWS = 10_000


def apply_splits(series: dict[str, dict[date, Decimal]]) -> None:
    """Quotes from the split day on are in new units: price x from / to (8 decimals)."""
    for split in SPLITS:
        isin = EXTRA_BY_KEY[split.key].isin
        for day in list(series[isin]):
            if day >= split.day:
                price = series[isin][day] * split.split_from / split.split_to
                series[isin][day] = price.quantize(UNITS, rounding=ROUND_HALF_EVEN)


def _extra_account_key_ids() -> dict[str, int]:
    keys = [acc.code for acc in ACCOUNTS] + [acc.key for acc in EXTRA_ACCOUNTS]
    return {key: index for index, key in enumerate(keys, start=1)}


def _extra_instrument_ids() -> dict[str, int]:
    isins = [ins.isin for ins in INSTRUMENTS] + [ins.isin for ins in EXTRA_INSTRUMENTS]
    return {isin: index for index, isin in enumerate(isins, start=1)}


LEDGER_ACCOUNT_IDS = _extra_account_key_ids()
LEDGER_INSTRUMENT_IDS = _extra_instrument_ids()


@dataclass
class XRow:
    """One movement of the ledger-only scenario, with signed units (LEDGER_FORMAT.md)."""

    account: str
    kind: str
    day: date
    isin: str | None = None
    currency: str = "EUR"
    units: Decimal | None = None
    price: Decimal | None = None
    amount: Decimal = ZERO
    tax: Decimal | None = None
    cost_override: Decimal | None = None
    pair: int | None = None
    text: str = ""
    split_from: int | None = None
    split_to: int | None = None


def _walk(
    seed: int, label: str, start: Decimal, days: list[date], low: int, high: int
) -> dict[date, Decimal]:
    """Seeded random walk on `days`, steps in basis points, 4 decimals (like build_prices)."""
    rng = random.Random(f"{seed}:{label}")
    series: dict[date, Decimal] = {}
    value = start
    for index, day in enumerate(days):
        if index:
            factor = Decimal(10000 + rng.randint(low, high)) / Decimal(10000)
            value = (value * factor).quantize(Decimal("0.0001"), rounding=ROUND_HALF_EVEN)
        assert value > 0
        series[day] = value
    return series


def build_extra_rows(seed: int, prices: dict[str, dict[date, Decimal]]) -> list[XRow]:
    """Seeded calendar of the ledger-only scenario: dates, amounts and counts depend on the seed."""
    rng = random.Random(f"{seed}:scenario")
    trade_days = list(weekdays(START, EXTRA_LAST_EVENT_DAY))
    used: dict[str, set[date]] = defaultdict(set)
    plan: list[tuple[date, int, str, dict[str, object]]] = []

    def pick(
        account: str, candidates: list[date] | None = None, source: random.Random = rng
    ) -> date:
        pool = trade_days if candidates is None else candidates
        while True:
            day = pool[source.randrange(len(pool))]
            if day not in used[account]:
                used[account].add(day)
                return day

    def add(day: date, kind: str, **params: object) -> None:
        plan.append((day, len(plan), kind, params))

    def from_year(year: int) -> list[date]:
        return [d for d in trade_days if d.year >= year]

    open_eur = cents(Decimal(rng.randrange(2000000, 2500000, 100)) / 100)
    open_usd = cents(Decimal(rng.randrange(1500000, 1800000, 100)) / 100)

    # X06 -> X10: cash transfers in transit for 1 to 5 calendar days.
    for _ in range(rng.randint(3, 5)):
        add(
            pick("X06"),
            "cash_transfer",
            amount=cents(Decimal(rng.randrange(20000, 90000, 500)) / 100),
            lag=rng.randint(1, 5),
        )
    # X07 switch F6 -> F7 in transit; the destination weekday is chosen so that prices exist.
    # Two early purchases of G6 guarantee holdings for the switch, the sale and the fee in units.
    add(
        pick("X07", [d for d in trade_days if d.year == 2021]),
        "fund_buy",
        key="G6",
        budget=cents(Decimal(rng.randrange(50000, 200000, 100)) / 100),
    )
    add(
        pick("X07", [d for d in trade_days if d.year == 2022]),
        "fund_buy",
        key="G6",
        budget=cents(Decimal(rng.randrange(50000, 200000, 100)) / 100),
    )
    switch_day = pick("X07", from_year(2023))
    lags = [k for k in range(1, 6) if (switch_day + timedelta(days=k)).weekday() < 5]
    switch_lag = rng.choice(lags)
    used["X07"].add(switch_day + timedelta(days=switch_lag))
    add(switch_day, "switch", lag=switch_lag, share=Decimal("0.5"))
    # X07: buys from outside, custody fees charged outside, a fee in units, a partial sale.
    for _ in range(rng.randint(2, 4)):
        add(
            pick("X07"),
            "fund_buy",
            key=rng.choice(("G6", "G7")),
            budget=cents(Decimal(rng.randrange(50000, 200000, 100)) / 100),
        )
    # Custody fees start after the first purchase of 2021, so the account is never empty when charged.
    for year in range(START.year + 1, END.year + 1):
        add(
            pick("X07", [d for d in trade_days if d.year == year]),
            "custody_fee",
            amount=-cents(Decimal(rng.randrange(200, 800, 10)) / 100),
        )
    add(pick("X07", from_year(2023)), "fee_units", fraction=Decimal("0.01"))
    add(pick("X07", from_year(2024)), "fund_sale", share=Decimal("0.2"))
    # X08 (settles in X06): ETF purchases and a sale, a dividend, an unpaired entry with
    # cost_override and a negative unit adjustment. One purchase in 2021 gives the ETF units
    # before its 10:1 reverse split (SPLITS).
    add(
        pick("X08", [d for d in trade_days if d.year == 2021]),
        "settle_buy",
        budget=cents(Decimal(rng.randrange(10000, 40000, 100)) / 100),
    )
    for _ in range(rng.randint(4, 7)):
        add(
            pick("X08"), "settle_buy", budget=cents(Decimal(rng.randrange(10000, 40000, 100)) / 100)
        )
    add(
        pick("X08", from_year(2023)),
        "settle_dividend",
        per_unit=Decimal(rng.randrange(25, 46)) / 100,
    )
    add(pick("X08", from_year(2024)), "settle_sale", share=Decimal("0.4"))
    unpaired_day = pick("X08")
    add(
        unpaired_day,
        "unpaired_in",
        units=Decimal(rng.randint(3, 8)),
        factor=Decimal(rng.randrange(70, 96)) / 100,
    )
    later = [d for d in trade_days if d > unpaired_day]
    add(pick("X08", later), "unit_adjust", units=Decimal(rng.randint(1, 2)))
    # X09 (USD cash box): purchases, a dividend and a sale of a USD instrument.
    for _ in range(rng.randint(3, 5)):
        add(pick("X09"), "usd_buy", budget=cents(Decimal(rng.randrange(50000, 150000, 100)) / 100))
    add(pick("X09", from_year(2024)), "usd_dividend", per_unit=Decimal(rng.randrange(20, 41)) / 100)
    add(pick("X09", from_year(2025)), "usd_sale", share=Decimal("0.3"))
    # X08 (EUR) buys the ETC G10 and X09 (USD) buys the stock G11, with their own seeded source.
    # The first buy of each is in 2021, so the first movement is at least a year before the end.
    # The ETC is partly sold in 2024 or later.
    listed = random.Random(f"{seed}:scenario:listed")
    for _ in range(listed.randint(3, 4)):
        add(
            pick("X08", source=listed),
            "etc_buy",
            budget=cents(Decimal(listed.randrange(20000, 60000, 100)) / 100),
        )
    add(
        pick("X08", [d for d in trade_days if d.year == 2021], listed),
        "etc_buy",
        budget=cents(Decimal(listed.randrange(20000, 60000, 100)) / 100),
    )
    add(pick("X08", from_year(2024), listed), "etc_sale", share=Decimal("0.3"))
    for _ in range(listed.randint(2, 3)):
        add(
            pick("X09", source=listed),
            "stock_buy",
            budget=cents(Decimal(listed.randrange(50000, 150000, 100)) / 100),
        )
    add(
        pick("X09", [d for d in trade_days if d.year == 2021], listed),
        "stock_buy",
        budget=cents(Decimal(listed.randrange(50000, 150000, 100)) / 100),
    )

    for split in SPLITS:
        add(
            split.day,
            "split",
            account=split.account,
            key=split.key,
            split_from=split.split_from,
            split_to=split.split_to,
        )

    rows: list[XRow] = []
    units: dict[tuple[str, str], Decimal] = defaultdict(lambda: ZERO)
    pairs = 0
    for day, _, kind, p in sorted(
        plan, key=lambda entry: (entry[0], entry[2] != "split", entry[1])
    ):
        if kind == "cash_transfer":
            amount = p["amount"]
            assert isinstance(amount, Decimal)
            pairs += 1
            rows.append(
                XRow(
                    "X06",
                    "transfer_out",
                    day,
                    amount=-amount,
                    pair=pairs,
                    text="Transferencia a ahorro extra",
                )
            )
            rows.append(
                XRow(
                    "X10",
                    "transfer_in",
                    day + timedelta(days=int(p["lag"])),  # type: ignore[call-overload]
                    amount=amount,
                    pair=pairs,
                    text="Transferencia desde cuenta extra",
                )
            )
        elif kind == "switch":
            src, dst = EXTRA_BY_KEY["G6"], EXTRA_BY_KEY["G7"]
            arrival = day + timedelta(days=int(p["lag"]))  # type: ignore[call-overload]
            px_out, px_in = prices[src.isin][day], prices[dst.isin][arrival]
            units_out = (units[("X07", src.isin)] * p["share"]).quantize(  # type: ignore[operator]
                FUND_UNIT_STEP, rounding=ROUND_DOWN
            )
            if units_out > 0:
                m = units_out * px_out
                units_in = (m / px_in).quantize(dst.lot_step, rounding=ROUND_DOWN)
                pairs += 1
                rows.append(
                    XRow(
                        "X07",
                        "transfer_out",
                        day,
                        src.isin,
                        units=-units_out,
                        price=px_out,
                        pair=pairs,
                        text=src.name,
                    )
                )
                rows.append(
                    XRow(
                        "X07",
                        "transfer_in",
                        arrival,
                        dst.isin,
                        units=units_in,
                        price=px_in,
                        pair=pairs,
                        text=dst.name,
                    )
                )
                units[("X07", src.isin)] -= units_out
                units[("X07", dst.isin)] += units_in
        elif kind == "fund_buy":
            ins = EXTRA_BY_KEY[str(p["key"])]
            px = prices[ins.isin][day]
            buy = (p["budget"] / px).quantize(ins.lot_step, rounding=ROUND_DOWN)  # type: ignore[operator]
            if buy > 0:
                rows.append(
                    XRow(
                        "X07",
                        "buy",
                        day,
                        ins.isin,
                        units=buy,
                        price=px,
                        amount=-cents(buy * px),
                        text=ins.name,
                    )
                )
                units[("X07", ins.isin)] += buy
        elif kind == "custody_fee":
            rows.append(
                XRow(
                    "X07", "fee", day, amount=p["amount"], text="Comision de custodia cobrada fuera"
                )
            )  # type: ignore[arg-type]
        elif kind == "fee_units":
            ins = EXTRA_BY_KEY["G6"]
            held = units[("X07", ins.isin)]
            fee = (held * p["fraction"]).quantize(ins.lot_step, rounding=ROUND_DOWN)  # type: ignore[operator]
            if fee > 0:
                px = prices[ins.isin][day]
                rows.append(
                    XRow(
                        "X07",
                        "fee",
                        day,
                        ins.isin,
                        units=-fee,
                        price=px,
                        text="Comision de gestion en participaciones",
                    )
                )
                units[("X07", ins.isin)] -= fee
        elif kind == "fund_sale":
            ins = EXTRA_BY_KEY["G6"]
            sold = (units[("X07", ins.isin)] * p["share"]).quantize(
                ins.lot_step, rounding=ROUND_DOWN
            )  # type: ignore[operator]
            if sold > 0:
                px = prices[ins.isin][day]
                rows.append(
                    XRow(
                        "X07",
                        "sell",
                        day,
                        ins.isin,
                        units=-sold,
                        price=px,
                        amount=cents(sold * px),
                        text=ins.name,
                    )
                )
                units[("X07", ins.isin)] -= sold
        elif kind == "settle_buy":
            ins = EXTRA_BY_KEY["G8"]
            px = prices[ins.isin][day]
            buy = (p["budget"] / px).quantize(ONE, rounding=ROUND_DOWN)  # type: ignore[operator]
            if buy > 0:
                rows.append(
                    XRow(
                        "X08",
                        "buy",
                        day,
                        ins.isin,
                        units=buy,
                        price=px,
                        amount=-cents(buy * px),
                        text=ins.name,
                    )
                )
                units[("X08", ins.isin)] += buy
        elif kind == "settle_dividend":
            ins = EXTRA_BY_KEY["G8"]
            held = units[("X08", ins.isin)]
            if held > 0:
                gross = cents(held * p["per_unit"])  # type: ignore[operator]
                tax = cents(gross * WITHHOLDING_RATE)
                rows.append(
                    XRow(
                        "X08", "dividend", day, ins.isin, amount=gross - tax, tax=tax, text=ins.name
                    )
                )
        elif kind == "settle_sale":
            ins = EXTRA_BY_KEY["G8"]
            sold = (units[("X08", ins.isin)] * p["share"]).quantize(ONE, rounding=ROUND_DOWN)  # type: ignore[operator]
            if sold > 0:
                px = prices[ins.isin][day]
                rows.append(
                    XRow(
                        "X08",
                        "sell",
                        day,
                        ins.isin,
                        units=-sold,
                        price=px,
                        amount=cents(sold * px),
                        text=ins.name,
                    )
                )
                units[("X08", ins.isin)] -= sold
        elif kind == "unpaired_in":
            ins = EXTRA_BY_KEY["G8"]
            px = prices[ins.isin][day]
            count = p["units"]
            assert isinstance(count, Decimal)
            rows.append(
                XRow(
                    "X08",
                    "transfer_in",
                    day,
                    ins.isin,
                    units=count,
                    price=px,
                    cost_override=cents(count * px * p["factor"]),  # type: ignore[operator]
                    text="Entrada sin pareja",
                )
            )
            units[("X08", ins.isin)] += count
        elif kind == "unit_adjust":
            ins = EXTRA_BY_KEY["G8"]
            count = p["units"]
            assert isinstance(count, Decimal)
            if units[("X08", ins.isin)] >= count:
                px = prices[ins.isin][day]
                rows.append(
                    XRow(
                        "X08",
                        "adjustment",
                        day,
                        ins.isin,
                        units=-count,
                        price=px,
                        text="Ajuste de unidades negativo",
                    )
                )
                units[("X08", ins.isin)] -= count
        elif kind == "usd_buy":
            ins = EXTRA_BY_KEY["G9"]
            px = prices[ins.isin][day]
            buy = (p["budget"] / px).quantize(ONE, rounding=ROUND_DOWN)  # type: ignore[operator]
            if buy > 0:
                rows.append(
                    XRow(
                        "X09",
                        "buy",
                        day,
                        ins.isin,
                        "USD",
                        units=buy,
                        price=px,
                        amount=-cents(buy * px),
                        text=ins.name,
                    )
                )
                units[("X09", ins.isin)] += buy
        elif kind == "usd_dividend":
            ins = EXTRA_BY_KEY["G9"]
            held = units[("X09", ins.isin)]
            if held > 0:
                gross = cents(held * p["per_unit"])  # type: ignore[operator]
                tax = cents(gross * WITHHOLDING_USD)
                rows.append(
                    XRow(
                        "X09",
                        "dividend",
                        day,
                        ins.isin,
                        "USD",
                        amount=gross - tax,
                        tax=tax,
                        text=ins.name,
                    )
                )
        elif kind == "usd_sale":
            ins = EXTRA_BY_KEY["G9"]
            sold = (units[("X09", ins.isin)] * p["share"]).quantize(ONE, rounding=ROUND_DOWN)  # type: ignore[operator]
            if sold > 0:
                px = prices[ins.isin][day]
                rows.append(
                    XRow(
                        "X09",
                        "sell",
                        day,
                        ins.isin,
                        "USD",
                        units=-sold,
                        price=px,
                        amount=cents(sold * px),
                        text=ins.name,
                    )
                )
                units[("X09", ins.isin)] -= sold
        elif kind in ("etc_buy", "stock_buy"):
            account = "X08" if kind == "etc_buy" else "X09"
            ins = EXTRA_BY_KEY["G10" if kind == "etc_buy" else "G11"]
            px = prices[ins.isin][day]
            buy = (p["budget"] / px).quantize(ONE, rounding=ROUND_DOWN)  # type: ignore[operator]
            if buy > 0:
                rows.append(
                    XRow(
                        account,
                        "buy",
                        day,
                        ins.isin,
                        ins.currency,
                        units=buy,
                        price=px,
                        amount=-cents(buy * px),
                        text=ins.name,
                    )
                )
                units[(account, ins.isin)] += buy
        elif kind == "etc_sale":
            ins = EXTRA_BY_KEY["G10"]
            sold = (units[("X08", ins.isin)] * p["share"]).quantize(ONE, rounding=ROUND_DOWN)  # type: ignore[operator]
            if sold > 0:
                px = prices[ins.isin][day]
                rows.append(
                    XRow(
                        "X08",
                        "sell",
                        day,
                        ins.isin,
                        ins.currency,
                        units=-sold,
                        price=px,
                        amount=cents(sold * px),
                        text=ins.name,
                    )
                )
                units[("X08", ins.isin)] -= sold
        elif kind == "split":
            account, ins = str(p["account"]), EXTRA_BY_KEY[str(p["key"])]
            held = units[(account, ins.isin)]
            if held <= 0:
                raise ValueError("split of a position without units")
            old, new = p["split_from"], p["split_to"]
            assert isinstance(old, int)
            assert isinstance(new, int)
            rows.append(
                XRow(
                    account,
                    "split",
                    day,
                    ins.isin,
                    ins.currency,
                    text=ins.name,
                    split_from=old,
                    split_to=new,
                )
            )
            units[(account, ins.isin)] = held * new / old
        else:  # pragma: no cover - defensive
            raise ValueError(kind)

    openings: list[XRow] = []
    for key, amount, currency in (("X06", open_eur, "EUR"), ("X09", open_usd, "USD")):
        first = min(row.day for row in rows if row.account == key)
        openings.append(
            XRow(
                key,
                "adjustment",
                first - timedelta(days=1),
                currency=currency,
                amount=amount,
                text="Saldo inicial",
            )
        )
    return openings + rows


def _extra_movements(rows: list[XRow], first_id: int) -> list[dict[str, object]]:
    seq_counter: dict[tuple[str, date], int] = defaultdict(int)
    out: list[dict[str, object]] = []
    legs_by_pair: dict[int, list[int]] = defaultdict(list)
    for index, row in enumerate(rows):
        movement_id = first_id + index
        seq = seq_counter[(row.account, row.day)]
        seq_counter[(row.account, row.day)] += 1
        if row.pair is not None:
            legs_by_pair[row.pair].append(movement_id)
        out.append(
            {
                "id": movement_id,
                "account_id": LEDGER_ACCOUNT_IDS[row.account],
                "instrument_id": LEDGER_INSTRUMENT_IDS[row.isin] if row.isin is not None else None,
                "type": row.kind,
                "trade_date": row.day.isoformat(),
                "seq": seq,
                "units": None if row.units is None else dec_text(row.units, UNITS_TEXT),
                "price": None if row.price is None else dec_text(row.price, PRICE_TEXT),
                "amount": dec_text(row.amount, MONEY_TEXT),
                "currency": row.currency,
                "amount_base": None,
                "fee": None,
                "tax": None if row.tax is None else dec_text(row.tax, MONEY_TEXT),
                "cost_override": None
                if row.cost_override is None
                else dec_text(row.cost_override, MONEY_TEXT),
                "cash_account_id": None,
                "transfer_peer_id": None,
                "description": row.text,
                "counterparty": None,
                **(
                    {"split_from": row.split_from, "split_to": row.split_to}
                    if row.kind == "split"
                    else {}
                ),
            }
        )
    for legs in legs_by_pair.values():
        assert len(legs) == 2
        first, second = legs
        out[first - first_id]["transfer_peer_id"] = second
        out[second - first_id]["transfer_peer_id"] = first
    return out


def build_ledger_document(
    ledger: Ledger,
    prices: Prices,
    seed: int,
    extra_prices: dict[str, dict[date, Decimal]],
    usd_rates: dict[date, Decimal],
    extra_rows: list[XRow],
) -> dict[str, object]:
    institution_ids: dict[str, int] = {}
    for acc in ACCOUNTS:
        institution_ids.setdefault(acc.entity, len(institution_ids) + 1)
    for acc in EXTRA_ACCOUNTS:
        institution_ids.setdefault(acc.institution, len(institution_ids) + 1)
    holder_ids = {code: index for index, code in enumerate(HOLDERS, start=1)}
    accounts: list[dict[str, object]] = []
    for acc in ACCOUNTS:
        maturity = TERM_DEPOSIT_MATURITY.get(acc.code)
        accounts.append(
            {
                "id": LEDGER_ACCOUNT_IDS[acc.code],
                "institution_id": institution_ids[acc.entity],
                "name": acc.name,
                "type": acc.account_type,
                "currency": "EUR",
                "cash_tracking": True,
                "track_cashflow": acc.account_type in CASHFLOW_TYPES,
                "settlement_account_id": None,
                "counts_as_liquidity": acc.account_type in CASHFLOW_TYPES,
                "maturity_on": None if maturity is None else maturity.isoformat(),
                "holders": [
                    {"holder_id": holder_ids[code], "share_pct": dec_text(Decimal(pct), MONEY_TEXT)}
                    for code, pct in acc.owners
                ],
            }
        )
    for acc in EXTRA_ACCOUNTS:
        accounts.append(
            {
                "id": LEDGER_ACCOUNT_IDS[acc.key],
                "institution_id": institution_ids[acc.institution],
                "name": acc.name,
                "type": acc.account_type,
                "currency": acc.currency,
                "cash_tracking": acc.cash_tracking,
                "track_cashflow": acc.account_type in CASHFLOW_TYPES,
                "settlement_account_id": None
                if acc.settlement is None
                else LEDGER_ACCOUNT_IDS[acc.settlement],
                "counts_as_liquidity": acc.account_type in CASHFLOW_TYPES,
                "maturity_on": None,
                "holders": [{"holder_id": holder_ids[acc.owner], "share_pct": "100.0000"}],
            }
        )
    instruments: list[dict[str, object]] = [
        {
            "id": LEDGER_INSTRUMENT_IDS[ins.isin],
            "isin": ins.isin,
            "ticker": None,
            "name": ins.name,
            "kind": ins.kind,
            "asset_class": ASSET_CLASS[ins.key],
            "currency": "EUR",
        }
        for ins in INSTRUMENTS
    ]
    instruments += [
        {
            "id": LEDGER_INSTRUMENT_IDS[ins.isin],
            "isin": ins.isin,
            "ticker": ins.ticker,
            "name": ins.name,
            "kind": ins.kind,
            "asset_class": ins.asset_class,
            "currency": ins.currency,
        }
        for ins in EXTRA_INSTRUMENTS
    ]
    price_json: dict[str, object] = {
        str(LEDGER_INSTRUMENT_IDS[ins.isin]): [
            [day.isoformat(), dec_text(price, PRICE_TEXT)]
            for day, price in sorted(prices[ins.key].items())
        ]
        for ins in INSTRUMENTS
    }
    price_json.update(
        {
            str(LEDGER_INSTRUMENT_IDS[ins.isin]): [
                [day.isoformat(), dec_text(price, PRICE_TEXT)]
                for day, price in sorted(extra_prices[ins.isin].items())
            ]
            for ins in EXTRA_INSTRUMENTS
        }
    )
    movements = _ledger_movements(ledger)
    movements += _extra_movements(extra_rows, len(movements) + 1)
    return {
        "schema": 1,
        "description": "Invented demo ledger (not real data)",
        "seed": seed,
        "base_currency": "EUR",
        "period": {"start": START.isoformat(), "end": END.isoformat()},
        "institutions": [
            {"id": index, "name": name, "country": None} for name, index in institution_ids.items()
        ],
        "holders": [
            {
                "id": holder_ids[code],
                "display_name": name,
                "sensor_slug": name.lower().replace(" ", "_"),
            }
            for code, name in HOLDERS.items()
        ],
        "accounts": accounts,
        "instruments": instruments,
        "movements": movements,
        "prices": price_json,
        "fx_rates": {
            "USD": [
                [day.isoformat(), dec_text(rate, RATE_TEXT)]
                for day, rate in sorted(usd_rates.items())
            ]
        },
    }


def check_oracle(
    oracle: dict[str, object], ledger: Ledger, prices: Prices, expected: dict[str, object]
) -> None:
    """The oracle must agree with the generator's own state and with posiciones_finales.json."""
    account_ids = {acc.code: LEDGER_ACCOUNT_IDS[acc.code] for acc in ACCOUNTS}
    instrument_ids = {ins.key: LEDGER_INSTRUMENT_IDS[ins.isin] for ins in INSTRUMENTS}
    cash = {row["account_id"]: Decimal(str(row["balance"])) for row in oracle["cash"]}  # type: ignore[index]
    for acc in ACCOUNTS:
        assert cash[account_ids[acc.code]] == ledger.balance(acc.code), acc.code
    holdings = {(row["account_id"], row["instrument_id"]): row for row in oracle["holdings"]}  # type: ignore[index]
    for acc in ACCOUNTS:
        for ins in INSTRUMENTS:
            key = (account_ids[acc.code], instrument_ids[ins.key])
            lots = ledger.lots.get((acc.code, ins.key), [])
            units = sum((lot.units for lot in lots), ZERO)
            if units <= 0:
                assert key not in holdings, key
                continue
            row = holdings[key]
            assert Decimal(str(row["units"])) == units, key  # type: ignore[arg-type]
            assert Decimal(str(row["cost"])) == sum((lot.cost for lot in lots), ZERO), key  # type: ignore[arg-type]
            assert Decimal(str(row["price"])) == prices[ins.key][END], key  # type: ignore[arg-type]
    # Same figures as the existing expected/posiciones_finales.json (written from the same state).
    isin_ids = {ins.isin: instrument_ids[ins.key] for ins in INSTRUMENTS}
    for block in expected["accounts"]:  # type: ignore[attr-defined]
        account = account_ids[block["code"]]
        assert cash[account] == Decimal(block["cash_balance"]), block["code"]
        for pos in block["positions"]:
            row = holdings[(account, isin_ids[pos["isin"]])]
            assert Decimal(str(row["units"])) == Decimal(pos["units"]), pos["isin"]  # type: ignore[arg-type]
            assert Decimal(str(row["cost"])) == Decimal(pos["fifo_cost"]), pos["isin"]  # type: ignore[arg-type]
            assert abs(Decimal(str(row["value"])) - Decimal(pos["market_value"])) <= CENTS, pos[
                "isin"
            ]  # type: ignore[arg-type]


def check_extra_oracle(oracle: dict[str, object], rows: list[XRow]) -> None:
    """The oracle's cash and units of the ledger-only scenario equal the rows' own sums."""
    cash: dict[str, Decimal] = defaultdict(lambda: ZERO)
    units: dict[tuple[str, str], Decimal] = defaultdict(lambda: ZERO)
    for row in rows:
        box = SETTLES_IN.get(row.account, row.account)
        if box in EXTRA_CASH_KEYS and row.amount != 0:
            cash[box] += row.amount
        if row.units is not None and row.isin is not None:
            units[(row.account, row.isin)] += row.units
        if row.kind == "split" and row.isin is not None:
            assert row.split_from
            assert row.split_to
            key_split = (row.account, row.isin)
            units[key_split] = units[key_split] * row.split_to / row.split_from
    oracle_cash = {
        row["account_id"]: Decimal(str(row["balance"]))  # type: ignore[index]
        for row in oracle["cash"]
    }  # type: ignore[index]
    for key in EXTRA_CASH_KEYS:
        assert oracle_cash[LEDGER_ACCOUNT_IDS[key]] == cash[key], key
    for key in ("X07", "X08"):
        assert LEDGER_ACCOUNT_IDS[key] not in oracle_cash, key
    holdings = {
        (row["account_id"], row["instrument_id"]): row  # type: ignore[index]
        for row in oracle["holdings"]
    }  # type: ignore[index]
    for (key, isin), held in units.items():
        account_id, instrument_id = LEDGER_ACCOUNT_IDS[key], LEDGER_INSTRUMENT_IDS[isin]
        if held > 0:
            assert Decimal(str(holdings[(account_id, instrument_id)]["units"])) == held, (key, isin)  # type: ignore[index]
        else:
            assert (account_id, instrument_id) not in holdings, (key, isin)


# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# Entry point.
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Initial-load fixture (phase 4, SPEC 6.3): the trimmed ledger and its oracle.
# ---------------------------------------------------------------------------

POSITIONS_LATE = date(2024, 12, 31)  # second valuation date of the positions files
INSTRUMENT_BY_LEDGER_ID = {LEDGER_INSTRUMENT_IDS[ins.isin]: ins for ins in INSTRUMENTS}


def check_statements(ledger: Ledger, oracle: dict[str, Any]) -> None:
    """The last balance of each cash statement equals the reference cash at the end."""
    cash = {row["account_id"]: Decimal(row["balance"]) for row in oracle["cash"]}
    for code in ("FD01", "BR01", "DP01", "TC01"):
        assert cash[LEDGER_ACCOUNT_IDS[code]] == ledger.balance(code), code


def _json_text(value: object) -> str:
    return json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def generate(out: Path, seed: int, large: bool = False) -> None:
    _sanity_checks()
    prices = build_prices(seed)
    ledger = run_ledger(prices)
    for acc in ACCOUNTS:
        if acc.account_type == "credit_card":
            assert ledger.balance(acc.code) <= 0, acc.code  # a card owes, it never holds cash
        else:
            assert ledger.balance(acc.code) >= 0, acc.code  # demo accounts never overdraw
    out.mkdir(parents=True, exist_ok=True)

    # Bank files. Each writer returns the expected import result of its own file.
    expects: dict[str, dict[str, object]] = {}
    fund_ops = [op for op in ledger.ops if op.account == "FD01"]
    expects["fondos_gestora_operaciones.csv"] = write_fund_operations(
        ledger,
        fund_ops,
        out / "fondos_gestora_operaciones.csv",
        file_name="fondos_gestora_operaciones.csv",
        profile="fondos_gestora_csv.yaml",
    )
    expects["banco_cuenta_corriente.csv"] = write_current_account(
        ledger, out / "banco_cuenta_corriente.csv"
    )
    expects["banco_cuenta_ahorro.csv"] = write_savings_fixed(
        ledger, out / "banco_cuenta_ahorro.csv"
    )
    expects["tarjeta_credito_extracto.csv"] = write_credit_card_csv(
        ledger, out / "tarjeta_credito_extracto.csv"
    )
    expects["operaciones_broker.xls"] = write_broker_html(ledger, out / "operaciones_broker.xls")
    expects["extracto_deposito.xlsx"] = write_deposit_xlsx(ledger, out / "extracto_deposito.xlsx")
    expects["fondos_gestora_efectivo.csv"] = write_fund_cash_csv(
        ledger, out / "fondos_gestora_efectivo.csv"
    )
    expects["extracto_deposito_efectivo.csv"] = write_deposit_cash_csv(
        ledger, out / "extracto_deposito_efectivo.csv"
    )
    expects["operaciones_broker_efectivo.xlsx"] = write_broker_cash_xlsx(
        ledger, out / "operaciones_broker_efectivo.xlsx"
    )
    expects["precios_historicos.xls"] = write_prices_xls(prices, out / "precios_historicos.xls")
    write_prices(prices, out / "precios_diarios.csv")
    if large:
        expects["fondos_gestora_operaciones_grande.csv"] = write_fund_operations(
            ledger,
            build_large_ops(seed, prices, LARGE_ROWS),
            out / "fondos_gestora_operaciones_grande.csv",
            file_name="fondos_gestora_operaciones_grande.csv",
            profile="fondos_gestora_csv.yaml",
        )

    expected = build_expected(ledger, prices, seed)
    text = json.dumps(expected, indent=2, ensure_ascii=False) + "\n"
    _write(out / "expected" / "posiciones_finales.json", text.encode("utf-8"))
    # Ledger-only scenario: extra prices and a USD series, both seeded (not in the bank files).
    days = list(weekdays(START, END))
    extra_prices = {
        ins.isin: _walk(seed, f"price:{ins.isin}", ins.start_price, days, -95, 105)
        for ins in EXTRA_INSTRUMENTS
    }
    apply_splits(extra_prices)
    usd_rates = _walk(seed, "fx:USD", Decimal("1.0850"), days, -60, 60)
    extra_rows = build_extra_rows(seed, extra_prices)
    # Canonical ledger, then the oracle computed from the file's own content (not from memory).
    ledger_text = _json_text(
        build_ledger_document(ledger, prices, seed, extra_prices, usd_rates, extra_rows)
    )
    _write(out / "ledger" / "demo-ledger.json", ledger_text.encode("utf-8"))
    full = json.loads(ledger_text)
    oracle = compute_oracle(full)
    check_oracle(oracle, ledger, prices, expected)
    check_extra_oracle(oracle, extra_rows)
    _write(out / "expected" / "oracle.json", _json_text(oracle).encode("utf-8"))
    check_statements(ledger, oracle)

    # Household income, expenses and savings (SPEC 5.10, phase 4b): example rules on the book.
    assert {LEDGER_ACCOUNT_IDS[c] for c in ("CC01", "AH01", "TC01")} <= {
        a["id"] for a in full["accounts"] if a["track_cashflow"]
    }
    rules = load_rules(
        yaml.safe_load(RULES_FILE.read_text(encoding="utf-8"))["rules"], LEDGER_ACCOUNT_IDS
    )
    cashflow = cashflow_compute(full, rules, LEDGER_ACCOUNT_IDS, seed)
    _write(out / "expected" / "cashflow_monthly.json", _json_text(cashflow).encode("utf-8"))
    # Reports of income and expenses (SPEC 5.11, phase 8a), from the same categories.
    reports = reports_compute(full, cashflow, seed)
    _write(out / "expected" / "reports.json", _json_text(reports).encode("utf-8"))

    # Positions files (phase 4): one sheet per bank account, cash line included, at three dates.
    # The 2022-12-30 pair is the initial-load fixture: the same positions with and without cost.
    late = compute_oracle(full, as_of=POSITIONS_LATE)
    at_cutoff = compute_oracle(full, as_of=CUTOFF)
    expects["posiciones_2025-12-31.xlsx"] = write_positions_file(
        ledger, oracle, END, out / "posiciones_2025-12-31.xlsx",
        file_name="posiciones_2025-12-31.xlsx", profile="posiciones_xlsx.yaml", with_cost=False,
    )  # fmt: skip
    expects["posiciones_2024-12-31.xlsx"] = write_positions_file(
        ledger, late, POSITIONS_LATE, out / "posiciones_2024-12-31.xlsx",
        file_name="posiciones_2024-12-31.xlsx", profile="posiciones_xlsx.yaml", with_cost=False,
    )  # fmt: skip
    expects["posiciones_2022-12-30.xlsx"] = write_positions_file(
        ledger, at_cutoff, CUTOFF, out / "posiciones_2022-12-30.xlsx",
        file_name="posiciones_2022-12-30.xlsx", profile="posiciones_xlsx.yaml", with_cost=False,
    )  # fmt: skip
    expects["posiciones_2022-12-30_coste.xlsx"] = write_positions_file(
        ledger, at_cutoff, CUTOFF, out / "posiciones_2022-12-30_coste.xlsx",
        file_name="posiciones_2022-12-30_coste.xlsx", profile="posiciones_coste_xlsx.yaml",
        with_cost=True,
    )  # fmt: skip

    # Initial load (SPEC 6.3): the trimmed ledger and the oracle of its opening positions.
    trimmed = trim_ledger(full)
    _write(out / "ledger" / "demo-ledger-trimmed.json", _json_text(trimmed).encode("utf-8"))
    labels = {LEDGER_ACCOUNT_IDS[acc.code]: (acc.code, acc.name) for acc in ACCOUNTS}
    isins = {LEDGER_INSTRUMENT_IDS[ins.isin]: ins.isin for ins in INSTRUMENTS}
    opening = build_opening_expected(
        full, trimmed,
        file_with_cost="posiciones_2022-12-30_coste.xlsx",
        profile_with_cost="posiciones_coste_xlsx.yaml",
        file_without_cost="posiciones_2022-12-30.xlsx",
        profile_without_cost="posiciones_xlsx.yaml",
        isins=isins, labels=labels, as_of=END,
    )  # fmt: skip
    _write(out / "expected" / "opening_trimmed.json", _json_text(opening).encode("utf-8"))

    for name, expect in expects.items():
        _write(out / "expected" / "imports" / f"{name}.json", _json_text(expect).encode("utf-8"))

    # Portfolio Performance file (SPEC 6.1): the part of the same book that PP can express, its
    # canonical ledger and the independent oracle of that ledger.
    projected = project_ledger(full)
    _write(out / "pp" / "demo-portfolio.xml", render_xml(projected).encode("utf-8"))
    _write(out / "pp" / "demo-ledger-pp.json", _json_text(projected).encode("utf-8"))
    _write(
        out / "expected" / "pp_oracle.json", _json_text(compute_oracle(projected)).encode("utf-8")
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate invented demo data for Caudal.")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="output directory")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="random seed (default: 42)")
    parser.add_argument(
        "--large",
        action="store_true",
        help=f"also write a {LARGE_ROWS}-row fund CSV for volume tests",
    )
    args = parser.parse_args(argv)
    generate(args.out, args.seed, large=args.large)
    print(f"Demo data written to {args.out} (seed={args.seed}). All data is invented.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
