"""Names for the pages: ids to display names, added to the data of the pages that list ids.

The additive ``lookups`` key is present in the JSON of the routes that use it too (an additive
change); it holds only what the viewer already reads in the lists of institutions, holders,
accounts, instruments and categories.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from app.api.services import Services
from app.cashflow.categories import CategoryView
from app.core.types import Actor
from app.db import models as m
from app.prices.registry import PROVIDERS

_PROVIDER_NAMES = {"yahoo": "Yahoo Finance", "eodhd": "EODHD"}  # brand names: not translated


def search_providers() -> list[dict[str, str]]:
    """The price providers that can be searched by ISIN or ticker: ``{id, name}``."""
    return [{"id": p.id, "name": _PROVIDER_NAMES.get(p.id, p.id)} for p in PROVIDERS]


def _category(c: CategoryView) -> dict[str, Any]:
    """What the category selector needs of each one (SPEC 16.2.4)."""
    return {
        "id": c.id,
        "parent_id": c.parent_id,
        "kind": str(c.kind),
        "system_key": c.system_key,  # the drawing of the budget
        "name": c.name,
        "full_name": c.full_name,
        "archived": c.archived,
        "assignable": c.assignable,
        "recent_uses": c.recent_uses,
    }


def reference_names(
    services: Services, actor: Actor, locale: str, *, with_categories: bool = False
) -> dict[str, Any]:
    with services.factory() as session:
        institutions = {i.id: i.name for i in session.scalars(select(m.Institution))}
        holders = [
            {
                "id": h.id,
                "name": h.display_name,
                "slug": h.sensor_slug,
                "archived": h.archived_at is not None,
            }
            for h in session.scalars(select(m.Holder).order_by(m.Holder.display_name))
        ]
        shares: dict[int, list[dict[str, Any]]] = {}
        for link in session.scalars(
            select(m.AccountHolder).order_by(m.AccountHolder.account_id, m.AccountHolder.holder_id)
        ):
            shares.setdefault(link.account_id, []).append(
                {"holder_id": link.holder_id, "share_pct": str(link.share_pct)}
            )
        accounts = [
            {
                "id": a.id,
                "name": a.name,
                "currency": a.currency,
                "type": a.type.value,
                "institution": institutions.get(a.institution_id),
                "archived": a.archived_at is not None,
                "cash_tracking": a.cash_tracking,
                "track_cashflow": a.track_cashflow,
                "holders": shares.get(a.id, []),
            }
            for a in session.scalars(select(m.Account).order_by(m.Account.name))
        ]
        instruments = [
            {
                "id": i.id,
                "name": i.name,
                "isin": i.isin,
                "ticker": i.ticker,
                "currency": i.currency,
                "archived": i.archived_at is not None,
            }
            for i in session.scalars(select(m.Instrument).order_by(m.Instrument.name))
        ]
    out: dict[str, Any] = {
        "holders": holders,
        "accounts": accounts,
        "instruments": instruments,
        "institutions": [{"id": k, "name": v} for k, v in sorted(institutions.items())],
    }
    if with_categories:
        tree = services.categories.tree(
            actor, locale, include_archived=True, today=services.today()
        )
        out["categories"] = [_category(c) for c in tree if not c.archived]
        # only to name the one a row already has: never offered
        out["archived_categories"] = [_category(c) for c in tree if c.archived]
    return out
