#!/usr/bin/env python3
"""Portfolio Performance XML of the invented demo book (SPEC 6.1; standard library only).

Two steps, both deterministic and driven by the canonical ledger of the generator:

1. ``project_ledger``: the part of the book that Portfolio Performance (PP) can express. PP has
   no pocket without cash (every portfolio has a reference account), no fee paid in units, no
   fund switch between two different funds that keeps cost and acquisition date, no unpaired
   inbound transfer with its own cost, no unit adjustment and no splits (it rewrites history).
   Those movements, and the accounts and instruments that only exist because of them, are left
   out; every split is applied to the earlier units and quotes (PP's own treatment), so the
   position, cost and value on every day stay the ones of the oracle. A portfolio transfer between
   two portfolios (the case PP does express) is added on top, and opening balances become
   deposits. The result is again a canonical ledger: the independent oracle (``reference.py``)
   computes its expected results (``expected/pp_oracle.json``).
2. ``render_xml``: that ledger written as PP 0.91.0 writes it (format version 70): the object
   graph in XStream's order, the first visit of each object inline and later ones as relative
   references (``reference="../../.."``), or with ``id`` attributes (``mode="id"``).

Everything here is invented. No file of Portfolio Performance or of any user was used.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any
from xml.sax.saxutils import escape, quoteattr

PP_FORMAT_VERSION = 70
PP_RELEASE = "0.91.0"
CENT = Decimal("0.01")
UNIT_STEP = Decimal("0.00000001")
UPDATED_AT = "2025-12-31T00:00:00Z"


# --------------------------------------------------------------------------- projection


def _dec(text: str | None) -> Decimal | None:
    return None if text is None else Decimal(text)


def _money(value: Decimal) -> str:
    return format(value.quantize(Decimal("0.0001"), rounding=ROUND_HALF_EVEN), "f")


def _units(value: Decimal) -> str:
    return format(value.quantize(UNIT_STEP, rounding=ROUND_HALF_EVEN), "f")


def _price_text(value: Decimal) -> str:
    return format(value.quantize(UNIT_STEP, rounding=ROUND_HALF_EVEN), "f")


def derived_price(gross: Decimal, units: Decimal) -> Decimal | None:
    """Price per unit as the importer derives it from a PP transaction: gross / units, 8 dp."""
    if units <= 0 or gross <= 0:
        return None
    return (gross / units).quantize(UNIT_STEP, rounding=ROUND_HALF_EVEN)


def _weekday_on_or_after(day: date) -> date:
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day


def _price_on(series: list[list[str]], day: date) -> Decimal:
    found: Decimal | None = None
    for text, price in series:
        if date.fromisoformat(text) <= day:
            found = Decimal(price)
        else:
            break
    if found is None:
        raise ValueError("no price on or before the day")
    return found


def project_ledger(ledger: dict[str, Any]) -> dict[str, Any]:
    """The canonical ledger of what the PP file contains (see the module docstring)."""
    accounts = {a["id"]: a for a in ledger["accounts"]}
    exterior = {
        a_id
        for a_id, a in accounts.items()
        if not a["cash_tracking"] and a["settlement_account_id"] is None
    }
    by_id = {m["id"]: m for m in ledger["movements"]}

    def expressible(m: dict[str, Any]) -> bool:
        if m["account_id"] in exterior:
            return False
        kind = m["type"]
        if kind in ("fee", "tax") and m["units"] is not None:
            return False
        if kind == "adjustment" and m["instrument_id"] is not None:
            return False
        if kind in ("transfer_in", "transfer_out"):
            peer = by_id.get(m["transfer_peer_id"]) if m["transfer_peer_id"] else None
            if peer is None or peer["account_id"] in exterior:
                return False
            if peer["instrument_id"] != m["instrument_id"]:
                return False  # a fund switch: PP has no cost-preserving switch between funds
        return True

    kept = [dict(m) for m in ledger["movements"] if expressible(m)]
    prices = {k: [list(p) for p in v] for k, v in ledger["prices"].items()}

    # Splits: PP rewrites history. Earlier units go by to/from, earlier quotes by from/to.
    for split in sorted((m for m in kept if m["type"] == "split"), key=lambda m: m["trade_date"]):
        day = split["trade_date"]
        ratio_to, ratio_from = Decimal(split["split_to"]), Decimal(split["split_from"])
        ins = split["instrument_id"]
        for m in kept:
            if (
                m["instrument_id"] == ins
                and m["type"] != "split"
                and m["trade_date"] < day
                and m["units"] is not None
            ):
                m["units"] = _units(Decimal(m["units"]) * ratio_to / ratio_from)
        prices[str(ins)] = [
            [d, _price_text(Decimal(p) * ratio_from / ratio_to) if d < day else p]
            for d, p in prices[str(ins)]
        ]
    kept = [m for m in kept if m["type"] != "split"]

    for m in kept:
        for key in ("amount", "fee", "tax"):
            value = _dec(m[key])
            if value is not None and value != value.quantize(CENT):
                raise ValueError("amount that is not a whole number of cents")
        if m["type"] == "adjustment":  # opening balances: an external inflow, as a deposit
            m["type"] = "contribution" if Decimal(m["amount"]) > 0 else "withdrawal"
            m["description"] = "Saldo inicial"
        if m["type"] in ("buy", "sell"):
            amount, units = abs(Decimal(m["amount"])), abs(Decimal(m["units"]))
            fee, tax = _dec(m["fee"]) or Decimal(0), _dec(m["tax"]) or Decimal(0)
            gross = amount - fee - tax if m["type"] == "buy" else amount + fee + tax
            price = derived_price(gross, units)
            m["price"] = None if price is None else _price_text(price)

    used_accounts = {m["account_id"] for m in kept}
    accounts_out = [
        dict(a)
        for a in ledger["accounts"]
        if a["id"] in used_accounts or (a["id"] not in exterior and a["cash_tracking"])
    ]
    used_instruments = {m["instrument_id"] for m in kept if m["instrument_id"] is not None}
    instruments_out = [dict(i) for i in ledger["instruments"] if i["id"] in used_instruments]
    out: dict[str, Any] = {
        **{
            k: ledger[k]
            for k in (
                "schema",
                "seed",
                "base_currency",
                "period",
                "institutions",
                "holders",
                "fx_rates",
            )
        },
        "description": "Invented demo ledger as expressed in Portfolio Performance (not real data)",
        "accounts": accounts_out,
        "instruments": instruments_out,
        "movements": kept,
        "prices": {k: v for k, v in prices.items() if int(k) in used_instruments},
    }
    out["institutions"] = [
        i for i in ledger["institutions"] if i["id"] in {a["institution_id"] for a in accounts_out}
    ]
    _add_portfolio_transfer(out)
    return out


def _add_portfolio_transfer(book: dict[str, Any]) -> None:
    """Move the whole holding of the last bought instrument of a portfolio to a second
    portfolio (two calendar days in transit): the portfolio transfer PP does express."""
    portfolio = next(
        (
            a
            for a in book["accounts"]
            if not a["cash_tracking"] and a["settlement_account_id"] is not None
        ),
        None,
    )
    if portfolio is None:
        return
    trades = [
        m
        for m in book["movements"]
        if m["account_id"] == portfolio["id"] and m["type"] in ("buy", "sell")
    ]
    buys = [m for m in trades if m["type"] == "buy"]
    if not buys:
        return
    last = max(buys, key=lambda m: (m["trade_date"], m["id"]))
    instrument = last["instrument_id"]
    units = sum(
        (Decimal(m["units"]) for m in trades if m["instrument_id"] == instrument), Decimal(0)
    )
    end = date.fromisoformat(book["period"]["end"])
    last_day = max(
        date.fromisoformat(m["trade_date"])
        for m in book["movements"]
        if m["account_id"] == portfolio["id"]
    )
    out_day = _weekday_on_or_after(min(last_day + timedelta(days=30), end - timedelta(days=21)))
    in_day = out_day + timedelta(days=2)
    if units <= 0 or out_day <= last_day or in_day > end:
        return
    series = book["prices"][str(instrument)]
    legs = []
    for day in (out_day, in_day):
        amount = (units * _price_on(series, day)).quantize(CENT, rounding=ROUND_HALF_EVEN)
        legs.append((day, amount, derived_price(amount, units)))
    new_account = {
        **portfolio,
        "id": max(a["id"] for a in book["accounts"]) + 1,
        "name": "Cartera secundaria demo",
    }
    book["accounts"].append(new_account)
    first_id = max(m["id"] for m in book["movements"]) + 1
    base = {
        "instrument_id": instrument,
        "seq": 0,
        "amount": "0.0000",
        "currency": portfolio["currency"],
        "amount_base": None,
        "fee": None,
        "tax": None,
        "cost_override": None,
        "cash_account_id": None,
        "split_from": None,
        "split_to": None,
    }
    for index, (kind, account_id, sign) in enumerate(
        (("transfer_out", portfolio["id"], -1), ("transfer_in", new_account["id"], 1))
    ):
        day, _amount, price = legs[index]
        book["movements"].append(
            {
                **base,
                "id": first_id + index,
                "account_id": account_id,
                "type": kind,
                "trade_date": day.isoformat(),
                "units": _units(sign * units),
                "price": _price_text(price) if price is not None else None,
                "transfer_peer_id": first_id + 1 - index,
                "description": "Traspaso entre carteras",
            }
        )


# --------------------------------------------------------------------------- XML tree


@dataclass(eq=False)
class Node:
    tag: str
    attrs: list[tuple[str, str]] = field(default_factory=list)
    text: str | None = None
    parent: Node | None = None
    children: list[Node] = field(default_factory=list)
    target: Node | None = None  # set on reference nodes
    is_object: bool = False  # gets an ``id`` in id mode

    def add(
        self, tag: str, text: str | None = None, attrs: list[tuple[str, str]] | None = None
    ) -> Node:
        node = Node(tag, list(attrs or []), text, self)
        self.children.append(node)
        return node

    def leaf(self, tag: str, text: str) -> None:
        self.add(tag, text)


def _chain(node: Node) -> list[Node]:
    out = [node]
    while out[-1].parent is not None:
        parent = out[-1].parent
        assert parent is not None
        out.append(parent)
    return out


def _segment(node: Node) -> str:
    parent = node.parent
    assert parent is not None
    same = [c for c in parent.children if c.tag == node.tag]
    index = same.index(node) + 1
    return node.tag if index == 1 else f"{node.tag}[{index}]"


def relative_path(source: Node, target: Node) -> str:
    """XStream's relative path from the element that carries the reference to its target."""
    up = _chain(source)
    down = _chain(target)
    position = {id(n): i for i, n in enumerate(down)}
    for steps, node in enumerate(up):
        if id(node) in position:
            names = [_segment(n) for n in reversed(down[: position[id(node)]])]
            return "/".join([".."] * steps + names) or "."
    raise ValueError("nodes of different trees")


