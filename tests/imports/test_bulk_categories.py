"""Bulk application of the rules (SPEC 5.10; phase 4b criteria 5, 7 and 8)."""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.cashflow.categories import (
    BulkOptions,
    Categories,
    CategoryError,
    RuleInput,
)
from app.core.types import MovementType
from app.db import models as m
from tests.imports.cashflow_support import add_movements, audit_texts, category_ids, movement
from tests.imports.service_support import ADMIN, VIEWER, Env, seed

SENTINEL = "zqxsentinelqzx"


@pytest.fixture
def ids(env: Env) -> dict[str, int]:
    return seed(env)


@pytest.fixture
def cats(env: Env) -> dict[str, int]:
    return category_ids(env.factory)


@pytest.fixture
def svc(env: Env) -> Categories:
    return Categories(env.factory)


def code_of(call: Callable[..., object], *args: object, **kw: object) -> str:
    with pytest.raises(CategoryError) as caught:
        call(*args, **kw)
    return caught.value.code


def audit_rows(env: Env, action: str) -> list[m.AuditLog]:
    with env.factory() as s:
        return list(s.scalars(select(m.AuditLog).where(m.AuditLog.action == action)))


def book(env: Env, ids: dict[str, int]) -> dict[str, int]:
    """Five categorizable movements and two that never are."""
    keys = ("shop1", "shop2", "pay", "manual", "none", "buy", "transfer")
    rows = [
        {"account": ids["cash"], "day": "2024-01-10", "amount": -10, "description": "Shop one"},
        {"account": ids["cash"], "day": "2024-02-10", "amount": -20, "description": "Shop two"},
        {"account": ids["cash"], "day": "2024-02-11", "amount": 100, "description": "Pay day"},
        {"account": ids["cash"], "day": "2024-02-12", "amount": -5, "description": "Shop manual"},
        {"account": ids["cash"], "day": "2024-03-12", "amount": -5, "description": "Unknown"},
        {"account": ids["cash"], "day": "2024-02-13", "amount": -5, "description": "Shop buy",
         "type": MovementType.BUY, "instrument_id": ids["fa"], "units": Decimal(1)},
        {"account": ids["cash"], "day": "2024-02-14", "amount": -5, "description": "Shop move",
         "type": MovementType.TRANSFER_OUT},
    ]  # fmt: skip
    return dict(zip(keys, add_movements(env, rows), strict=True))


def rules(svc: Categories, cats: dict[str, int]) -> None:
    svc.create_rule(
        RuleInput("description", "starts_with", "shop", cats["expense.shopping"]), ADMIN
    )
    svc.create_rule(
        RuleInput("description", "starts_with", "pay", cats["income.salary"], sign="positive"),
        ADMIN,
    )


def test_preview_equals_what_is_applied(
    env: Env, svc: Categories, ids: dict[str, int], cats: dict[str, int]
) -> None:
    mv = book(env, ids)
    rules(svc, cats)
    svc.set_category([mv["manual"]], cats["expense.health"], ADMIN)
    preview = svc.bulk_preview(BulkOptions(), ADMIN)
    # shop1, shop2 -> shopping; pay -> salary; the manual one, the buy and the transfer are out
    assert preview.changes == 3
    assert dict(preview.by_category) == {cats["expense.shopping"]: 2, cats["income.salary"]: 1}
    assert preview.scanned == 4  # shop1, shop2, pay, none (manual is not scanned)
    with env.factory() as s:  # a preview writes nothing
        assert (
            s.scalars(
                select(m.Movement).where(m.Movement.category_source == m.CategorySource.RULE)
            ).first()
            is None
        )
    result = svc.bulk_confirm(preview, ADMIN)
    assert (result.changed, dict(result.by_category)) == (3, dict(preview.by_category))
    assert movement(env, mv["shop1"]).category_id == cats["expense.shopping"]
    assert movement(env, mv["shop1"]).category_source is m.CategorySource.RULE
    assert movement(env, mv["shop1"]).category_rule_id is not None
    assert movement(env, mv["none"]).category_id is None
    assert movement(env, mv["manual"]).category_id == cats["expense.health"]  # untouched
    assert movement(env, mv["buy"]).category_id is None
    assert movement(env, mv["transfer"]).category_id is None
    again = svc.bulk_preview(BulkOptions(), ADMIN)  # idempotent
    assert (again.changes, dict(again.by_category)) == (0, {})
    # one audit row, with counts only
    (row,) = audit_rows(env, "category.bulk_apply")
    assert row.detail is not None
    assert '"changed":3' in row.detail and "shop" not in row.detail.lower()


