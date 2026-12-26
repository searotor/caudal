"""Securities groups as the pages read them (SPEC 6.8), for the preview and the screen.

Only an administrator or a viewer reaches them (the routes set the level). Nothing is logged.
"""

from __future__ import annotations

from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any

from app.api.errors import ApiError
from app.imports.group_preview import GroupPreviewRows, GroupView
from app.imports.group_screen import AmbiguousGroup, GroupRow
from app.imports.group_store import GroupLegView
from app.imports.matching import MatchSideRef
from app.imports.transfer_groups import GroupKey, parse_group_key
from app.imports.types import ImportError_, SourceRef


def group_key(text: str) -> GroupKey:
    """A serialized ``GroupKey`` (6.8.12): anything else is 400 ``E_BODY_INVALID``, no echo."""
    try:
        return parse_group_key(text)
    except ImportError_:
        raise ApiError(400, "E_BODY_INVALID") from None


def ref_text(ref: MatchSideRef) -> str:
    return str(ref) if isinstance(ref, int) else f"s{ref.sheet}r{ref.row}"


def parse_ref(text: str) -> MatchSideRef:
    """A movement id or ``s<sheet>r<row>``, the references of a ``GroupKey``."""
    # any other side makes the key valid only if `text` is a reference
    key = group_key(f"one_to_many:{text}:{'1' if text != '1' else '2'}")
    ref = key.single
    return ref if isinstance(ref, int) else SourceRef(ref.sheet, ref.row, None)


def leg_json(leg: GroupLegView) -> dict[str, Any]:
    ref = leg.ref
    side: MatchSideRef | None = ref if ref is not None else leg.movement_id
    return {
        "ref_text": None if side is None else ref_text(side),
        "movement_id": leg.movement_id,
        "ref": None if ref is None else {"sheet": ref.sheet, "row": ref.row},
        "account_id": leg.account_id,
        "instrument_id": leg.instrument_id,
        "instrument_label": leg.instrument_label,
        "trade_date": leg.trade_date,
        "type": leg.type,
        "units": leg.units,
        "value": leg.value,
        "value_source": leg.value_source,
        "currency": leg.currency,
        "description": leg.description,
    }


def group_json(row: GroupRow) -> dict[str, Any]:
    total = sum(row.weights, Decimal(0))
    many = []
    for leg, weight in zip(row.many, row.weights, strict=True):
        share = (weight * 100 / total).quantize(Decimal("0.01"), ROUND_HALF_EVEN)
        many.append({**leg_json(leg), "weight": weight, "weight_pct": share})
    return {
        "key_text": None if row.key is None else row.key.format(),
        "shape": row.shape,
        "quality": row.quality,
        "doubtful": row.doubtful,
        "by_row_order": row.by_row_order,
        "compare_currency": row.compare_currency or row.single.currency,
        "residual": row.residual,
        "residual_pct": row.residual_pct,
        "days": row.days,
        "total": total if row.weights else None,
        "signature": row.signature,
        "match_id": row.match_id,
        "created_at": row.created_at,
        "origin": row.origin,
        "single": leg_json(row.single),
        "many": many,
    }


def ambiguous_json(entry: AmbiguousGroup) -> dict[str, Any]:
    return {
        "single": leg_json(entry.single),
        "options": [group_json(x) for x in entry.options],
        "limited": entry.limited,
    }


def _preview_row(view: GroupView) -> GroupRow:
    g = view.group
    return GroupRow(
        shape=g.key.shape,
        quality=g.quality,
        doubtful=g.doubtful,
        by_row_order=g.by_row_order,
        single=view.single,
        many=view.many,
        weights=g.weights,
        compare_currency=g.compare_currency,
        residual=g.residual,
        residual_pct=g.residual_pct,
        days=g.days,
        key=g.key,
    )


def preview_groups(rows: GroupPreviewRows) -> dict[str, Any]:
    """The four group lists of an import preview (``group_rows``)."""
    return {
        "proposals": [group_json(_preview_row(x)) for x in rows.proposals],
        "ambiguous": [
            {
                "single": leg_json(a.single),
                "options": [group_json(_preview_row(x)) for x in a.options],
                "limited": a.limited,
            }
            for a in rows.ambiguous
        ],
        "accepted": [group_json(_preview_row(x)) for x in rows.accepted],
        "dismissed": [group_json(_preview_row(x)) for x in rows.dismissed],
    }