def render(root: Node, mode: str = "relative") -> str:
    """The XML text. ``mode`` is ``"relative"`` (XStream relative paths) or ``"id"``."""
    ids: dict[int, int] = {}
    if mode == "id":
        counter = 0
        stack = [root]
        while stack:
            node = stack.pop()
            if node.is_object:
                counter += 1
                ids[id(node)] = counter
            stack.extend(reversed(node.children))
    lines: list[str] = []

    def write(node: Node, depth: int) -> None:
        attrs = list(node.attrs)
        if id(node) in ids:
            attrs.insert(0, ("id", str(ids[id(node)])))
        if node.target is not None:
            reference = (
                str(ids[id(node.target)]) if mode == "id" else relative_path(node, node.target)
            )
            attrs.append(("reference", reference))
        head = node.tag + "".join(f" {k}={quoteattr(v)}" for k, v in attrs)
        pad = "  " * depth
        if node.text is not None:
            lines.append(f"{pad}<{head}>{escape(node.text)}</{node.tag}>")
        elif not node.children:
            lines.append(f"{pad}<{head}/>")
        else:
            lines.append(f"{pad}<{head}>")
            for child in node.children:
                write(child, depth + 1)
            lines.append(f"{pad}</{node.tag}>")

    write(root, 0)
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- PP object graph


