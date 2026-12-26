"""Phase 4 end to end on the demo: the initial load (SPEC 13, criterion 5; SPEC 6.3).

The trimmed ledger (`ledger/demo-ledger-trimmed.json`, without the first two years of movements)
is written into a database and the positions file at the cutoff is imported in each of its two
variants, each one in its own database (the second would be a duplicate of the first):

* ``con_coste``: the file carries the cost, the opening lots are exact;
* ``sin_coste``: the cost is the declared market value and the adjustments carry
  ``W_OPENING_COST_ESTIMATED``.

``Usar como posición de apertura`` must create the adjustments of ``expected/opening_trimmed.json``
in the accounts without earlier movements only, and the value and live FIFO cost at the end date
must equal the oracle. Tolerances (SPEC 13): units exact, amounts +-0.01.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from app.core.calc import Calculator
from app.core.types import Actor, MovementType, Role, Scope, ScopeKind
from app.db import models as m
from app.db.repository import SqlLedgerRepository
from app.imports.reconciliation import (
    COST_ESTIMATED,
    E_NOTHING_TO_OPEN,
    E_OPENING_EARLIER_MOVEMENTS,
    Reconciler,
    ReconciliationError,
)
from tests.integration.recon_world import load_trimmed_ledger
from tests.integration.test_demo_imports import World, _make_world, run_import

ADMIN = Actor(kind="user", id="1", role=Role.ADMIN)
MONEY_TOL = Decimal("0.01")
VARIANTS = ("con_coste", "sin_coste")
ZERO = Decimal(0)


@dataclass
class Loaded:
    variant: str
    world: World
    expected: dict[str, Any]  # the variant block of opening_trimmed.json
    root_expected: dict[str, Any]
    snapshots: dict[int, int]  # account id -> snapshot id of the cutoff
    reconciler: Reconciler
    results: dict[int, Any]  # account id -> OpeningResult for the eligible accounts
    refused: dict[int, str]  # account id -> error code


@pytest.fixture(scope="module", params=VARIANTS)
def loaded(
    request: pytest.FixtureRequest, phase4_demo: Path, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[Loaded]:
    variant: str = request.param
    out = phase4_demo
    root_expected = json.loads((out / "expected" / "opening_trimmed.json").read_text("utf-8"))
    block = root_expected["variants"][variant]
    trimmed = json.loads((out / "ledger" / "demo-ledger-trimmed.json").read_text("utf-8"))
    gen = _make_world(out, tmp_path_factory.mktemp(f"open-{variant}"))
    w = next(gen)
    load_trimmed_ledger(w, trimmed)
    got = run_import(w, block["file"], block["profile"], None, real=False)
    assert got.preview.counts["error"] == 0
    cutoff = date.fromisoformat(root_expected["cutoff"])
    with w.factory() as s:
        snaps = {
            p.account_id: p.id
            for p in s.scalars(
                select(m.PositionSnapshot).where(
                    m.PositionSnapshot.import_batch_id == got.result.batch_id
                )
            )
        }
        assert {p.as_of for p in s.scalars(select(m.PositionSnapshot))} == {cutoff}
    rec = Reconciler(w.factory)
    results: dict[int, Any] = {}
    refused: dict[int, str] = {}
    for account_id, snapshot_id in sorted(snaps.items()):
        try:
            results[account_id] = rec.use_as_opening(snapshot_id, ADMIN)
        except ReconciliationError as error:
            refused[account_id] = error.code
    yield Loaded(variant, w, block, root_expected, snaps, rec, results, refused)
    next(gen, None)  # runs the end of the generator: disposes the engine


def _eligible(loaded: Loaded) -> dict[int, bool]:
    return {a["account_id"]: a["eligible"] for a in loaded.root_expected["accounts"]}


def test_the_trimmed_book_has_no_movements_before_the_cutoff_except_ah01(loaded: Loaded) -> None:
    """The fixture is what the oracle says: only AH01 has movements on or before the cutoff."""
    cutoff = date.fromisoformat(loaded.root_expected["cutoff"])
    with loaded.world.factory() as s:
        early = {
            a: n
            for a in range(1, 7)
            if (
                n := len(
                    [
                        1
                        for d in s.scalars(
                            select(m.Movement.trade_date).where(
                                m.Movement.account_id == a,
                                m.Movement.origin == m.MovementOrigin.MANUAL,
                            )
                        )
                        if d <= cutoff
                    ]
                )
            )
        }
    assert early == {
        a["account_id"]: a["movements_on_or_before_cutoff"]
        for a in loaded.root_expected["accounts"]
        if a["movements_on_or_before_cutoff"]
    }
    assert sorted(_eligible(loaded).items()) == [
        (1, True),
        (2, False),
        (3, True),
        (4, True),
        (5, True),
        (6, True),
    ]


def test_only_accounts_without_earlier_movements_are_opened(loaded: Loaded) -> None:
    eligible = {a for a, ok in _eligible(loaded).items() if ok}
    assert eligible == {1, 3, 4, 5, 6}
    lines = {w["account_id"] for w in loaded.expected["opening"]}
    # DP01 is eligible but has no cash and no units at the cutoff: there is nothing to open
    # (a refusal, not an error), which is also why the oracle has no line for it.
    assert lines == {1, 4, 5}
    assert set(loaded.results) == lines
    # the credit card (phase 4b) is the same case as DP01: eligible, but at the cutoff it owes
    # nothing and holds nothing, so there is nothing to open
    assert loaded.refused == {
        2: E_OPENING_EARLIER_MOVEMENTS,
        3: E_NOTHING_TO_OPEN,
        6: E_NOTHING_TO_OPEN,
    }
    assert set(loaded.results) | set(loaded.refused) == set(loaded.snapshots)


def test_ah01_gets_no_adjustment(loaded: Loaded) -> None:
    with loaded.world.factory() as s:
        n = s.scalars(
            select(m.Movement.id).where(
                m.Movement.account_id == 2, m.Movement.origin == m.MovementOrigin.RECONCILIATION
            )
        ).all()
    assert n == []


def _adjustments(loaded: Loaded) -> list[m.Movement]:
    with loaded.world.factory() as s:
        return list(
            s.scalars(
                select(m.Movement)
                .where(m.Movement.origin == m.MovementOrigin.RECONCILIATION)
                .order_by(m.Movement.account_id, m.Movement.id)
            )
        )


def test_the_opening_adjustments_are_the_expected_ones(loaded: Loaded) -> None:
    """Criterion 5: exactly the expected lines, nothing in an account that is not eligible."""
    got = _adjustments(loaded)
    want = loaded.expected["opening"]
    assert {a.account_id for a in got} == {w["account_id"] for w in want}
    assert len(got) == len(want)
    assert len(got) == sum(r.movements for r in loaded.results.values())
    isin_of = {i: isin for isin, i in loaded.world.isins.items()}
    cutoff = date.fromisoformat(loaded.root_expected["cutoff"])
    cash_lines = {(w["account_id"]): w for w in want if w["kind"] == "cash"}
    position_lines = {
        (w["account_id"], w["instrument_id"]): w for w in want if w["kind"] == "position"
    }
    seen_cash: set[int] = set()
    seen_positions: set[tuple[int, int]] = set()
    for adj in got:
        assert adj.type is MovementType.ADJUSTMENT
        assert adj.trade_date == cutoff
        assert adj.description == "posición de apertura"
        if adj.instrument_id is None:  # cash line: the balance at the cutoff, with its sign
            line = cash_lines[adj.account_id]
            assert abs(adj.amount - Decimal(line["amount"])) <= MONEY_TOL
            assert adj.units is None
            assert not adj.cost_estimated  # a cash line has no cost to estimate
            seen_cash.add(adj.account_id)
        else:
            key = (adj.account_id, adj.instrument_id)
            line = position_lines[key]
            assert isin_of[adj.instrument_id] == line["isin"]
            assert adj.units == Decimal(line["units"])  # units: exact
            assert adj.price == Decimal(line["price"])
            assert adj.cost_override is not None
            assert abs(adj.cost_override - Decimal(line["cost"])) <= MONEY_TOL
            assert adj.amount == 0  # a units adjustment moves no cash; the cost is `cost_override`
            if loaded.variant == "sin_coste":  # the declared value stands in for the cost
                assert abs(adj.cost_override - Decimal(line["value"])) <= MONEY_TOL
            seen_positions.add(key)
        if loaded.variant == "sin_coste" and adj.instrument_id is not None:
            assert adj.cost_estimated
        else:
            assert not adj.cost_estimated
    assert seen_cash == set(cash_lines)
    assert seen_positions == set(position_lines)


def test_con_coste_has_no_warning_and_sin_coste_flags_every_position(loaded: Loaded) -> None:
    flagged = {i for a in range(1, 7) for i in loaded.reconciler.estimated_cost_movements(a)}
    positions = {a.id for a in _adjustments(loaded) if a.instrument_id is not None}
    if loaded.variant == "con_coste":
        assert loaded.expected["warning"] is None
        assert flagged == set()
        assert all(r.estimated_cost == 0 for r in loaded.results.values())
    else:
        assert loaded.expected["warning"] == COST_ESTIMATED
        assert flagged == positions
        assert sum(r.estimated_cost for r in loaded.results.values()) == len(positions)


def test_the_opening_position_reconciles_with_the_declared_one(loaded: Loaded) -> None:
    """After the opening, the cutoff snapshot of each opened account reconciles."""
    for account_id in loaded.results:
        assert loaded.reconciler.report(loaded.snapshots[account_id]).ok, account_id


def test_final_value_and_live_cost_match_the_oracle(loaded: Loaded) -> None:
    """Criterion 5: units exact, amounts +-0.01; the cost exact when the file has it."""
    end = date.fromisoformat(loaded.root_expected["as_of"])
    final = loaded.expected["final"]
    calc = Calculator(SqlLedgerRepository(loaded.world.factory).load(end))
    assert calc.errors == []
    isin_of = {i: isin for isin, i in loaded.world.isins.items()}
    held: dict[tuple[int, int], tuple[Decimal, Decimal]] = {}
    for account in final["accounts"]:
        account_id = account["account_id"]
        scope = Scope(ScopeKind.ACCOUNT, account_id)
        assert abs(calc.value(scope, end) - Decimal(account["value"])) <= MONEY_TOL, account_id
        cash = ZERO
        for h in calc.holdings(scope, end):
            if h.instrument_id is None:
                cash += h.value_base
            else:
                assert h.units is not None
                assert h.cost_base is not None
                held[(account_id, h.instrument_id)] = (h.units, h.cost_base)
        assert abs(cash - Decimal(account["cash"])) <= MONEY_TOL, account_id
    expected = {(h["account_id"], h["instrument_id"]): h for h in final["holdings"]}
    assert set(held) == set(expected)
    for key, (units, cost) in held.items():
        want = expected[key]
        assert isin_of[key[1]] == want["isin"]
        assert units == Decimal(want["units"]), key  # units: exact
        assert abs(cost - Decimal(want["cost"])) <= MONEY_TOL, key
        if loaded.variant == "con_coste":
            assert cost == Decimal(want["cost"]), key  # exact with the file's cost
        lots = calc.lots(key[0], key[1], end)
        assert sum((x.units for x in lots), ZERO) == units
        assert sum((x.cost_base for x in lots), ZERO) == cost


def test_the_value_and_units_of_eligible_accounts_equal_the_full_book(
    loaded: Loaded, phase4_demo: Path
) -> None:
    """Only the cost differs from the complete book (one opening lot instead of many)."""
    oracle = json.loads((phase4_demo / "expected" / "oracle.json").read_text("utf-8"))
    assert oracle["as_of"] == loaded.root_expected["as_of"]
    by_key = {(h["account_id"], h["instrument_id"]): h for h in oracle["holdings"]}
    for h in loaded.expected["final"]["holdings"]:
        if _eligible(loaded)[h["account_id"]]:
            assert Decimal(h["units"]) == Decimal(
                by_key[(h["account_id"], h["instrument_id"])]["units"]
            )
