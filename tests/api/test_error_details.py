"""Only the listed domain exceptions put `detail`, `links` or `errors` in an answer."""

from __future__ import annotations

from app.api.errors import domain_error
from app.wealth.errors import IndexCsvError


class _Other(Exception):
    code = "E_VALIDATION"
    detail = ["secret"]
    links = ["secret"]
    errors = ["secret"]


def test_details_are_limited_to_the_allow_list() -> None:
    other = domain_error(_Other())
    assert other is not None
    assert not {"detail", "links", "errors"} & set(other.extra)
    listed = domain_error(IndexCsvError([(2, "E_CSV_COLUMNS")]))
    assert listed is not None
    assert "errors" in listed.extra
