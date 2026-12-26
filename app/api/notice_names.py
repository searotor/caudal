"""What each notice of the home page is about: names that link to where it is solved.

The counts and flags of ``warnings`` say that something happens; this says to what. Only the
first few names go to the page, with how many more there are. Viewers and administrators only:
a guest has a page of its own without data.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.calc.flags import Flag
from app.core.calc.model import Holding
from app.db import models as m

SHOWN = 3

_INSTRUMENT = "/instruments/{id}"


def _entry(names: Mapping[int, str], path: str) -> dict[str, Any]:
    ordered = sorted(names.items(), key=lambda pair: (pair[1].casefold(), pair[0]))
    return {
        "items": [{"name": name, "path": path.format(id=key)} for key, name in ordered[:SHOWN]],
        "more": max(0, len(ordered) - SHOWN),
    }


def _named(session: Session, model: Any, ids: Iterable[int]) -> dict[int, str]:
    wanted = sorted(set(ids))
    if not wanted:
        return {}
    rows = session.execute(select(model.id, model.name).where(model.id.in_(wanted)))
    return {int(key): str(name) for key, name in rows}


def notice_names(
    session: Session, holdings: Iterable[Holding], wealth: Mapping[str, list[int]]
) -> dict[str, dict[str, Any]]:
    """``wealth`` holds the ids that ``NetWorthService.summary`` found, by notice."""
    held = [h for h in holdings if h.instrument_id is not None]
    instruments: dict[str, list[int | None]] = {
        "stale_prices": [h.instrument_id for h in held if h.flags & Flag.STALE_PRICE],
        "unpriced": [h.instrument_id for h in held if h.flags & Flag.UNPRICED],
        "prices_in_review": list(
            session.scalars(
                select(m.Price.instrument_id).where(m.Price.needs_review.is_(True)).distinct()
            )
        ),
        "failing_sources": list(
            session.scalars(
                select(m.InstrumentPriceSource.instrument_id)
                .where(
                    m.InstrumentPriceSource.enabled.is_(True),
                    m.InstrumentPriceSource.consecutive_failures > 0,
                )
                .distinct()
            )
        ),
    }
    found = {
        code: _entry(_named(session, m.Instrument, (i for i in ids if i is not None)), _INSTRUMENT)
        for code, ids in instruments.items()
    }
    series = session.scalars(
        select(m.ValueIndex.series_id).where(m.ValueIndex.needs_review.is_(True)).distinct()
    )
    found["index_points_in_review"] = _entry(
        _named(session, m.ValueSeries, series), "/indices/{id}"
    )
    for code in ("loan_review_soon", "loan_review_missing"):
        found[code] = _entry(_named(session, m.Loan, wealth.get(code, ())), "/loans/{id}#tab-rates")
    found["asset_debt_over_value"] = _entry(
        _named(session, m.Asset, wealth.get("asset_debt_over_value", ())), "/assets/{id}"
    )
    return {code: entry for code, entry in found.items() if entry["items"]}
