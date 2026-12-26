"""The import preview as the page reads it: internal matches with their sides (SPEC 6.6.3).

`ImportPreview` carries proposals as bare keys; the page needs each side (date, account, amount,
description). `Importer.match_rows` describes both sides of every pair (rows of the file with
their own account, type and category; stored movements from the database); here only its shape
for the page. Nothing here is logged. Only an administrator reaches it (the routes are level A).
"""

from __future__ import annotations

import dataclasses
from typing import Any

from app.api.routes.group_view import preview_groups
from app.api.services import Services
from app.core.types import Actor
from app.imports.matching import MatchKey, MatchSideRef
from app.imports.types import ImportPreview


def _ref_dict(side: MatchSideRef) -> int | dict[str, int]:
    return side if isinstance(side, int) else {"sheet": side.sheet, "row": side.row}


def _key_dict(key: MatchKey) -> dict[str, Any]:
    return {"kind": key.kind, "first": _ref_dict(key.first), "second": _ref_dict(key.second)}


def _side(view: Any) -> dict[str, Any]:
    ref = view.ref
    return {
        "movement_id": view.movement_id,
        "ref": None if ref is None else {"sheet": ref.sheet, "row": ref.row},
        "account_id": view.account_id,
        "trade_date": view.trade_date,
        "type": view.type,
        "amount": view.amount,
        "currency": view.currency,
        "description": view.description,
        "instrument_id": view.instrument_id,
        "category_id": view.category_id,
        "units": getattr(view, "units", None),
    }


def _entry(row: Any, decision: str | None) -> dict[str, Any]:
    key: MatchKey = row.key
    return {
        "key_text": key.format(),
        "kind": key.kind,
        "key": _key_dict(key),
        "action": row.action,
        "days": row.days,
        "decision": decision,
        "first": _side(row.first),
        "second": _side(row.second),
    }


def preview_view(services: Services, actor: Actor, preview: ImportPreview) -> dict[str, Any]:
    """The preview as a dict whose match fields are page-ready (`key_text`, `key`, `decision`,
    `first`, `second`); the other fields are the dataclass's own."""
    data = {f.name: getattr(preview, f.name) for f in dataclasses.fields(preview)}
    data["match_decisions"] = {k.format(): v for k, v in preview.match_decisions.items()}
    data["match_truncated"] = bool(preview.match_truncated)
    data["edits"] = None if preview.edits is None else preview.edits.model_dump()
    hint = preview.profile_hint
    data["profile_hint"] = None if hint is None else {"code": hint[0], "field": hint[1] or None}
    # the securities groups are only given described (``group_rows``), never as bare proposals
    found = [
        data.pop(name)
        for name in ("group_proposals", "group_ambiguous", "group_accepted", "group_dismissed")
    ]
    has_groups = any(found)
    data["group_rows"] = (
        preview_groups(services.importer.group_rows(preview.batch_id, actor))
        if has_groups
        else {"proposals": [], "ambiguous": [], "accepted": [], "dismissed": []}
    )
    data["internal_matches"] = []
    data["ambiguous_matches"] = []
    if not (preview.internal_matches or preview.ambiguous_matches or preview.decided_matches):
        return data
    rows = services.importer.match_rows(preview.batch_id, actor)
    internal = [_entry(r, None) for r in rows.proposals]
    internal += [_entry(r, "accept") for r in rows.accepted]
    internal += [_entry(r, "dismiss") for r in rows.dismissed]
    data["internal_matches"] = internal
    by_key = {e["key_text"]: e for g in rows.ambiguous for e in (_entry(r, None) for r in g)}
    data["ambiguous_matches"] = [
        {
            "ref": _ref_dict(leg.ref),
            "candidates": [
                by_key[c.key.format()] for c in leg.candidates if c.key.format() in by_key
            ],
        }
        for leg in preview.ambiguous_matches
    ]
    return data