def _uuid(kind: str, key: str) -> str:
    digest = hashlib.sha256(f"caudal-demo:{kind}:{key}".encode()).digest()
    return str(uuid.UUID(bytes=digest[:16], version=5))


@dataclass(eq=False)
class Sec:
    key: int
    name: str
    currency: str
    isin: str | None
    ticker: str | None
    prices: list[list[str]]


@dataclass(eq=False)
class Owner:  # a PP cash account or portfolio
    key: str
    kind: str  # "account" or "portfolio"
    name: str
    currency: str | None
    reference: Owner | None = None
    txs: list[Tx] = field(default_factory=list)


@dataclass(eq=False)
class Entry:
    kind: str  # buysell, account-transfer, portfolio-transfer
    fields: list[tuple[str, Any]] = field(default_factory=list)


@dataclass(eq=False)
class Tx:
    key: str
    type: str
    when: datetime
    currency: str
    cents: int
    security: Sec | None = None
    shares: int = 0
    units: list[tuple[str, int]] = field(default_factory=list)  # (FEE|TAX, cents)
    entry: Entry | None = None
    order: tuple[str, int, int] = ("", 0, 0)


def _cents(value: Decimal) -> int:
    scaled = value.quantize(CENT)
    return int(scaled * 100)


def _shares(value: Decimal) -> int:
    return int(value.quantize(UNIT_STEP) * 10**8)


