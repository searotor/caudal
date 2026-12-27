"""An invented household with a long history, for the figures snapshot and the timings.

Every holder, entity, account, instrument, price, payee and movement is **invented** and fully
determined by the seed. Standard library only; nothing here imports `app/`. The document follows
`demo/LEDGER_FORMAT.md` (amounts as fixed-scale text) with more keys, for what the bank files of
the demo do not carry:

- `movements[]` also has `value_date` and `category` (a SPEC 4.2 code or `null`);
- `groups`: one-to-many fund switches, `{"single", "many": [[movement id, weight]], "residual"}`;
- `deposits`, `loans`, `assets`, `index` (a manual monthly series), `planned_items`;
- `snapshots`: positions and cash declared by the entity; one of them does not match on purpose.

Ten years give about 40 000 movements in 12 accounts, two currencies and 30 instruments.
"""

from __future__ import annotations

import calendar
import random
from collections import defaultdict
from collections.abc import Iterator
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any

from generate import make_isin

SEED = 2016
YEARS = 10
MOVEMENTS = 40_000
END = date(2025, 12, 18)  # the "today" of the household: the last month is not complete
ZERO = Decimal(0)
CENT = Decimal("0.01")
FX_SCALE = Decimal("0.0000000001")

JOINT, OWN, DOLLARS, SAVINGS, SAVINGS_B, CARD, CARD_B = 1, 2, 3, 4, 5, 6, 7
FUNDS, FUNDS_NO_CASH, BROKER, BROKER_USD, PENSION = 8, 9, 10, 11, 12

# id, entity, name, type, currency, own cash, settlement account, shares of the two holders
ACCOUNTS: tuple[tuple[int, int, str, str, str, bool, int | None, tuple[int, int]], ...] = (
    (JOINT, 1, "Cuenta comun inventada", "current", "EUR", True, None, (50, 50)),
    (OWN, 1, "Cuenta nomina inventada", "current", "EUR", True, None, (100, 0)),
    (DOLLARS, 2, "Cuenta en dolares inventada", "current", "USD", True, None, (0, 100)),
    (SAVINGS, 2, "Ahorro inventado", "savings", "EUR", True, None, (60, 40)),
    (SAVINGS_B, 1, "Ahorro inventado B", "savings", "EUR", True, None, (0, 100)),
    (CARD, 1, "Tarjeta comun inventada", "credit_card", "EUR", True, None, (50, 50)),
    (CARD_B, 1, "Tarjeta inventada B", "credit_card", "EUR", True, None, (100, 0)),
    (FUNDS, 3, "Fondos comunes inventados", "fund_account", "EUR", True, None, (50, 50)),
    (FUNDS_NO_CASH, 3, "Fondos sin caja", "fund_account", "EUR", False, JOINT, (100, 0)),
    (BROKER, 4, "Valores inventados", "brokerage", "EUR", True, None, (50, 50)),
    (BROKER_USD, 4, "Valores en dolares", "brokerage", "USD", True, None, (0, 100)),
    (PENSION, 3, "Plan inventado", "pension_plan", "EUR", False, None, (0, 100)),
)
ENTITIES = ("Banco Imaginario", "Caja Supuesta", "Gestora Figurada", "Corredor Hipotetico")
# kind, asset class, currency and how many of them: 30 in all
INSTRUMENTS = (
    ("fund", "equity", "EUR", 8),
    ("fund", "fixed_income", "EUR", 4),
    ("etf", "equity", "EUR", 6),
    ("etc", "commodity", "EUR", 1),
    ("stock", "equity", "EUR", 2),
    ("etf", "equity", "USD", 3),
    ("stock", "equity", "USD", 4),
    ("pension_plan", "mixed", "EUR", 2),
)
FUND_IDS, EUR_LISTED, USD_LISTED, PLANS = range(1, 13), range(13, 22), range(22, 29), (29, 30)
SPLIT_ID, SPLIT_RATIO = 13, 4

