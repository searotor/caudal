"""The import preview and the categories that have subcategories (SPEC 16.2.2). Invented data."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.cashflow.categories import Categories, RuleInput
from app.db import models as m
from app.imports.types import ImportError_, PreviewDecisions
from tests.imports.service_support import ADMIN, Env
from tests.imports.test_import_categories import cats as cats
from tests.imports.test_import_categories import preview
from tests.imports.test_import_categories import world as world

SHOP = "Streaming Ficticio SL"


def _rule(env: Env, category: int) -> int:
    return Categories(env.factory).create_rule(
        RuleInput("counterparty", "equals", SHOP, category), ADMIN
    )


def _child(env: Env, parent: int) -> int:
    return Categories(env.factory).create_category("Hija inventada", ADMIN, parent_id=parent)


def _code(call: object, *args: object, **kw: object) -> str:
    with pytest.raises(ImportError_) as error:
        call(*args, **kw)  # type: ignore[operator]
    return str(error.value.code)


def test_a_row_cannot_be_given_one(env: Env, world: dict[str, int], cats: dict[str, int]) -> None:
    batch = preview(env, world)
    ref = env.importer.preview_rows(batch, ADMIN)[0].ref
    wrong = PreviewDecisions(category_overrides={ref: cats["expense.taxes"]})
    assert _code(env.importer.resolve, batch, wrong, ADMIN) == "E_CATEGORY_NEEDS_CHILD"
    right = PreviewDecisions(category_overrides={ref: cats["expense.taxes.taxes"]})
    env.importer.resolve(batch, right, ADMIN)
    env.importer.commit(batch, ADMIN)


def test_a_marked_rule_leaves_its_rows_pending(
    env: Env, world: dict[str, int], cats: dict[str, int]
) -> None:
    _rule(env, cats["expense.health"])
    _rule(env, cats["expense.shopping"])  # also fits, later
    _child(env, cats["expense.health"])
    batch = preview(env, world)
    rows = env.importer.preview_rows(batch, ADMIN)
    assert [(r.category.category_id, r.category.source) for r in rows] == [(None, None)] * 3
    env.importer.commit(batch, ADMIN)
    with env.factory() as s:
        found = s.scalars(select(m.Movement).where(m.Movement.counterparty == SHOP)).all()
    assert len(found) == 2
    assert {(x.category_id, x.category_source, x.category_rule_id) for x in found} == {
        (None, None, None)
    }


@pytest.mark.parametrize("by_hand", [True, False])
def test_a_subcategory_made_after_the_preview_asks_to_look_again(
    env: Env, world: dict[str, int], cats: dict[str, int], by_hand: bool
) -> None:
    parent = cats["expense.health"]
    if not by_hand:
        _rule(env, parent)
    batch = preview(env, world)
    if by_hand:
        ref = env.importer.preview_rows(batch, ADMIN)[0].ref
        env.importer.resolve(batch, PreviewDecisions(category_overrides={ref: parent}), ADMIN)
    _child(env, parent)
    assert _code(env.importer.commit, batch, ADMIN) == "E_PREVIEW_STALE"
    # the preview, seen again, leaves them pending and can be confirmed
    assert env.importer.get_preview(batch, ADMIN).uncategorized == 3
    env.importer.commit(batch, ADMIN)
    with env.factory() as s:
        assert s.scalar(select(m.Movement.id).where(m.Movement.category_id == parent)) is None