_CASH_TYPES = {
    "contribution": "DEPOSIT",
    "withdrawal": "REMOVAL",
    "interest": "INTEREST",
    "dividend": "DIVIDENDS",
}


class _Graph:
    def __init__(self, book: dict[str, Any]) -> None:
        self.book = book
        self.secs = {
            i["id"]: Sec(
                i["id"],
                i["name"],
                i["currency"],
                i["isin"],
                i["ticker"],
                book["prices"][str(i["id"])],
            )
            for i in book["instruments"]
        }
        movements = book["movements"]
        has_securities = {
            m["account_id"]
            for m in movements
            if m["instrument_id"] is not None
            and m["type"] in ("buy", "sell", "transfer_in", "transfer_out")
        }
        self.cash: dict[int, Owner] = {}
        self.port: dict[int, Owner] = {}
        for a in book["accounts"]:
            if a["cash_tracking"]:
                self.cash[a["id"]] = Owner(f"a{a['id']}", "account", a["name"], a["currency"])
        for a in book["accounts"]:
            if a["id"] in has_securities:
                reference = self.cash[a["id"] if a["cash_tracking"] else a["settlement_account_id"]]
                name = f"{a['name']} (cartera)" if a["cash_tracking"] else a["name"]
                self.port[a["id"]] = Owner(f"p{a['id']}", "portfolio", name, None, reference)
        names = [o.name for o in (*self.cash.values(), *self.port.values())]
        if len(set(names)) != len(names):
            raise ValueError("duplicate PP account names")
        self.by_id = {m["id"]: m for m in movements}
        ranks: dict[str, int] = {}
        self.when: dict[int, datetime] = {}
        for m in sorted(movements, key=lambda m: (m["trade_date"], m["seq"], m["id"])):
            n = ranks.get(m["trade_date"], 0)
            ranks[m["trade_date"]] = n + 1
            day = date.fromisoformat(m["trade_date"])
            self.when[m["id"]] = datetime(  # noqa: DTZ001  (wall-clock time, as PP stores it)
                day.year, day.month, day.day, 6 + n // 60, n % 60
            )
        self.build(movements)

    def cash_of(self, account_id: int) -> Owner:
        account = next(a for a in self.book["accounts"] if a["id"] == account_id)
        return self.cash[
            account_id if account["cash_tracking"] else account["settlement_account_id"]
        ]

    def make(self, m: dict[str, Any], kind: str, cents: int, role: str = "", **kw: Any) -> Tx:
        return Tx(
            key=f"m{m['id']}{role}",
            type=kind,
            when=self.when[m["id"]],
            currency=m["currency"],
            cents=cents,
            order=(m["trade_date"], m["seq"], m["id"]),
            **kw,
        )

    def build(self, movements: list[dict[str, Any]]) -> None:
        done: set[int] = set()
        for m in sorted(movements, key=lambda m: (m["trade_date"], m["seq"], m["id"])):
            if m["id"] in done:
                continue
            kind, amount = m["type"], Decimal(m["amount"])
            fee = _cents(Decimal(m["fee"])) if m["fee"] else 0
            tax = _cents(Decimal(m["tax"])) if m["tax"] else 0
            units = [(u, c) for u, c in (("FEE", fee), ("TAX", tax)) if c]
            account_id = m["account_id"]
            if kind in ("buy", "sell"):
                portfolio, cash = self.port[account_id], self.cash_of(account_id)
                security = self.secs[m["instrument_id"]]
                shares = _shares(abs(Decimal(m["units"])))
                name = kind.upper()
                p_tx = self.make(
                    m, name, _cents(abs(amount)), "p", security=security, shares=shares, units=units
                )
                a_tx = self.make(m, name, _cents(abs(amount)), "a", security=security)
                entry = Entry(
                    "buysell",
                    [
                        ("portfolio", portfolio),
                        ("portfolioTransaction", p_tx),
                        ("account", cash),
                        ("accountTransaction", a_tx),
                    ],
                )
                p_tx.entry = a_tx.entry = entry
                portfolio.txs.append(p_tx)
                cash.txs.append(a_tx)
            elif kind in ("transfer_in", "transfer_out") and m["instrument_id"] is None:
                peer = self.by_id[m["transfer_peer_id"]]
                out, inn = (m, peer) if kind == "transfer_out" else (peer, m)
                done.update((out["id"], inn["id"]))
                src, dst = self.cash_of(out["account_id"]), self.cash_of(inn["account_id"])
                t_out = self.make(out, "TRANSFER_OUT", _cents(abs(Decimal(out["amount"]))))
                t_in = self.make(inn, "TRANSFER_IN", _cents(abs(Decimal(inn["amount"]))))
                entry = Entry(
                    "account-transfer",
                    [
                        ("accountFrom", src),
                        ("transactionFrom", t_out),
                        ("accountTo", dst),
                        ("transactionTo", t_in),
                    ],
                )
                t_out.entry = t_in.entry = entry
                src.txs.append(t_out)
                dst.txs.append(t_in)
            elif kind in ("transfer_in", "transfer_out"):
                peer = self.by_id[m["transfer_peer_id"]]
                out, inn = (m, peer) if kind == "transfer_out" else (peer, m)
                done.update((out["id"], inn["id"]))
                security = self.secs[m["instrument_id"]]
                legs = []
                for leg in (out, inn):
                    units_abs = abs(Decimal(leg["units"]))
                    value = _cents((units_abs * Decimal(leg["price"])).quantize(CENT))
                    legs.append(
                        self.make(
                            leg,
                            "TRANSFER_OUT" if leg is out else "TRANSFER_IN",
                            value,
                            security=security,
                            shares=_shares(units_abs),
                        )
                    )
                src, dst = self.port[out["account_id"]], self.port[inn["account_id"]]
                entry = Entry(
                    "portfolio-transfer",
                    [
                        ("portfolioFrom", src),
                        ("transactionFrom", legs[0]),
                        ("portfolioTo", dst),
                        ("transactionTo", legs[1]),
                    ],
                )
                legs[0].entry = legs[1].entry = entry
                src.txs.append(legs[0])
                dst.txs.append(legs[1])
            else:
                owner = self.cash_of(account_id)
                security = self.secs[m["instrument_id"]] if m["instrument_id"] else None
                if kind in _CASH_TYPES:
                    name = _CASH_TYPES[kind]
                elif kind == "fee":
                    name = "FEES" if amount < 0 else "FEES_REFUND"
                elif kind == "tax":
                    name = "TAXES" if amount < 0 else "TAX_REFUND"
                else:
                    raise ValueError(f"cannot express {kind} in Portfolio Performance")
                owner.txs.append(
                    self.make(m, name, _cents(abs(amount)), security=security, units=units)
                )
        for owner in (*self.cash.values(), *self.port.values()):
            owner.txs.sort(key=lambda t: (t.order, t.key))


