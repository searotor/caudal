"""COM-S1 (1.0.0rc6): when a catalog profile's ``match`` is specific enough. Invented headers."""

from __future__ import annotations

import pytest

from app.imports.matching import match_is_specific
from app.imports.profile import ImportProfile
from tests.imports import catalog_fixtures as fx

HEADERS = '["Zorbland ref", "Quuxmove date", "Blargo amount"]'


def _profile(headers: str, header: str = "{row: 1}") -> ImportProfile:
    text = fx.PROFILE_A.replace(HEADERS, headers).replace(
        "table: {header: {row: 1}", f"table: {{header: {header}"
    )
    return ImportProfile.from_yaml(text)


FIND = "{find: {contains_all: [Date], within_rows: 20}}"


@pytest.mark.parametrize(
    ("headers", "header", "specific"),
    [
        # three distinct non generic headers, at any position (unchanged rule)
        (HEADERS, FIND, True),
        # two headers, one of them non generic
        ('["Date", "Blargo amount"]', FIND, True),
        # a single header, however unusual, is not enough
        ('["Blargo amount"]', "{row: 1}", False),
        # only generic headers found anywhere in the sheet
        ('["Date", "Amount", "Concept", "Balance"]', FIND, False),
        # only generic headers, but four of them at a fixed row
        ('["Date", "Amount", "Concept", "Balance"]', "{row: 9}", True),
        # three generic headers at a fixed row are still too common
        ('["Date", "Amount", "Concept"]', "{row: 9}", False),
        # repeated or blank headers do not count twice
        ('["Date", "date", "DATE", "Amount"]', "{row: 9}", False),
        # common variants are generic too
        ('["Fecha", "Fecha contable"]', FIND, False),
        ('["Fecha", "Importe (EUR)"]', FIND, False),
        ('["Booking date", "Posted date", "Saldo disponible"]', FIND, False),
    ],
)
def test_specificity(headers: str, header: str, specific: bool) -> None:
    assert match_is_specific(_profile(headers, header)) is specific
