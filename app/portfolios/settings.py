"""The settings of the portfolios (SPEC 16.4.1), typed and with their defaults."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.types import Money, Pct
from app.db import models as m

KEYS: Final = (
    "tax_estimate_pct",
    "tax_common_regime",
    "repurchase_months_listed",
    "repurchase_months_unlisted",
    "prior_losses",
    "deposit_guarantee_limit",
    "concentration_limit_pct",
    "default_country",
)


@dataclass(frozen=True)
class PortfolioSettings:
    tax_estimate_pct: Pct | None = None  # None: no estimate of the tax anywhere
    tax_common_regime: bool | None = None  # None: not answered
    repurchase_months_listed: int = 2
    repurchase_months_unlisted: int = 12
    # holder -> year -> what is left of its losses (a loss is only used by who had it)
    prior_losses: dict[int, dict[int, Money]] = field(default_factory=dict)
    deposit_guarantee_limit: Money = Decimal(100_000)
    concentration_limit_pct: Pct | None = None
    country: str | None = None


def _number(value: Any) -> Decimal | None:
    return None if value in (None, "") else Decimal(str(value))


def portfolio_settings(session: Session) -> PortfolioSettings:
    rows = session.execute(select(m.Setting.key, m.Setting.value).where(m.Setting.key.in_(KEYS)))
    found: dict[str, Any] = {key: json.loads(value) for key, value in rows}
    default = PortfolioSettings()
    limit = _number(found.get("deposit_guarantee_limit"))
    return PortfolioSettings(
        tax_estimate_pct=_number(found.get("tax_estimate_pct")),
        tax_common_regime=found.get("tax_common_regime"),
        repurchase_months_listed=found.get(
            "repurchase_months_listed", default.repurchase_months_listed
        ),
        repurchase_months_unlisted=found.get(
            "repurchase_months_unlisted", default.repurchase_months_unlisted
        ),
        prior_losses={
            int(holder): {int(year): Decimal(str(value)) for year, value in years.items()}
            for holder, years in (found.get("prior_losses") or {}).items()
        },
        deposit_guarantee_limit=default.deposit_guarantee_limit if limit is None else limit,
        concentration_limit_pct=_number(found.get("concentration_limit_pct")),
        country=found.get("default_country") or None,
    )
