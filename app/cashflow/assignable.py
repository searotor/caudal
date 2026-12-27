"""Which categories a movement, a rule or a planned item may be given (SPEC 16.2.2): a category
with active subcategories is only a total, so one of those has to be chosen."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.db import models as m


def assignable_category_ids(session: Session) -> frozenset[int]:
    """Active categories without active subcategories."""
    raise NotImplementedError


def require_assignable(session: Session, category_id: int) -> m.Category:
    """The category, or `CategoryError` (`E_CATEGORY_NEEDS_CHILD` if it has subcategories)."""
    raise NotImplementedError
