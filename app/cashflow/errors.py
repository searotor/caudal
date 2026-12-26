"""Base error of the categories and cash-flow services (closed ``code``, never a text)."""

from __future__ import annotations


class CashflowDomainError(Exception):
    """A refused action of ``app.cashflow``. ``code`` is a stable ``E_*`` code; the message is
    the code (optionally with a field name), never an amount, description or rule value."""

    def __init__(self, code: str, detail: str | None = None) -> None:
        super().__init__(code if detail is None else f"{code}: {detail}")
        self.code = code
        self.detail: str | dict[str, int] | None = detail


class SimilarCategoryError(CashflowDomainError):
    """``E_CATEGORY_SIMILAR`` with the id of the category that already has almost that name."""

    def __init__(self, category_id: int) -> None:
        super().__init__("E_CATEGORY_SIMILAR")
        self.detail = {"category_id": category_id}