# --------------------------------------------------------------------------- serialisation


class _Writer:
    """Serialises the graph like XStream: first visit inline, later visits as references."""

    def __init__(self, graph: _Graph) -> None:
        self.graph = graph
        self.visited: dict[int, Node] = {}

    def emit(
        self, obj: Any, parent: Node, tag: str, attrs: list[tuple[str, str]] | None = None
    ) -> None:
        seen = self.visited.get(id(obj))
        if seen is not None:
            node = parent.add(tag, attrs=attrs)
            node.target = seen
            return
        node = parent.add(tag, attrs=attrs)
        node.is_object = True
        self.visited[id(obj)] = node
        if isinstance(obj, Sec):
            self.security(obj, node)
        elif isinstance(obj, Owner):
            self.owner(obj, node)
        elif isinstance(obj, Tx):
            self.transaction(obj, node)
        else:
            self.entry(obj, node)

    @staticmethod
    def money(parent: Node, tag: str, currency: str, cents: int) -> None:
        parent.add(tag, attrs=[("currency", currency), ("amount", str(cents))])

    def security(self, sec: Sec, node: Node) -> None:
        node.leaf("uuid", _uuid("security", str(sec.key)))
        node.leaf("name", sec.name)
        node.leaf("currencyCode", sec.currency)
        if sec.isin:
            node.leaf("isin", sec.isin)
        if sec.ticker:
            node.leaf("tickerSymbol", sec.ticker)
        node.leaf("feed", "MANUAL")
        prices = node.add("prices")
        for day, price in sec.prices:
            prices.add("price", attrs=[("t", day), ("v", str(int(Decimal(price) * 10**8)))])
        node.add("attributes").add("map")
        node.leaf("isRetired", "false")
        node.leaf("updatedAt", UPDATED_AT)

    def owner(self, owner: Owner, node: Node) -> None:
        node.leaf("uuid", _uuid(owner.kind, owner.key))
        node.leaf("name", owner.name)
        if owner.kind == "account":
            node.leaf("currencyCode", owner.currency or "EUR")
        node.leaf("isRetired", "false")
        if owner.reference is not None:
            self.emit(owner.reference, node, "referenceAccount")
        transactions = node.add("transactions")
        tag = "account-transaction" if owner.kind == "account" else "portfolio-transaction"
        for tx in owner.txs:
            self.emit(tx, transactions, tag)
        node.add("attributes").add("map")
        node.leaf("updatedAt", UPDATED_AT)

    def transaction(self, tx: Tx, node: Node) -> None:
        node.leaf("uuid", _uuid("tx", tx.key + tx.type))
        node.leaf("date", tx.when.strftime("%Y-%m-%dT%H:%M"))
        node.leaf("currencyCode", tx.currency)
        node.leaf("amount", str(tx.cents))
        if tx.security is not None:
            self.emit(tx.security, node, "security")
        if tx.entry is not None:
            self.emit(tx.entry, node, "crossEntry", [("class", tx.entry.kind)])
        node.leaf("shares", str(tx.shares))
        if tx.units:
            units = node.add("units")
            for kind, cents in tx.units:
                unit = units.add("unit", attrs=[("type", kind)])
                self.money(unit, "amount", tx.currency, cents)
        node.leaf("updatedAt", UPDATED_AT)
        node.leaf("type", tx.type)

    def entry(self, entry: Entry, node: Node) -> None:
        for name, obj in entry.fields:
            self.emit(obj, node, name)