def test_date_range_and_the_two_modes(
    env: Env, svc: Categories, ids: dict[str, int], cats: dict[str, int]
) -> None:
    mv = book(env, ids)
    rules(svc, cats)
    feb = BulkOptions(date(2024, 2, 1), date(2024, 2, 29))
    preview = svc.bulk_preview(feb, ADMIN)
    assert (
        preview.changes == 3
    )  # shop2, pay and the manual one is not scanned... shop2, pay, manual
    svc.bulk_confirm(preview, ADMIN)
    assert movement(env, mv["shop1"]).category_id is None  # January is out of range
    assert movement(env, mv["shop2"]).category_id == cats["expense.shopping"]
    # change the rules: «solo sin categoría» leaves the assigned ones, «también» re-evaluates them
    first = svc.rules(VIEWER)[0]
    svc.update_rule(
        first.id,
        RuleInput("description", "starts_with", "shop", cats["expense.leisure.travel"]),
        ADMIN,
    )
    only = svc.bulk_preview(BulkOptions(), ADMIN)
    assert dict(only.by_category) == {cats["expense.leisure.travel"]: 1}  # shop1, the only free one
    both = svc.bulk_preview(BulkOptions(only_uncategorized=False), ADMIN)
    assert dict(both.by_category) == {cats["expense.leisure.travel"]: 3}  # shop1, shop2, manual
    svc.bulk_confirm(both, ADMIN)
    assert movement(env, mv["shop2"]).category_id == cats["expense.leisure.travel"]
    # a rule-assigned category that no rule matches any more is removed in the second mode
    svc.delete_rule(first.id, ADMIN)
    gone = svc.bulk_preview(BulkOptions(only_uncategorized=False), ADMIN)
    assert dict(gone.by_category) == {None: 3}
    svc.bulk_confirm(gone, ADMIN)
    row = movement(env, mv["shop2"])
    assert (row.category_id, row.category_source, row.category_rule_id) == (None, None, None)
    assert movement(env, mv["pay"]).category_id == cats["income.salary"]


def test_manual_categories_survive_both_modes(
    env: Env, svc: Categories, ids: dict[str, int], cats: dict[str, int]
) -> None:
    mv = book(env, ids)
    rules(svc, cats)
    svc.set_category([mv["shop1"]], cats["expense.health"], ADMIN)
    svc.set_category([mv["shop2"]], None, ADMIN)  # a manual removal is manual too
    for only in (True, False):
        svc.bulk_confirm(svc.bulk_preview(BulkOptions(only_uncategorized=only), ADMIN), ADMIN)
    assert movement(env, mv["shop1"]).category_id == cats["expense.health"]
    assert movement(env, mv["shop2"]).category_id is None
    assert movement(env, mv["shop2"]).category_source is m.CategorySource.MANUAL


def test_a_change_after_the_preview_makes_the_confirmation_stale(
    env: Env, svc: Categories, ids: dict[str, int], cats: dict[str, int]
) -> None:
    mv = book(env, ids)
    rules(svc, cats)
    preview = svc.bulk_preview(BulkOptions(), ADMIN)
    svc.set_category([mv["shop1"]], cats["expense.health"], ADMIN)
    assert code_of(svc.bulk_confirm, preview, ADMIN) == "E_BULK_STALE"
    assert movement(env, mv["shop2"]).category_id is None  # nothing was written
    assert audit_rows(env, "category.bulk_apply") == []
    assert code_of(svc.bulk_preview, BulkOptions(date(2024, 5, 1), date(2024, 4, 1)), ADMIN) == (
        "E_BULK_RANGE"
    )


