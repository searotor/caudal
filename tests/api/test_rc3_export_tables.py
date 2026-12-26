"""Every table is either in the data export or deliberately left out of it (1.0.0rc3)."""

from __future__ import annotations

from app.api.routes.system import _EXPORT_TABLES, EXPORT_EXCLUDED
from app.db import models as m


def _all_models() -> set[str]:
    seen: set[str] = set()
    todo = list(m.Base.__subclasses__())
    while todo:
        cls = todo.pop()
        if getattr(cls, "__tablename__", None):
            seen.add(cls.__name__)
        todo.extend(cls.__subclasses__())
    return seen


def test_every_model_is_exported_or_excluded_on_purpose() -> None:
    exported = {model.__name__ for model in _EXPORT_TABLES}
    assert not exported & EXPORT_EXCLUDED
    assert _all_models() - exported - EXPORT_EXCLUDED == set()


def test_deposits_interest_links_and_withholding_rules_are_exported() -> None:
    exported = {model.__name__ for model in _EXPORT_TABLES}
    assert {"Deposit", "InterestLink", "WithholdingRule"} <= exported
