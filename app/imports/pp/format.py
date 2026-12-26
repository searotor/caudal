"""Format facts of Portfolio Performance files (SPEC 6.1), verified against the pinned release.

Pinned release: Portfolio Performance 0.91.0 (tag ``0.91.0``, published 2026-12-06), whose
``Client.CURRENT_VERSION`` is 70. Source files checked (``name.abuchen.portfolio/src/name/abuchen/
portfolio/``): ``model/Client.java`` (``CURRENT_VERSION``), ``model/ClientFactory.java``
(``upgradeModel``, ``xstreamFactory``, ``getFlags``), ``model/Transaction.java``,
``model/AccountTransaction.java``, ``model/PortfolioTransaction.java``, ``model/*Entry.java`` and
``util/XStream*Converter.java``. Details in SPEC 6.1 and docs/DECISIONS.md.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

PINNED_RELEASE: Final = "0.91.0"
PP_VERSION_MAX: Final = 70  # Client.CURRENT_VERSION of the pinned release
# First format version accepted. Version 55's upgrade (``fixGrossValueUnits``) rewrote the
# GROSS_VALUE units, and every file written by a release that has all the transaction types
# used here and the 10^8 factors (>= 49) is accepted from 56 on. Older files are upgraded by
# opening and saving them with Portfolio Performance.
PP_VERSION_MIN: Final = 56

MAX_UPLOAD_BYTES: Final = 50 * 2**20  # SPEC 6.1: POST /import/pp/upload has its own limit
MAX_XML_ELEMENTS: Final = 2_000_000
MAX_XML_DEPTH: Final = 64
MAX_REF_DEPTH: Final = 64
MAX_REF_SEGMENTS: Final = 128


@dataclass(frozen=True, slots=True)
class Factors:
    """Integer scale of the stored values: ``stored = real * factor``."""

    amount: int  # money, in cents (``Values.Amount`` / ``Values.Money``): always 10^2
    shares: int  # ``Values.Share``
    quotes: int  # ``Values.Quote``


# (first version, shares factor, quotes factor). ClientFactory.upgradeModel: case 25 added the 6th
# share decimal, case 28 the 4th quote decimal (case 29) and case 48 two more quote decimals and
# two more share decimals; so files of version >= 49 use 10^8 for both.
_BANDS: Final[tuple[tuple[int, int, int], ...]] = (
    (49, 10**8, 10**8),
    (29, 10**6, 10**4),
    (26, 10**6, 10**2),
    (1, 10**5, 10**2),
)


def factors_for(version: int) -> Factors:
    """The factors of a file of the given ``<version>`` (any positive version)."""
    if version < 1:
        raise ValueError("version")
    for first, shares, quotes in _BANDS:
        if version >= first:
            return Factors(amount=100, shares=shares, quotes=quotes)
    raise AssertionError("unreachable")  # pragma: no cover


def is_supported(version: int) -> bool:
    return PP_VERSION_MIN <= version <= PP_VERSION_MAX