def test_a_second_concurrent_run_gets_a_closed_code(
    env: Env, svc: Categories, ids: dict[str, int], cats: dict[str, int]
) -> None:
    """Single job: while one run is in progress another gets E_BULK_BUSY, and the slot is
    free again afterwards (also after an error)."""
    book(env, ids)
    rules(svc, cats)
    entered = threading.Event()
    release = threading.Event()
    state = {"first": True}

    def clock() -> float:
        if state["first"]:
            state["first"] = False
            entered.set()
            release.wait(5)
        return time.monotonic()

    slow = Categories(env.factory, clock=clock)
    outcome: dict[str, object] = {}

    def run() -> None:
        outcome["preview"] = slow.bulk_preview(BulkOptions(), ADMIN)

    worker = threading.Thread(target=run)
    worker.start()
    assert entered.wait(5)
    assert code_of(svc.bulk_preview, BulkOptions(), ADMIN) == "E_BULK_BUSY"
    release.set()
    worker.join(10)
    assert outcome["preview"] is not None
    svc.bulk_preview(BulkOptions(), ADMIN)  # the slot was released


def test_the_time_budget_stops_the_job_and_writes_nothing(
    env: Env, svc: Categories, ids: dict[str, int], cats: dict[str, int]
) -> None:
    mv = book(env, ids)
    rules(svc, cats)
    preview = svc.bulk_preview(BulkOptions(), ADMIN)
    ticks = iter(range(1000))
    late = Categories(env.factory, clock=lambda: float(next(ticks)), time_budget=0.5)
    assert code_of(late.bulk_preview, BulkOptions(), ADMIN) == "E_BULK_TIMEOUT"
    assert code_of(late.bulk_confirm, preview, ADMIN) == "E_BULK_TIMEOUT"
    assert movement(env, mv["shop1"]).category_id is None
    assert audit_rows(env, "category.bulk_apply") == []
    svc.bulk_confirm(preview, ADMIN)  # the slot is free after a timeout
    assert Categories(env.factory).__dict__["_budget"] == 60.0  # SPEC: 60 s


def test_no_sentinel_in_the_bulk_audit(
    env: Env, svc: Categories, ids: dict[str, int], cats: dict[str, int]
) -> None:
    add_movements(
        env,
        [{"account": ids["cash"], "day": "2024-03-01", "amount": -9,
          "description": f"x {SENTINEL}", "counterparty": f"y {SENTINEL}"}],
    )  # fmt: skip
    svc.create_rule(RuleInput("description", "contains", SENTINEL, cats["expense.health"]), ADMIN)
    svc.bulk_confirm(svc.bulk_preview(BulkOptions(), ADMIN), ADMIN)
    assert SENTINEL not in audit_texts(env).lower()


@pytest.mark.parametrize("rule_count", [500])
def test_500_rules_over_10000_movements_in_under_two_seconds(
    env: Env, svc: Categories, ids: dict[str, int], cats: dict[str, int], rule_count: int
) -> None:
    """Criterion 5, through the service: the whole preview (load, match, count) of a book of
    10 000 movements with 500 rules (every operator, both fields) takes < 2 s on the reference
    machine (``CAUDAL_PERF_SLACK`` widens it on shared runners)."""
    cat = cats["expense.shopping"]
    with env.factory.begin() as s:
        for i in range(rule_count):
            field = m.RuleField.DESCRIPTION if i % 2 else m.RuleField.COUNTERPARTY
            op = (m.RuleOp.EQUALS, m.RuleOp.STARTS_WITH, m.RuleOp.CONTAINS)[i % 3]
            s.add(
                m.CategoryRule(
                    priority=i + 1, field=field, op=op, value=f"zz{i:04d}",
                    sign=m.RuleSign.ANY, category_id=cat,
                )
            )  # fmt: skip
    add_movements(
        env,
        [
            {
                "account": ids["cash"],
                "day": date.fromordinal(date(2020, 1, 1).toordinal() + i % 1500),
                "amount": -(i % 97 + 1),
                "description": f"purchase number {i} at some shop"
                if i % 5
                else f"zz{i % 500:04d} x",
                "counterparty": f"merchant {i % 300}" if i % 7 else f"zz{i % 500:04d}",
            }
            for i in range(10_000)
        ],
    )
    start = time.perf_counter()
    preview = svc.bulk_preview(BulkOptions(), ADMIN)
    elapsed = time.perf_counter() - start
    assert preview.scanned == 10_000
    assert preview.changes > 0
    assert elapsed < 2.0 * float(os.environ.get("CAUDAL_PERF_SLACK", "1"))