# payee, category, lowest and highest amount in cents, weight. A None category stays without one.
SHOPS: tuple[tuple[str, str | None, int, int, int], ...] = (
    ("Supermercado Imaginario", "expense.food.groceries", 450, 3900, 26),
    ("Fruteria Supuesta", "expense.food.groceries", 150, 1100, 12),
    ("Panaderia Figurada", "expense.food.groceries", 90, 420, 14),
    ("Cafeteria Hipotetica", "expense.food.restaurants", 120, 520, 16),
    ("Restaurante Inexistente", "expense.food.restaurants", 800, 3400, 8),
    ("Gasolinera Ficticia", "expense.transport.fuel", 1500, 4900, 6),
    ("Metro Imaginario", "expense.transport.public_transport", 120, 640, 12),
    ("Farmacia Supuesta", "expense.health", 200, 1900, 5),
    ("Libreria Figurada", "expense.leisure", 400, 2300, 4),
    ("Cine Hipotetico", "expense.leisure", 600, 1900, 3),
    ("Ropa Inexistente", "expense.shopping", 900, 6800, 4),
    ("Ferreteria Ficticia", "expense.housing.maintenance", 200, 3900, 3),
    ("Regalos Imaginarios", "expense.gifts_donations", 700, 3500, 2),
    ("Bazar Supuesto", None, 150, 2100, 5),
    ("Quiosco Figurado", None, 100, 900, 4),
)
# payee, concept, category, cents, months, day, account: what comes back every month or year
BILLS: tuple[tuple[str, str, str, int, tuple[int, ...], int, int], ...] = (
    ("Luz Ficticia SA", "Recibo luz", "expense.housing.utilities", 6200, tuple(range(1, 13)), 9, 1),
    ("Agua Ficticia SA", "Recibo agua", "expense.housing.utilities", 4100, (2, 5, 8, 11), 14, 1),
    ("Fibra Ficticia", "Cuota fibra", "expense.housing.utilities", 3990, tuple(range(1, 13)), 3, 1),
    ("Comunidad Imaginaria", "Cuota comunidad", "expense.housing.community_fees", 8500,
     tuple(range(1, 13)), 2, 1),
    ("Seguros Supuestos", "Seguro hogar", "expense.insurance", 21450, (4,), 11, 1),
    ("Seguros Supuestos", "Seguro coche", "expense.insurance", 38900, (9,), 20, 2),
    ("Ayuntamiento Imaginario", "Impuesto inmueble", "expense.taxes", 41200, (10,), 5, 1),
    ("Musica Ficticia", "Suscripcion musica", "expense.leisure.subscriptions", 1099,
     tuple(range(1, 13)), 17, 7),
    ("Gimnasio Figurado", "Cuota gimnasio", "expense.health", 3450, tuple(range(1, 13)), 4, 2),
    ("Academia Hipotetica", "Mensualidad academia", "expense.education", 12000,
     (1, 2, 3, 4, 5, 6, 9, 10, 11, 12), 6, 1),
)  # fmt: skip
LOAN = {
    "name": "Hipoteca inventada", "purpose": "mortgage", "currency": "EUR",
    "principal": "120000.0000", "n_payments": 240, "frequency": "monthly", "system": "french",
    "day_count": "30_360", "rate_type": "fixed", "initial_rate_pct": "2.4000",
}  # fmt: skip


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_EVEN)


def fixed(value: Decimal | None, places: int = 4) -> str | None:
    return None if value is None else format(value.quantize(Decimal(1).scaleb(-places)), "f")


def on_day(year: int, month: int, day: int) -> date:
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def days(first: date, last: date) -> Iterator[date]:
    for n in range((last - first).days + 1):
        yield first + timedelta(days=n)


