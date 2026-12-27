"""Which categories a movement, a rule or a planned item may be given (SPEC 16.2.2): a category
with active subcategories is only a total, so one of those has to be chosen.

Every service that writes a category somebody chose goes through `require_assignable`, and every
one that applies rules through `rule_matcher`, which marks the rules that lost their category."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace
from typing import Final

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cashflow.errors import CashflowDomainError
from app.core.categorize import CategoryRuleSpec, RuleMatcher
from app.db import models as m
from app.db.repository import SqlLedgerRepository

E_CATEGORY_NOT_FOUND: Final = "E_CATEGORY_NOT_FOUND"
E_CATEGORY_ARCHIVED: Final = "E_CATEGORY_ARCHIVED"
E_CATEGORY_NEEDS_CHILD: Final = "E_CATEGORY_NEEDS_CHILD"


class CategoryError(CashflowDomainError):
    """A refused action; ``code`` is one of the closed ``E_*`` codes (never a text)."""


def categories_needing_child(session: Session) -> frozenset[int]:
    """The ones with an active subcategory: they keep what they have and take nothing new."""
    return frozenset(
        session.scalars(
            select(m.Category.parent_id)
            .where(m.Category.parent_id.is_not(None), m.Category.archived_at.is_(None))
            .distinct()
        )
    )


def assignable_category_ids(session: Session) -> frozenset[int]:
    """Active categories without active subcategories."""
    active = session.scalars(select(m.Category.id).where(m.Category.archived_at.is_(None)))
    return frozenset(active) - categories_needing_child(session)


def require_assignable(session: Session, category_id: int) -> m.Category:
    """The category, or `CategoryError` (`E_CATEGORY_NEEDS_CHILD` if it has subcategories)."""
    category = session.get(m.Category, category_id)
    if category is None:
        raise CategoryError(E_CATEGORY_NOT_FOUND)
    if category.archived_at is not None:
        raise CategoryError(E_CATEGORY_ARCHIVED)
    if category_id in categories_needing_child(session):
        raise CategoryError(E_CATEGORY_NEEDS_CHILD)
    return category


def marked_rules(session: Session, rules: Iterable[CategoryRuleSpec]) -> list[CategoryRuleSpec]:
    """The rules, with `needs_child` on those of a category that now needs a subcategory."""
    parents = categories_needing_child(session)
    return [replace(r, needs_child=True) if r.category_id in parents else r for r in rules]


def rule_matcher(repo: SqlLedgerRepository, session: Session) -> RuleMatcher:
    """The active rules of the book, marked, ready to match."""
    return RuleMatcher(marked_rules(session, repo.load_category_rules(session=session)))
