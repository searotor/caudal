"""Phase 3, criterion 16: the PP file of the demo gives the figures of the independent oracle.

The generator writes ``pp/demo-portfolio.xml`` from the demo book (``demo/ppxml.py``): the part of
the book that Portfolio Performance can express, plus one portfolio transfer, with the splits
applied to earlier units and quotes. ``expected/pp_oracle.json`` is the result of
``demo/reference.py`` (independent of ``app/``) on that same book. Importing the file must give
the same movements, units, FIFO cost, balances and returns (units exact, money +-0.01, TWR and
XIRR +-0.0001), and the cash balances and untouched positions of the full ``oracle.json``.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from app.core.calc import Calculator
from app.core.types import Scope, ScopeKind
from app.db import models as m
from app.db.repository import SqlLedgerRepository
from tests.imports.pp_support import ADMIN, PpEnv, default_mapping, make_pp_env
from tests.integration.demo_ledger import generate

MONEY_TOL = Decimal("0.01")
RATE_TOL = Decimal("0.0001")
MONEY_FIELDS = (
    "value_start",
    "value_end",
    "net_flows",
    "gain",
    "income_gross",
    "taxes",
    "fees",
    "income_net",
    "trading_costs",
    "realized",
)
RATE_FIELDS = ("twr", "twr_annualized", "xirr")


class Imported:
    def __init__(self, env: PpEnv, out: Path, seed: int) -> None:
        self.env = env
        self.out = out
        self.xml = (out / "pp" / "demo-portfolio.xml").read_bytes()
        self.book = json.loads((out / "pp" / "demo-ledger-pp.json").read_text("utf-8"))
        self.oracle = json.loads((out / "expected" / "pp_oracle.json").read_text("utf-8"))
        self.full_oracle = json.loads((out / "expected" / "oracle.json").read_text("utf-8"))
        self.preview = env.preview(self.xml)
        assert self.preview.can_commit, self.preview.issues
        self.result = env.importer.commit(
            self.preview.batch_id, default_mapping(self.preview), ADMIN
        )
        for currency, rows in self.book["fx_rates"].items():
            with env.factory.begin() as s:
                s.add_all(
                    m.FxRate(
                        currency=currency,
                        on_date=date.fromisoformat(d),
                        per_eur=Decimal(r),
                        source=m.FxSource.ECB,
                    )
                    for d, r in rows
                )
        self.until = date.fromisoformat(self.oracle["as_of"])
        self.calc = Calculator(SqlLedgerRepository(env.factory).load(self.until))
        assert self.calc.errors == []
        with env.factory() as s:
            self.accounts = {a.name: a.id for a in s.scalars(select(m.Account))}
            self.instruments = {i.isin: i.id for i in s.scalars(select(m.Instrument))}
            self.account_of: dict[int, int] = {}  # Caudal account -> ledger account
        self.parts = self._parts()

    def _parts(self) -> dict[int, dict[str, int]]:
        ledger_accounts = {a["id"]: a for a in self.book["accounts"]}
        parts: dict[int, dict[str, int]] = {}
        for ledger_id, account in ledger_accounts.items():
            name = account["name"]
            entry: dict[str, int] = {}
            if account["cash_tracking"]:
                entry["cash"] = self.accounts[name]
                port = self.accounts.get(f"{name} (cartera)")
                if port is not None:
                    entry["port"] = port
            else:
                entry["port"] = self.accounts[name]
            parts[ledger_id] = entry
            for caudal_id in entry.values():
                self.account_of[caudal_id] = ledger_id
        return parts


@pytest.fixture(
    scope="module",
    params=[42, pytest.param(1, marks=pytest.mark.slow), pytest.param(2, marks=pytest.mark.slow)],
    ids=lambda seed: f"seed{seed}",
)
def imported(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[Imported]:
    seed: int = request.param
    base = tmp_path_factory.mktemp(f"pp_oracle_{seed}")
    out = base / "demo"
    generate(out, seed)
    gen = make_pp_env(base / "db")
    env = next(gen)
    try:
        yield Imported(env, out, seed)
    finally:
        gen.close()


def _norm(value: str | Decimal | None) -> str | None:
    return None if value is None else format(Decimal(value).normalize(), "f")


def test_import_result_counts(imported: Imported) -> None:
    book = imported.book
    assert imported.result.movements == len(book["movements"])
    pairs = sum(1 for mv in book["movements"] if mv["transfer_peer_id"] is not None) // 2
    assert imported.result.paired_transfers == pairs
    assert imported.result.created_instruments == len(book["instruments"])
    assert imported.result.prices == sum(len(v) for v in book["prices"].values())


def test_same_movements_as_the_book(imported: Imported) -> None:
    isin = {i["id"]: i["isin"] for i in imported.book["instruments"]}
    expected: Counter[tuple[Any, ...]] = Counter()
    for mv in imported.book["movements"]:
        expected[
            (
                mv["account_id"],
                mv["trade_date"],
                mv["type"],
                _norm(mv["units"]),
                _norm(mv["amount"]),
                isin.get(mv["instrument_id"]),
                _norm(mv["fee"]),
                _norm(mv["tax"]),
            )
        ] += 1
    actual: Counter[tuple[Any, ...]] = Counter()
    iid = {v: k for k, v in imported.instruments.items()}
    with imported.env.factory() as s:
        for mv in s.scalars(select(m.Movement)):
            actual[
                (
                    imported.account_of[mv.account_id],
                    mv.trade_date.isoformat(),
                    mv.type.value,
                    _norm(mv.units),
                    _norm(mv.amount),
                    iid.get(mv.instrument_id),
                    _norm(mv.fee),
                    _norm(mv.tax),
                )
            ] += 1
    assert actual == expected


def test_pairs_and_cash_boxes(imported: Imported) -> None:
    with imported.env.factory() as s:
        moves = {mv.id: mv for mv in s.scalars(select(m.Movement))}
        for mv in moves.values():
            assert (mv.type.value in ("transfer_in", "transfer_out")) == (
                mv.transfer_peer_id is not None
            )
            if mv.transfer_peer_id is not None:
                peer = moves[mv.transfer_peer_id]
                assert peer.transfer_peer_id == mv.id
                assert {peer.type.value, mv.type.value} == {"transfer_in", "transfer_out"}
            assert mv.cash_account_id is None  # every cash box is the reference account
            assert mv.origin is m.MovementOrigin.PORTFOLIO_PERFORMANCE
        portfolios = list(s.scalars(select(m.Account).where(m.Account.cash_tracking.is_(False))))
        assert portfolios
        assert all(p.settlement_account_id is not None for p in portfolios)


def test_positions_cost_and_balances(imported: Imported) -> None:
    calc, as_of, parts = imported.calc, imported.until, imported.parts
    bad: list[str] = []
    for h in imported.oracle["holdings"]:
        port = parts[h["account_id"]]["port"]
        ins = imported.instruments[
            next(i["isin"] for i in imported.book["instruments"] if i["id"] == h["instrument_id"])
        ]
        if calc.units(port, ins, as_of) != Decimal(h["units"]):
            bad.append(f"units {h['account_id']}/{h['instrument_id']}")
        cost = sum((lot.cost_base for lot in calc.lots(port, ins, as_of)), Decimal(0))
        if abs(cost - Decimal(h["cost"])) > MONEY_TOL:
            bad.append(f"cost {h['account_id']}/{h['instrument_id']}")
        held = next(
            x
            for x in calc.holdings(Scope(ScopeKind.ACCOUNT, port), as_of)
            if x.instrument_id == ins
        )
        if abs(held.value_base - Decimal(h["value"])) > MONEY_TOL:
            bad.append(f"value {h['account_id']}/{h['instrument_id']}")
    for c in imported.oracle["cash"]:
        balance = calc.cash_balance(parts[c["account_id"]]["cash"], c["currency"], as_of)
        if abs(balance - Decimal(c["balance"])) > MONEY_TOL:
            bad.append(f"cash {c['account_id']}")
    for a in imported.oracle["account_values"]:
        value = sum(
            (
                calc.value(Scope(ScopeKind.ACCOUNT, part), as_of)
                for part in parts[a["account_id"]].values()
            ),
            Decimal(0),
        )
        if abs(value - Decimal(a["value"])) > MONEY_TOL:
            bad.append(f"account value {a['account_id']}")
    assert bad == []


def test_returns_match_the_oracle(imported: Imported) -> None:
    calc, parts = imported.calc, imported.parts
    isin_of = {i["id"]: i["isin"] for i in imported.book["instruments"]}
    bad: list[str] = []
    checked = Counter[str]()
    for p in imported.oracle["performance"]:
        kind, ref = p["scope"]["kind"], p["scope"]["ref"]
        if kind == "household":
            scope = Scope(ScopeKind.HOUSEHOLD, None)
        elif kind == "instrument":
            scope = Scope(ScopeKind.INSTRUMENT, imported.instruments[isin_of[ref]])
        else:
            if len(parts[ref]) != 1:
                continue  # an account with cash and securities is two accounts in PP
            scope = Scope(ScopeKind.ACCOUNT, next(iter(parts[ref].values())))
        checked[kind] += 1
        s = calc.summary(scope, date.fromisoformat(p["start"]), date.fromisoformat(p["end"]))
        tag = f"{kind}:{ref}:{p['period']}"
        for name in MONEY_FIELDS:
            if abs(getattr(s, name) - Decimal(p[name])) > MONEY_TOL:
                bad.append(f"{tag} {name}")
        for name in RATE_FIELDS:
            mine, ref_value = getattr(s, name), p[name]
            if (mine is None) != (ref_value is None):
                bad.append(f"{tag} {name} computability")
            elif mine is not None and abs(mine - Decimal(ref_value)) > RATE_TOL:
                bad.append(f"{tag} {name}")
    assert bad == []
    assert set(checked) == {"household", "instrument", "account"}


def test_untouched_cash_matches_the_full_oracle(imported: Imported) -> None:
    """Cash balances do not depend on what the PP file leaves out: they equal oracle.json."""
    full = {c["account_id"]: c for c in imported.full_oracle["cash"]}
    for c in imported.oracle["cash"]:
        assert Decimal(c["balance"]) == Decimal(full[c["account_id"]]["balance"]), c["account_id"]
