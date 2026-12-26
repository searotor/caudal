"""Closed error codes of the wealth services (SPEC 8.4 quater)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence


class WealthError(ValueError):
    """A refused request. `code` is a closed ``E_*`` code; `detail` carries only ids, sequence
    numbers, dates and enumerations (never amounts or names)."""

    def __init__(self, code: str, *, field: str | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.field = field


class LinkConflictError(WealthError):
    """E_LOAN_LINK_CONFLICT: the applied links that would have to be undone first."""

    def __init__(self, links: Sequence[Mapping[str, int | str]]) -> None:
        super().__init__("E_LOAN_LINK_CONFLICT")
        self.links = [dict(x) for x in links]


class IndexCsvError(WealthError):
    """E_INDEX_CSV: nothing was written; up to 20 `{row, code}` without values."""

    def __init__(self, errors: Sequence[tuple[int, str]]) -> None:
        super().__init__("E_INDEX_CSV")
        self.errors = [{"row": row, "code": code} for row, code in errors]
