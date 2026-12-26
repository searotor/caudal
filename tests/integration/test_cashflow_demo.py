"""Phase 4b on the demo: criteria 4, 5b, 6, 7 and 10 (SPEC 13; 5.10; decision 28).

The whole demo (with the credit card statement) is imported through the real pipeline, the
example rules of ``demo/rules.yaml`` are installed through the service (category codes mapped to the
seeded categories) and applied in bulk; the monthly figures of the service must equal the oracle
``expected/cashflow_monthly.json`` (written by the generator's own implementation) to the cent.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal
from pathlib import Path
from typing import Any

import pytest
import yaml
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.cashflow.categories import BulkOptions, Categories, RuleInput
from app.cashflow.service import CashflowService
from app.core.calc import Calculator
from app.core.calc.flags import Flag
from app.core.categorize import CATEGORIZABLE_TYPES
from app.core.textnorm import normalize_text
from app.core.types import Actor, Role, Scope, ScopeKind
from app.db import models as m
from app.db.repository import SqlLedgerRepository
from app.imports.types import ImportTarget, PreviewDecisions, SourceRef
from app.reports.service import ReportQuery, ReportsService
from tests.imports.cashflow_support import category_ids
from tests.integration.recon_world import Baseline, clone_database
from tests.integration.test_demo_imports import ADMIN, _decisions, _make_world

REPO = Path(__file__).resolve().parents[2]
CENT = Decimal("0.01")
RATE = Decimal("0.0000000001")
VIEWER = Actor(kind="user", id="2", role=Role.VIEWER)
CARD_FILE = ("tarjeta_credito_extracto.csv", "tarjeta_credito_csv.yaml")


@dataclass
class Rig:
    factory: sessionmaker[Session]
    cats: Categories
    cashflow: CashflowService
    ids: dict[str, int]  # category system_key -> id
    accounts: dict[str, int]  # demo code -> account id
    oracle: dict[str, Any]
    out: Path


def demo_rules() -> list[dict[str, Any]]:
    data = yaml.safe_load((REPO / "demo" / "rules.yaml").read_text("utf-8"))
    assert data["schema"] == 1
    rules = data["rules"]
    assert isinstance(rules, list)
    return rules


def account_codes(ledger: dict[str, Any]) -> dict[str, int]:
    by_name = {a["name"]: a["id"] for a in ledger["accounts"]}
    return {
        "CC01": by_name["Cuenta corriente conjunta"],
        "AH01": by_name["Cuenta ahorro privativa"],
        "TC01": by_name["Tarjeta de crédito"],
    }


def install_demo_rules(svc: Categories, ids: dict[str, int], accounts: dict[str, int]) -> list[int]:
    """The 12 example rules of the demo, in file order, with their codes mapped to ids."""
    created: list[int] = []
    for r in demo_rules():
        created.append(
            svc.create_rule(
                RuleInput(
                    field=r["field"],
                    op=r["op"],
                    value=r["value"],
                    category_id=ids[r["category"]],
                    sign=r["sign"],
                    account_id=None if r["account"] is None else accounts[r["account"]],
                    priority=r["priority"],
                ),
                ADMIN,
            )
        )
    return created


def make_rig(baseline: Baseline, dest: Path) -> Rig:
    factory = clone_database(baseline, dest)
    out = baseline.world.out
    ledger = json.loads((out / "ledger" / "demo-ledger.json").read_text("utf-8"))
    return Rig(
        factory=factory,
        cats=Categories(factory),
        cashflow=CashflowService(factory, today=lambda: date(2026, 1, 15)),
        ids=category_ids(factory),
        accounts=account_codes(ledger),
        oracle=json.loads((out / "expected" / "cashflow_monthly.json").read_text("utf-8")),
        out=out,
    )


@pytest.fixture(scope="module")
def rig(baseline: Baseline, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Rig]:
    r = make_rig(baseline, tmp_path_factory.mktemp("cashflow") / "db.sqlite")
    yield r
    r.factory.kw["bind"].dispose()


@pytest.fixture(scope="module")
def applied(rig: Rig) -> dict[str, int]:
    """Rules installed and applied in bulk; returns the preview and result counts."""
    install_demo_rules(rig.cats, rig.ids, rig.accounts)
    preview = rig.cats.bulk_preview(BulkOptions(), ADMIN)
    result = rig.cats.bulk_confirm(preview, ADMIN)
    return {"preview": preview.changes, "applied": result.changed}


def _q(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_EVEN)


# ---------------------------------------------------------------- criterion 4 and 7


def test_bulk_preview_equals_what_was_applied_on_the_demo(
    rig: Rig, applied: dict[str, int]
) -> None:
    """Criterion 7 on the demo: the preview counted exactly what the confirmation changed, and
    the oracle assigns a category to exactly that many movements."""
    assigned = sum(1 for v in rig.oracle["assignments"].values() if v is not None)
    assert applied["preview"] == applied["applied"] == assigned > 0
    with rig.factory() as s:
        rows = list(s.scalars(select(m.AuditLog).where(m.AuditLog.action == "category.bulk_apply")))
    assert len(rows) == 1
    assert rows[0].detail is not None
    assert json.loads(rows[0].detail)["changed"] == assigned


def test_monthly_figures_match_the_oracle_to_the_cent(rig: Rig, applied: dict[str, int]) -> None:
    """Criterion 4: income, expense by category, savings and rate of every month (60)."""
    del applied
    months = rig.oracle["months"]
    assert len(months) == 60
    series = rig.cashflow.series(VIEWER, end_month=date(2025, 12, 1), months=60)
    by_code = {v: k for k, v in rig.ids.items()}
    assert len(series) == 60
    for want, got in zip(months, series, strict=True):
        label = want["month"]
        assert got.month.isoformat()[:7] == label
        assert _q(got.income) == Decimal(want["income"]), label
        assert _q(got.expense) == Decimal(want["expense"]), label
        assert _q(got.savings) == Decimal(want["savings"]), label
        if want["savings_rate"] is None:
            assert got.savings_rate is None, label
        else:
            assert got.savings_rate is not None
            assert got.savings_rate.quantize(RATE, rounding=ROUND_HALF_EVEN) == Decimal(
                want["savings_rate"]
            ), label
        for kind, mine in (
            ("expense", got.expense_by_category),
            ("income", got.income_by_category),
        ):
            expected = want[f"{kind}_by_category"]
            seen = {
                ("uncategorized" if cid is None else by_code[cid]): _q(v) for cid, v in mine.items()
            }
            for code, text in expected.items():
                assert seen.pop(code, Decimal("0.00")) == Decimal(text), (label, kind, code)
            assert not seen, (label, kind, seen)  # nothing outside the oracle's keys


def test_uncategorized_movements_are_the_ones_without_a_rule(
    rig: Rig, applied: dict[str, int]
) -> None:
    del applied
    missing = sum(1 for v in rig.oracle["assignments"].values() if v is None)
    with rig.factory() as s:
        tracked = select(m.Account.id).where(m.Account.track_cashflow.is_(True))
        rows = list(
            s.scalars(
                select(m.Movement).where(
                    m.Movement.account_id.in_(tracked),
                    m.Movement.instrument_id.is_(None),
                    m.Movement.type.in_(sorted(CATEGORIZABLE_TYPES)),
                )
            )
        )
    assert len(rows) == len(rig.oracle["assignments"])
    assert sum(1 for r in rows if r.category_id is None) == missing


# ---------------------------------------------------------------- criterion 10


def test_credit_card_purchases_count_but_the_settlement_does_not(
    rig: Rig, applied: dict[str, int]
) -> None:
    """Decision 28: purchases are expense by category, the paired monthly settlement changes
    neither income nor expense, and the negative balance raises no ``negative_cash``."""
    del applied
    card = rig.accounts["TC01"]
    before = rig.cashflow.series(VIEWER, end_month=date(2025, 12, 1), months=60)
    on_card = rig.cashflow.series(VIEWER, end_month=date(2025, 12, 1), months=60, account_id=card)
    assert sum((s.expense for s in on_card), Decimal(0)) > 0
    with rig.factory() as s:
        card_total = sum(
            (
                mv.amount
                for mv in s.scalars(
                    select(m.Movement).where(
                        m.Movement.account_id == card,
                        m.Movement.instrument_id.is_(None),
                        m.Movement.type.in_(sorted(CATEGORIZABLE_TYPES)),
                    )
                )
            ),
            Decimal(0),
        )
    # purchases and the refund are all the card contributes (no internal category on it)
    assert sum((s.savings for s in on_card), Decimal(0)) == card_total < 0
    categorized = {
        cid
        for s in on_card
        for cid in s.expense_by_category
        if cid is not None and cid in {rig.ids["expense.leisure.subscriptions"]}
    }
    assert categorized  # purchases by category
    with rig.factory() as s:
        legs = list(
            s.scalars(
                select(m.Movement).where(
                    m.Movement.type.in_(("transfer_in", "transfer_out")),
                    m.Movement.transfer_peer_id.is_not(None),
                    m.Movement.account_id == card,
                )
            )
        )
        peers = {leg.transfer_peer_id for leg in legs}
    assert len(legs) == 59
    assert all(leg.type.value == "transfer_in" for leg in legs)
    # the settlement is in the book: removing it (both legs) changes no income or expense
    with rig.factory.begin() as s:
        ids = [leg.id for leg in legs] + [p for p in peers if p is not None]
        s.execute(update(m.Movement).where(m.Movement.id.in_(ids)).values(transfer_peer_id=None))
        s.execute(delete(m.Movement).where(m.Movement.id.in_(ids)))
    after = rig.cashflow.series(VIEWER, end_month=date(2025, 12, 1), months=60)
    assert [(s.income, s.expense) for s in before] == [(s.income, s.expense) for s in after]


def test_the_negative_card_balance_raises_no_negative_cash(rig: Rig) -> None:
    card = rig.accounts["TC01"]
    ledger = SqlLedgerRepository(rig.factory).load(date(2025, 12, 31))
    calc = Calculator(ledger)
    points = calc.daily(Scope(ScopeKind.ACCOUNT, card), date(2021, 1, 1), date(2025, 12, 31))
    assert calc.cash_balance(card, "EUR", date(2025, 12, 31)) < 0
    assert not any(p.flags & Flag.NEGATIVE_CASH for p in points)


# ---------------------------------------------------------------- criterion 5b


def test_categories_change_no_fifo_twr_or_xirr_figure(baseline: Baseline, tmp_path: Path) -> None:
    """Recategorizing everything does not change a single figure of the engine."""
    rig = make_rig(baseline, tmp_path / "fifo.sqlite")
    repo = SqlLedgerRepository(rig.factory)
    end = date(2025, 12, 31)
    household = Scope(ScopeKind.HOUSEHOLD)

    def figures() -> tuple[Any, ...]:
        calc = Calculator(repo.load(end))
        with rig.factory() as s:
            pairs = [
                (a, i)
                for a, i in s.execute(
                    select(m.Movement.account_id, m.Movement.instrument_id)
                    .where(m.Movement.instrument_id.is_not(None))
                    .distinct()
                    .order_by(m.Movement.account_id, m.Movement.instrument_id)
                )
            ]
        return (
            calc.summary(household, date(2021, 1, 1), end),
            calc.summary(household, date(2025, 1, 1), end),
            [calc.lots(a, i, end) for a, i in pairs],
            calc.holdings(household, end),
        )

    plain = figures()
    install_demo_rules(rig.cats, rig.ids, rig.accounts)
    rig.cats.bulk_confirm(rig.cats.bulk_preview(BulkOptions(), ADMIN), ADMIN)
    ruled = figures()
    with rig.factory() as s:
        every = [
            mid
            for mid in s.scalars(
                select(m.Movement.id)
                .join(m.Account, m.Account.id == m.Movement.account_id)
                .where(
                    m.Account.track_cashflow.is_(True),
                    m.Movement.instrument_id.is_(None),
                    m.Movement.type.in_(sorted(CATEGORIZABLE_TYPES)),
                )
            )
        ]
    for start in range(0, len(every), 500):
        rig.cats.set_category(every[start : start + 500], rig.ids["internal.own_assets"], ADMIN)
    recategorized = figures()
    assert plain == ruled == recategorized
    rig.factory.kw["bind"].dispose()


# ---------------------------------------------------------------- criterion 6


def _card_import(rig_world: Any, *, rules: bool) -> Any:
    """Preview of the card statement in a fresh database (optionally with the demo rules)."""
    w = rig_world
    ledger = w.ledger
    cats = Categories(w.factory)
    ids = category_ids(w.factory)
    if rules:
        install_demo_rules(cats, ids, account_codes(ledger))
    name, profile = CARD_FILE
    pv = w.inline.preview(
        (w.out / name).read_bytes(), w.profiles[profile], ImportTarget(account_id=6), ADMIN,
        file_name=name,
    )  # fmt: skip
    return cats, ids, pv


def test_preview_proposes_a_category_per_row_with_totals_and_a_manual_override(
    phase4_demo: Path, tmp_path: Path
) -> None:
    """Criterion 6: the preview of a demo statement shows the proposed category of every row and
    the totals by category; an override made in the preview is stored as ``manual``; the commit
    writes exactly what the preview showed."""
    w = next(_make_world(phase4_demo, tmp_path))
    try:
        _cats, ids, pv = _card_import(w, rules=True)
        oracle = json.loads((phase4_demo / "expected" / "cashflow_monthly.json").read_text("utf-8"))
        ledger = w.ledger
        card_moves = [
            mv
            for mv in ledger["movements"]
            if mv["account_id"] == 6 and mv["type"] in {"contribution", "withdrawal"}
        ]
        want_none = sum(1 for mv in card_moves if oracle["assignments"][str(mv["id"])] is None)
        assert pv.categorizable == len(card_moves) == 370
        assert pv.uncategorized == want_none > 0
        by_code = {v: k for k, v in ids.items()}
        totals_by_code = {
            ("uncategorized" if cid is None else by_code[cid]): v
            for (cid, _currency), v in pv.category_totals.items()
        }
        expected_totals: dict[str, Decimal] = {}
        for mv in card_moves:
            code = oracle["assignments"][str(mv["id"])] or "uncategorized"
            expected_totals[code] = expected_totals.get(code, Decimal(0)) + Decimal(mv["amount"])
        assert totals_by_code == expected_totals

        rows = w.inline.preview_rows(pv.batch_id, ADMIN, limit=1000)
        assert len(rows) == 370
        assert {r.category.source for r in rows} == {"rule", None}
        assert sum(1 for r in rows if r.category.category_id is None) == want_none
        assert all(r.category.rule_id is not None for r in rows if r.category.source == "rule")
        assert w.inline.preview_rows(pv.batch_id, ADMIN, offset=360, limit=100) == rows[360:]

        # the user picks a category for the first uncategorized row and removes another's
        free = next(r for r in rows if r.category.category_id is None)
        ruled = next(r for r in rows if r.category.source == "rule")
        health = ids["expense.health"]
        pv2 = w.inline.resolve(
            pv.batch_id,
            PreviewDecisions(
                category_overrides={free.ref: health, ruled.ref: None},
                **_account_free(_decisions(w, pv)),
            ),
            ADMIN,
        )
        again = {r.ref: r for r in w.inline.preview_rows(pv.batch_id, ADMIN, limit=1000)}
        assert again[free.ref].category.source == "manual"
        assert again[free.ref].category.category_id == health
        assert again[ruled.ref].category.source == "manual"
        assert again[ruled.ref].category.category_id is None
        assert pv2.uncategorized == pv.uncategorized  # one filled, one emptied
        # a later answer replaces the earlier one
        pv3 = w.inline.resolve(
            pv.batch_id,
            PreviewDecisions(category_overrides={ruled.ref: ids["expense.shopping"]}),
            ADMIN,
        )
        assert pv3.uncategorized == pv.uncategorized - 1

        proposal = {
            r.ref: r.category for r in w.inline.preview_rows(pv.batch_id, ADMIN, limit=1000)
        }
        result = w.inline.commit(pv.batch_id, ADMIN, expected_sha256=pv.file_sha256)
        assert result.movements > 0
        with w.factory() as s:
            stored = list(
                s.scalars(
                    select(m.Movement).where(
                        m.Movement.import_batch_id == result.batch_id,
                        m.Movement.type.in_(("contribution", "withdrawal")),
                    )
                )
            )
        assert len(stored) == 370
        by_ext = {mv.external_id: mv for mv in stored}
        # the stored rows equal the proposal (external ids are TC01-NNNNNN: sheet 1, row n + 1)
        manual = [mv for mv in stored if mv.category_source is m.CategorySource.MANUAL]
        assert {mv.category_id for mv in manual} == {health, ids["expense.shopping"]}
        assert all(mv.category_rule_id is None for mv in manual)
        ruled_rows = [mv for mv in stored if mv.category_source is m.CategorySource.RULE]
        assert all(mv.category_rule_id is not None for mv in ruled_rows)
        assert len(ruled_rows) == sum(1 for c in proposal.values() if c.source == "rule")
        assert sum(1 for mv in stored if mv.category_id is None) == pv3.uncategorized
        assert len(by_ext) == 370
        # the whole proposal, per category, equals what was stored
        want = sorted((c.category_id or 0, c.source or "") for c in proposal.values())
        got = sorted(
            (mv.category_id or 0, mv.category_source.value if mv.category_source else "")
            for mv in stored
        )
        assert want == got
        assert SourceRef is not None
    finally:
        w.factory.kw["bind"].dispose()


def _account_free(d: PreviewDecisions) -> dict[str, Any]:
    """The decisions of the helper without its category overrides (the test passes its own)."""
    return {
        "account_aliases": d.account_aliases,
        "instrument_aliases": d.instrument_aliases,
        "accepted_transfer_pairs": d.accepted_transfer_pairs,
    }


def test_without_rules_every_row_is_uncategorized_and_commit_stores_no_category(
    phase4_demo: Path, tmp_path: Path
) -> None:
    w = next(_make_world(phase4_demo, tmp_path))
    try:
        _cats, _ids, pv = _card_import(w, rules=False)
        assert pv.categorizable == pv.uncategorized == 370
        assert {cid for cid, _ in pv.category_totals} == {None}
        pv = w.inline.resolve(pv.batch_id, _decisions(w, pv), ADMIN)
        result = w.inline.commit(pv.batch_id, ADMIN)
        with w.factory() as s:
            stored = list(
                s.scalars(select(m.Movement).where(m.Movement.import_batch_id == result.batch_id))
            )
        assert all(mv.category_id is None and mv.category_source is None for mv in stored)
    finally:
        w.factory.kw["bind"].dispose()


def test_the_log_stays_clean_during_a_categorized_import(
    phase4_demo: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    w = next(_make_world(phase4_demo, tmp_path))
    try:
        _cats, _ids, pv = _card_import(w, rules=True)
        w.inline.preview_rows(pv.batch_id, ADMIN)
        w.inline.discard(pv.batch_id, ADMIN)
    finally:
        w.factory.kw["bind"].dispose()
    text = caplog.text.lower()
    for sentinel in ("streaming ficticio", "restaurante demo", "gasolinera", "nomina mensual"):
        assert sentinel not in text


def test_preview_rows_cache_is_bounded_and_evicted(
    phase4_demo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.imports.service as service

    w = next(_make_world(phase4_demo, tmp_path))
    try:
        _cats, _ids, pv = _card_import(w, rules=True)
        w.inline.preview_rows(pv.batch_id, ADMIN)
        assert len(w.inline._rows_cache) == 1
        w.inline.discard(pv.batch_id, ADMIN)
        assert not w.inline._rows_cache  # evicted on discard

        monkeypatch.setattr(service, "_ROWS_CACHE_ROWS", 100)
        _cats2, _ids2, pv2 = _card_import(w, rules=True)
        assert len(w.inline.preview_rows(pv2.batch_id, ADMIN, limit=1000)) == 370
        assert not w.inline._rows_cache  # larger than the total bound: not retained
    finally:
        w.factory.kw["bind"].dispose()


# ---------------------------------------------------------------- phase 8a: reports


def test_reports_equal_the_oracle_to_the_cent(rig: Rig, applied: dict[str, int]) -> None:
    """Breakdown of the 60 months and counterparties of every month against `reports.json`."""
    del applied
    oracle = json.loads((rig.out / "expected" / "reports.json").read_text("utf-8"))
    reports = ReportsService(rig.factory, secret=b"k" * 32, today=lambda: date(2026, 1, 15))
    by_code = {v: k for k, v in rig.ids.items()}
    assert len(oracle["months"]) == 60
    for month, want in oracle["months"].items():
        data = reports.breakdown(VIEWER, ReportQuery(period="month", ref=month))
        for side in ("income", "expense"):
            assert Decimal(data[side]["total"]) == Decimal(want[side]["total"]), (month, side)
            seen: dict[str, Decimal] = {}
            for row in data[side]["rows"]:
                for entry in [row, *row["children"]]:
                    cid = entry["category_id"]
                    code = "uncategorized" if cid is None else by_code[cid]
                    if Decimal(entry["value"]) != 0:
                        seen[code] = Decimal(entry["value"])
            assert seen == {k: Decimal(v) for k, v in want[side]["by_category"].items()}, month
            ranking = reports.counterparties(VIEWER, ReportQuery(period="month", ref=month), side)
            expected = want[side]["counterparties"]
            got = sorted(
                (normalize_text(r["label"] or ""), r["count"], Decimal(r["value"]))
                for r in ranking["rows"]
            )
            top = sorted((r["text"], r["count"], Decimal(r["value"])) for r in expected[: len(got)])
            assert len(got) == min(len(expected), 20), (month, side)
            assert got == top, (month, side)