def build_document(book: dict[str, Any]) -> Node:
    graph = _Graph(book)
    writer = _Writer(graph)
    root = Node("client", is_object=True)
    root.leaf("version", str(PP_FORMAT_VERSION))
    root.leaf("baseCurrency", book["base_currency"])
    securities = root.add("securities")
    for key in sorted(graph.secs):
        writer.emit(graph.secs[key], securities, "security")
    root.add("watchlists")
    accounts = root.add("accounts")
    for key in sorted(graph.cash):
        writer.emit(graph.cash[key], accounts, "account")
    portfolios = root.add("portfolios")
    for key in sorted(graph.port):
        writer.emit(graph.port[key], portfolios, "portfolio")
    for tag in ("plans", "taxonomies", "dashboards", "properties", "settings"):
        root.add(tag)
    return root


def render_xml(book: dict[str, Any], mode: str = "relative") -> str:
    """The PP file of a projected ledger (``mode``: ``"relative"`` references or ``"id"``)."""
    return render(build_document(book), mode)


def pp_names(book: dict[str, Any]) -> dict[str, dict[str, int]]:
    """PP account names to the ledger account that holds them (cash and portfolio parts)."""
    graph = _Graph(book)
    return {
        "cash": {o.name: int(k) for k, o in graph.cash.items()},
        "portfolio": {o.name: int(k) for k, o in graph.port.items()},
    }
