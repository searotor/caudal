"""«Por reasignar» (SPEC 16.2.2): what still points at a category that now has subcategories.

Nothing here moves anything: the movements are assigned with `Categories.set_category`, and the
rules and planned items are edited in their own screens."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from typing import Any

from sqlalchemy import ColumnElement, and_, func, select
from sqlalchemy.orm import InstrumentedAttribute, Session, sessionmaker

from app.cashflow.assignable import categories_needing_child
from app.core.roles import require_viewer
from app.core.types import Actor
from app.db import models as m
from app.db.repository import categorizable_condition


@dataclass(frozen=True, slots=True)
class Leftover:
    """What one category has assigned to it directly: counts only."""

    category_id: int
    movements: int
    rules: int
    planned_items: int


def leftover_movements(parents: Collection[int]) -> ColumnElement[bool]:
    """The movements directly in ``parents`` that can be given another category."""
    return and_(m.Movement.category_id.in_(sorted(parents)), categorizable_condition())


def leftovers(factory: sessionmaker[Session], actor: Actor) -> list[Leftover]:
    """The categories with something to reassign, in the order of the tree."""
    require_viewer(actor)
    with factory() as session:
        parents = categories_needing_child(session)
        if not parents:
            return []

        def count(
            column: InstrumentedAttribute[Any], *conditions: ColumnElement[bool]
        ) -> dict[int, int]:
            rows = session.execute(select(column, func.count()).where(*conditions).group_by(column))
            return {i: n for i, n in rows}

        movements = count(m.Movement.category_id, leftover_movements(parents))
        rules = count(m.CategoryRule.category_id, m.CategoryRule.category_id.in_(parents))
        items = count(m.PlannedItem.category_id, m.PlannedItem.category_id.in_(parents))
        order = session.scalars(
            select(m.Category.id)
            .where(m.Category.id.in_(movements.keys() | rules.keys() | items.keys()))
            .order_by(m.Category.sort_order, m.Category.id)
        )
        return [Leftover(i, movements.get(i, 0), rules.get(i, 0), items.get(i, 0)) for i in order]
