"""The state of the prices of an instrument, for the Portfolio list and the notices (SPEC 7.5)."""

from __future__ import annotations

from collections.abc import Collection, Iterable
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.calc.numeric import business_days_between
from app.db import models as m
from app.db.models import Pricing
from app.prices import settings as cfg

PRICE_STATES = ("none", "off", "pending", "failing", "late", "ok", "manual")


def is_late(newest: date | None, today: date, stale_days: int) -> bool:
    """The same rule as the flag of an old price in the valuation (SPEC 5.3)."""
    return newest is not None and business_days_between(newest, today) > stale_days


def price_state(
    pricing: Pricing,
    sources: Iterable[m.InstrumentPriceSource],
    *,
    providers: Collection[str] | None = None,
    late: bool = False,
) -> str:
    """Where the prices of an instrument come from.

    ``manual``: prices are entered or imported by hand. ``none``: automatic, but no enabled
    source. ``off``: the provider of every enabled and confirmed source is disabled (``providers``
    are the enabled ones; None: not looked at). ``ok``: one of the others answered at its last
    request; ``late`` if it did but its newest price is old. ``failing``: they all failed at their
    last request. ``pending``: anything else (a source not confirmed yet, or never asked)."""
    if pricing == Pricing.MANUAL:
        return "manual"
    enabled = [s for s in sources if s.enabled]
    if not enabled:
        return "none"
    usable = [s for s in enabled if s.confirmed_at is not None]
    asked = [s for s in usable if providers is None or s.provider in providers]
    if usable and not asked:
        return "off"
    if any(s.consecutive_failures == 0 and s.last_ok_on is not None for s in asked):
        return "late" if late else "ok"
    if asked and all(s.consecutive_failures > 0 for s in asked):
        return "failing"
    return "pending"


def failing_instruments(session: Session) -> list[int]:
    """The instrument of each source that failed at its last request, once per source. Those of a
    disabled provider are not asked, so they are left to `without_provider`."""
    return list(
        session.scalars(
            select(m.InstrumentPriceSource.instrument_id).where(
                m.InstrumentPriceSource.enabled.is_(True),
                m.InstrumentPriceSource.consecutive_failures > 0,
                m.InstrumentPriceSource.provider.in_(sorted(cfg.enabled_providers(session))),
            )
        )
    )


def without_provider(session: Session, held: Collection[int]) -> list[int]:
    """The instruments of ``held`` whose prices nobody downloads: their providers are disabled."""
    providers = cfg.enabled_providers(session)
    sources: dict[int, list[m.InstrumentPriceSource]] = {}
    for source in session.scalars(select(m.InstrumentPriceSource)):
        if source.instrument_id in held:
            sources.setdefault(source.instrument_id, []).append(source)
    if not sources:
        return []
    rows = session.scalars(
        select(m.Instrument).where(
            m.Instrument.id.in_(sorted(sources)), m.Instrument.archived_at.is_(None)
        )
    )
    return [
        i.id for i in rows if price_state(i.pricing, sources[i.id], providers=providers) == "off"
    ]