class _Household:
    """The simulation, one day after another: it keeps units and cash to declare them later."""

    def __init__(self, seed: int, years: int, everyday: int) -> None:
        self.rng = random.Random(f"{seed}:large")
        self.first = date(END.year - years + 1, 1, 1)
        self.everyday = everyday  # purchases, spread over the whole period
        self.rows: list[dict[str, Any]] = []
        self.units: dict[tuple[int, int], Decimal] = defaultdict(lambda: ZERO)
        self.cash: dict[int, Decimal] = defaultdict(lambda: ZERO)
        self.groups: list[dict[str, Any]] = []
        self.deposits: list[dict[str, Any]] = []
        self.snapshots: list[dict[str, Any]] = []
        self.arrivals: dict[date, list[tuple[dict[str, Any], list[tuple[int, Decimal]]]]] = {}
        self.card_due: dict[int, Decimal] = defaultdict(lambda: ZERO)
        self.instruments = self._instruments()
        self.prices = {i["id"]: self._price_series(i["id"]) for i in self.instruments}
        self.fx = self._fx_series()

    # ------------------------------------------------------------------ market

    def _instruments(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for kind, asset_class, currency, count in INSTRUMENTS:
            for _ in range(count):
                n = len(out) + 1
                listed = kind in ("etf", "etc", "stock")
                out.append(
                    {
                        "id": n,
                        "isin": make_isin("QZ", f"LRG{n:06d}"),
                        "ticker": f"QZL{n:02d}" if listed else None,
                        "name": f"Instrumento inventado {n:02d}",
                        "kind": kind,
                        "asset_class": asset_class,
                        "currency": currency,
                    }
                )
        return out

    def _weekdays(self) -> list[date]:
        return [d for d in days(self.first - timedelta(days=5), END) if d.weekday() < 5]

    def _price_series(self, instrument_id: int) -> dict[date, Decimal]:
        """A walk in millionths of its own value: whole numbers, the same on every machine."""
        level = self.rng.randrange(8_000_000, 90_000_000)
        drift = self.rng.randrange(-60, 420)
        swing = self.rng.randrange(1_500, 11_000)
        out: dict[date, Decimal] = {}
        for day in self._weekdays():
            level += level * (drift + self.rng.randrange(-swing, swing + 1)) // 1_000_000
            quote = level // SPLIT_RATIO if self._after_split(instrument_id, day) else level
            out[day] = Decimal(quote).scaleb(-6)
        return out

    def _split_day(self) -> date:
        return date(self.first.year + 2, 6, 5)

    def _after_split(self, instrument_id: int, day: date) -> bool:
        return instrument_id == SPLIT_ID and day >= self._split_day()

    def _fx_series(self) -> dict[date, Decimal]:
        level = 1_120_000
        out: dict[date, Decimal] = {}
        for day in self._weekdays():
            level = min(max(level + self.rng.randrange(-5_000, 5_001), 950_000), 1_300_000)
            out[day] = Decimal(level).scaleb(-6)
        return out

    def price(self, instrument_id: int, day: date) -> Decimal:
        series = self.prices[instrument_id]
        while day not in series:
            day -= timedelta(days=1)
        return series[day]

    # ------------------------------------------------------------------ rows

    def add(self, account: int, kind: str, day: date, amount: Decimal, **extra: Any) -> dict:
        currency = "USD" if account in (DOLLARS, BROKER_USD) else "EUR"
        row = {
            "account_id": account, "type": kind, "trade_date": day, "amount": amount,
            "currency": currency, "instrument_id": None, "units": None, "price": None,
            "fee": None, "tax": None, "description": None, "counterparty": None,
            "category": None, "value_date": None, "peer": None, "split_from": None,
            "split_to": None, **extra,
        }  # fmt: skip
        self.rows.append(row)
        if row["instrument_id"] is not None and row["units"] is not None:
            self.units[(account, row["instrument_id"])] += row["units"]
        settles = {FUNDS_NO_CASH: JOINT, PENSION: None}.get(account, account)
        if settles is not None:
            self.cash[settles] += amount
        return row

    def transfer(self, source: int, target: int, day: date, amount: Decimal, text: str) -> None:
        late = self.rng.choice((0, 0, 0, 1, 2))
        arrival = min(day + timedelta(days=late), END)
        out = self.add(source, "transfer_out", day, -amount, description=text)
        inn = self.add(target, "transfer_in", arrival, amount, description=text)
        out["peer"], inn["peer"] = inn, out

    def buy(
        self, account: int, instrument: int, day: date, spend: Decimal, fee: Decimal = ZERO
    ) -> None:
        price = self.price(instrument, day)
        places = Decimal("0.0001") if instrument in (*FUND_IDS, *PLANS) else Decimal(1)
        units = (spend / price).quantize(places)
        if units <= 0:
            return
        self.add(
            account, "buy", day, -(money(units * price) + fee), instrument_id=instrument,
            units=units, price=price, fee=fee or None, description="Compra inventada",
        )  # fmt: skip

    def sell(self, account: int, instrument: int, day: date, part: int, fee: Decimal) -> None:
        held = self.units[(account, instrument)]
        places = Decimal("0.0001") if instrument in FUND_IDS else Decimal(1)
        units = (held * part / 100).quantize(places)
        price = self.price(instrument, day)
        if units <= 0 or money(units * price) <= fee:
            return
        self.add(
            account, "sell", day, money(units * price) - fee, instrument_id=instrument,
            units=-units, price=price, fee=fee or None, description="Venta inventada",
        )  # fmt: skip

    # ------------------------------------------------------------------ one day

    def run(self) -> None:
        for account, amount in ((1, 9500), (2, 6000), (3, 1500), (4, 26000), (5, 3100)):
            self.add(
                account, "adjustment", self.first, Decimal(amount), description="Saldo inicial"
            )
        span = (END - self.first).days + 1
        for n, day in enumerate(days(self.first, END)):
            self.settle_groups(day)
            self.monthly(day)
            if day.weekday() < 5:
                self.invest(day)
            for _ in range(self.everyday * (n + 1) // span - self.everyday * n // span):
                self.purchase(day)
            self.declare(day)

    def purchase(self, day: date) -> None:
        rng = self.rng
        payee, category, low, high, _ = rng.choices(SHOPS, [s[4] for s in SHOPS])[0]
        account = rng.choices((CARD, CARD_B, JOINT, OWN, DOLLARS), (45, 25, 18, 10, 2))[0]
        amount = Decimal(rng.randrange(low, high)).scaleb(-2)
        refund = rng.randrange(150) == 0
        value_date = None
        if account in (JOINT, OWN) and rng.randrange(12) == 0:
            value_date = min(day + timedelta(days=rng.choice((-2, 1, 3))), END)
            value_date = max(value_date, self.first)
        self.add(
            account, "contribution" if refund else "withdrawal", day,
            amount if refund else -amount, description=f"Compra {payee}", counterparty=payee,
            category=category, value_date=value_date,
        )  # fmt: skip
        if account in (CARD, CARD_B):
            self.card_due[account] += -amount if refund else amount

    def monthly(self, day: date) -> None:
        rng, year, month = self.rng, day.year, day.month
        raises = year - self.first.year
        if day == on_day(year, month, 28):
            pay = Decimal(290_000 + 6_000 * raises).scaleb(-2)
            self.add(
                OWN, "contribution", day, pay * (2 if month in (6, 12) else 1),
                description="Nomina inventada", counterparty="Empresa Imaginaria SL",
                category="income.salary",
            )  # fmt: skip
        if day == on_day(year, month, 26):
            self.add(
                JOINT, "contribution", day, Decimal(265_000 + 5_000 * raises).scaleb(-2),
                description="Nomina inventada B", counterparty="Taller Supuesto SL",
                category="income.salary",
            )  # fmt: skip
            self.transfer(OWN, JOINT, day, Decimal(1650), "Aportacion a la cuenta comun")
        if day == on_day(year, month, 15) and month % 2:
            self.add(
                DOLLARS, "contribution", day, Decimal(rng.randrange(70_000, 160_000)).scaleb(-2),
                description="Factura inventada", counterparty="Client Imaginary Inc",
                category="income.self_employment",
            )  # fmt: skip
        for payee, concept, category, cents, months, due, account in BILLS:
            if month in months and day == on_day(year, month, due):
                wobble = rng.randrange(-900, 901) if concept.startswith("Recibo") else 0
                amount = Decimal(cents * (100 + 2 * raises) // 100 + wobble).scaleb(-2)
                self.add(
                    account, "withdrawal", day, -amount, description=concept,
                    counterparty=payee, category=category,
                )  # fmt: skip
                if account in (CARD, CARD_B):
                    self.card_due[account] += amount
        if day == on_day(year, month, 5):
            self.add(
                JOINT, "withdrawal", day, -installment(), description="Cuota hipoteca inventada",
                counterparty="Banco Imaginario", category="expense.housing.rent_mortgage",
            )  # fmt: skip
            for card, payer in ((CARD, JOINT), (CARD_B, OWN)):
                due_now, self.card_due[card] = self.card_due[card], ZERO
                if due_now > 0:
                    self.transfer(payer, card, day, due_now, "Liquidacion tarjeta inventada")
        if day == on_day(year, month, 29):
            self.transfer(OWN, SAVINGS, day, Decimal(450), "Ahorro del mes")
            self.transfer(JOINT, SAVINGS_B, day, Decimal(150), "Ahorro del mes B")
        if day == on_day(year, month, 30) or (month == 2 and day == on_day(year, 2, 29)):
            self.interest(day)
        self.deposit(day)

    def interest(self, day: date) -> None:
        gross = money(max(self.cash[SAVINGS], ZERO) * Decimal("0.001"))
        if gross > 0:
            self.add(
                SAVINGS, "interest", day, gross, description="Intereses inventados",
                category="income.interest",
            )  # fmt: skip
            self.add(
                SAVINGS, "tax", day, -money(gross * Decimal("0.19")),
                description="Retencion intereses inventados", category="expense.taxes",
            )  # fmt: skip
        net = money(max(self.cash[SAVINGS_B], ZERO) * Decimal("0.0021"))
        if day.month % 3 == 0 and net > 0:  # this entity never lists what it withholds
            self.add(
                SAVINGS_B, "interest", day, net, description="Intereses netos",
                category="income.interest",
            )  # fmt: skip

    def deposit(self, day: date) -> None:
        """One term deposit a year for 12 months, renewed by another one the week after."""
        for item in self.deposits:
            if item["matures_on"] == day:
                gross = Decimal(item["principal"]) * Decimal(item["rate_pct"]) / 100
                net = money(money(gross) * Decimal("0.81"))
                item["close"] = self.add(
                    SAVINGS, "contribution", day, Decimal(item["principal"]) + net,
                    description="Vencimiento deposito inventado",
                )  # fmt: skip
        if (day.month, day.day) != (3, 12):
            return
        principal = Decimal(6000 + 500 * (day.year - self.first.year))
        rate = Decimal(self.rng.randrange(50, 330)).scaleb(-2)
        opened = self.add(
            SAVINGS, "withdrawal", day, -principal, description="Apertura deposito inventado"
        )
        self.deposits.append(
            {
                "account_id": SAVINGS, "open": opened, "close": None,
                "principal": fixed(principal), "opened_on": day,
                "matures_on": day.replace(year=day.year + 1) - timedelta(days=7),
                "rate_pct": fixed(rate), "gross_interest": fixed(money(principal * rate / 100)),
                "withholding_pct": "19.0000",
            }
        )  # fmt: skip

    def invest(self, day: date) -> None:
        rng, month = self.rng, day.month
        first_weekday = day - timedelta(days=day.day - 1)
        while first_weekday.weekday() >= 5:
            first_weekday += timedelta(days=1)
        if day == self._split_day():
            self.split(day)
        if day == first_weekday:
            self.transfer(JOINT, FUNDS, day, Decimal(420), "Aportacion a fondos inventados")
            for instrument in rng.sample(list(FUND_IDS), 3):
                self.buy(FUNDS, instrument, day, Decimal(130))
            self.buy(FUNDS_NO_CASH, rng.choice(FUND_IDS), day, Decimal(150))
            if month % 3 == 1:
                self.transfer(JOINT, BROKER, day, Decimal(900), "Traspaso al corredor")
            if month % 4 == 1:
                self.transfer(DOLLARS, BROKER_USD, day, Decimal(700), "Broker funding")
            if month == 12:
                for plan in PLANS:
                    self.buy(PENSION, plan, day, Decimal(600))
        nth = day.day
        if month % 3 == 1 and nth in (12, 13, 14) and self.cash[BROKER] > 300:
            choice = SPLIT_ID if day.year == self.first.year else rng.choice(EUR_LISTED)
            self.buy(BROKER, choice, day, Decimal(290), Decimal("2.50"))
        if month % 4 == 1 and nth in (20, 21) and self.cash[BROKER_USD] > 400:
            self.buy(BROKER_USD, rng.choice(USD_LISTED), day, Decimal(330), Decimal("1.00"))
        if month % 3 == 0 and nth == 19:
            self.dividends(day)
        if month == 11 and nth == 10:
            self.sell(BROKER, rng.choice(EUR_LISTED), day, 40, Decimal("2.50"))
            self.sell(BROKER_USD, rng.choice(USD_LISTED), day, 30, Decimal("1.00"))
            self.sell(FUNDS, rng.choice(FUND_IDS), day, 25, ZERO)
        if month in (4, 8) and nth == 16:
            self.switch(day)
        if month in (2, 7, 10) and nth == 9:
            self.open_group(day)
        if month == 6 and nth == 24:
            self.add(
                BROKER, "fee", day, Decimal("-12.10"), description="Custodia inventada",
                category="expense.bank_fees",
            )  # fmt: skip

    def split(self, day: date) -> None:
        held = self.units[(BROKER, SPLIT_ID)]
        if held > 0:
            self.add(
                BROKER, "split", day, ZERO, instrument_id=SPLIT_ID, split_from=1,
                split_to=SPLIT_RATIO, description="Desdoblamiento inventado",
            )  # fmt: skip
            self.units[(BROKER, SPLIT_ID)] = held * SPLIT_RATIO

    def dividends(self, day: date) -> None:
        for account, listed in ((BROKER, EUR_LISTED), (BROKER_USD, USD_LISTED)):
            for instrument in listed:
                held = self.units[(account, instrument)]
                gross = money(held * self.price(instrument, day) * Decimal("0.006"))
                if gross > Decimal("0.10"):
                    tax = money(gross * Decimal("0.19"))
                    self.add(
                        account, "dividend", day, gross - tax, instrument_id=instrument,
                        tax=tax, description="Dividendo inventado",
                    )  # fmt: skip

    def held_funds(self) -> list[int]:
        return [i for i in FUND_IDS if self.units[(FUNDS, i)] > 1]

    def leg(self, day: date, instrument: int, units: Decimal) -> dict[str, Any]:
        return self.add(
            FUNDS, "transfer_in" if units > 0 else "transfer_out", day, ZERO,
            instrument_id=instrument, units=units, price=self.price(instrument, day),
            description="Traspaso de fondos inventado",
        )  # fmt: skip

    def switch(self, day: date) -> None:
        """A one-to-one fund switch that arrives the same day."""
        source = self.rng.choice(self.held_funds())
        target = self.rng.choice([i for i in FUND_IDS if i != source])
        units = (self.units[(FUNDS, source)] / 5).quantize(Decimal("0.0001"))
        value = money(units * self.price(source, day))
        got = (value / self.price(target, day)).quantize(Decimal("0.0001"))
        out, inn = self.leg(day, source, -units), self.leg(day, target, got)
        out["peer"], inn["peer"] = inn, out

    def open_group(self, day: date) -> None:
        """A fund leaves today; two to four funds receive it five days later."""
        source = self.rng.choice(self.held_funds())
        units = (self.units[(FUNDS, source)] / 3).quantize(Decimal("0.0001"))
        value = money(units * self.price(source, day))
        count = self.rng.randrange(2, 5)
        targets = self.rng.sample([i for i in FUND_IDS if i != source], count)
        share = money(value / count)
        parts = [(t, share) for t in targets[1:]]
        parts.insert(0, (targets[0], value - share * (count - 1)))
        out = self.leg(day, source, -units)
        out["group_value"] = value
        self.arrivals.setdefault(day + timedelta(days=5), []).append((out, parts))

    def settle_groups(self, day: date) -> None:
        for out, parts in self.arrivals.pop(day, []):
            many: list[tuple[dict[str, Any], Decimal]] = []
            for instrument, value in parts:
                price = self.price(instrument, day)
                units = (value / price).quantize(Decimal("0.0001"))
                many.append((self.leg(day, instrument, units), money(units * price)))
            own = out.pop("group_value")
            residual = sum((w for _, w in many), ZERO) - own
            self.groups.append({"single": out, "own": own, "many": many, "residual": residual})

    # ------------------------------------------------------------------ declared positions

    def declare(self, day: date) -> None:
        if day != date(END.year, 6, 30) and day != END:
            return
        for account in (JOINT, SAVINGS, FUNDS, BROKER, BROKER_USD):
            wrong = account == BROKER and day == END
            lines = [
                {
                    "instrument_id": i,
                    "units": fixed(units + (1 if wrong else 0), 8),
                    "price": fixed(self.price(i, day), 8),
                    "value": fixed(money(units * self.price(i, day))),
                }
                for (a, i), units in sorted(self.units.items())
                if a == account and units != 0
            ]
            self.snapshots.append(
                {
                    "account_id": account, "as_of": day.isoformat(), "positions": lines,
                    "cash": fixed(self.cash[account] - (Decimal("3.17") if wrong else ZERO)),
                }
            )  # fmt: skip


def installment() -> Decimal:
    """The French installment of `LOAN`, rounded to the cent."""
    rate = Decimal(LOAN["initial_rate_pct"]) / 1200
    growth = (1 + rate) ** LOAN["n_payments"]
    return money(Decimal(LOAN["principal"]) * rate * growth / (growth - 1))


def _planned() -> list[dict[str, Any]]:
    def item(direction: str, name: str, amount: str, first: date, every: str, **extra: Any) -> dict:
        return {
            "direction": direction, "name": name, "amount": amount, "currency": "EUR",
            "first_due": first.isoformat(), "recurrence": every, "months": None,
            "account_id": JOINT, "category": None, **extra,
        }  # fmt: skip

    ahead = END.year + 1
    return [
        item("expense", "Cuota fibra prevista", "47.0800", date(END.year, 1, 3), "monthly",
             category="expense.housing.utilities"),
        item("expense", "Seguro hogar previsto", "253.1100", date(ahead, 4, 11), "yearly",
             category="expense.insurance"),
        item("expense", "Viaje inventado", "2400.0000", date(ahead, 8, 1), "none",
             category="expense.leisure.travel"),
        item("expense", "Mantenimiento previsto", "180.0000", date(END.year, 5, 20), "months",
             months="5,11", category="expense.housing.maintenance"),
        item("income", "Nomina prevista", "3440.0000", date(END.year, 1, 28), "monthly",
             account_id=OWN, category="income.salary"),
        item("income", "Paga extra prevista", "3440.0000", date(END.year, 6, 28), "semiannual",
             account_id=OWN, category="income.salary"),
    ]  # fmt: skip


def build(seed: int = SEED, *, years: int = YEARS, movements: int = MOVEMENTS) -> dict[str, Any]:
    """The whole household. The same arguments always give the same document."""
    scheduled = _Household(seed, years, 0)
    scheduled.run()
    # the everyday purchases fill what the scheduled movements leave free
    home = _Household(seed, years, max(movements - len(scheduled.rows), 0))
    home.run()
    order = sorted(range(len(home.rows)), key=lambda n: (home.rows[n]["trade_date"], n))
    rows = [home.rows[n] for n in order]
    in_day: dict[tuple[int, date], int] = defaultdict(int)
    for ident, row in enumerate(rows, start=1):
        row["id"] = ident
        key = (row["account_id"], row["trade_date"])
        row["seq"] = in_day[key]
        in_day[key] += 1
    index_first = date(2015, 1, 1)
    return {
        "schema": 1,
        "description": "Invented household with a long history (not real data)",
        "seed": seed,
        "base_currency": "EUR",
        "period": {"start": home.first.isoformat(), "end": END.isoformat()},
        "institutions": [
            {"id": n, "name": name, "country": "ES"} for n, name in enumerate(ENTITIES, start=1)
        ],
        "holders": [
            {"id": 1, "display_name": "Berta Inventada", "sensor_slug": "berta_inventada"},
            {"id": 2, "display_name": "Tomas Supuesto", "sensor_slug": "tomas_supuesto"},
        ],
        "accounts": [
            {
                "id": ident, "institution_id": entity, "name": name, "type": kind,
                "currency": currency, "cash_tracking": own_cash,
                "settlement_account_id": settles, "maturity_on": None,
                "track_cashflow": kind in ("current", "savings", "credit_card"),
                "counts_as_liquidity": kind in ("current", "savings", "credit_card"),
                "holders": [
                    {"holder_id": h, "share_pct": fixed(Decimal(pct))}
                    for h, pct in enumerate(shares, start=1)
                    if pct
                ],
            }
            for ident, entity, name, kind, currency, own_cash, settles, shares in ACCOUNTS
        ],
        "instruments": home.instruments,
        "movements": [_movement(row) for row in rows],
        "prices": {
            str(i): [[d.isoformat(), fixed(p, 8)] for d, p in series.items()]
            for i, series in home.prices.items()
        },
        "fx_rates": {
            "USD": [[d.isoformat(), format(r.quantize(FX_SCALE), "f")] for d, r in home.fx.items()]
        },
        "groups": [
            {
                "single": g["single"]["id"], "own": fixed(g["own"]),
                "many": [[leg["id"], fixed(weight)] for leg, weight in g["many"]],
                "residual": fixed(g["residual"]),
            }
            for g in home.groups
        ],
        "deposits": [
            {
                **d, "open": d["open"]["id"],
                "close": None if d["close"] is None else d["close"]["id"],
                "opened_on": d["opened_on"].isoformat(),
                "matures_on": d["matures_on"].isoformat(),
            }
            for d in home.deposits
        ],
        "loans": [
            {
                **LOAN, "signed_on": on_day(home.first.year - 1, 12, 5).isoformat(),
                "first_payment_on": on_day(home.first.year, 1, 5).isoformat(),
                "charge_account_id": JOINT, "asset": 0,
            }
        ],
        "assets": [
            {
                "name": "Piso inventado", "asset_class": "real_estate", "subtype": "home",
                "acquired_on": on_day(home.first.year - 1, 12, 5).isoformat(),
                "acquisition_price": "165000.0000", "model": "index",
                "valuations": [[date(END.year - 2, 5, 10).isoformat(), "188000.0000"]],
            },
            {
                "name": "Coche inventado", "asset_class": "vehicle", "subtype": "car",
                "acquired_on": date(home.first.year + 1, 9, 18).isoformat(),
                "acquisition_price": "19400.0000", "model": "fixed_rate",
                "annual_rate_pct": "-12.0000", "valuations": [],
            },
        ],
        "index": [
            [
                date(index_first.year + k // 12, k % 12 + 1, 1).isoformat(),
                fixed(Decimal(10_000 + 31 * k + (k * k) % 47).scaleb(-2), 6),
            ]
            for k in range((END.year - index_first.year) * 12 + END.month)
        ],
        "planned_items": _planned(),
        "snapshots": home.snapshots,
    }  # fmt: skip


def _movement(row: dict[str, Any]) -> dict[str, Any]:
    peer, value_date = row["peer"], row["value_date"]
    return {
        "id": row["id"], "account_id": row["account_id"], "instrument_id": row["instrument_id"],
        "type": row["type"], "trade_date": row["trade_date"].isoformat(),
        "value_date": None if value_date is None else value_date.isoformat(), "seq": row["seq"],
        "units": fixed(row["units"], 8), "price": fixed(row["price"], 8),
        "amount": fixed(row["amount"]), "currency": row["currency"], "amount_base": None,
        "fee": fixed(row["fee"]), "tax": fixed(row["tax"]), "cost_override": None,
        "cash_account_id": None, "transfer_peer_id": None if peer is None else peer["id"],
        "split_from": row["split_from"], "split_to": row["split_to"],
        "description": row["description"], "counterparty": row["counterparty"],
        "category": row["category"],
    }  # fmt: skip
