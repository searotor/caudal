"""Static registry of index sources (SPEC 7.6, THREAT_MODEL PRE-E2): adding one is a reviewed
code change; nothing is loaded dynamically."""

from __future__ import annotations

from app.prices.indices import IndexProvider
from app.prices.indices.eurostat import EurostatHpiProvider
from app.prices.indices.fhfa import FhfaHpiProvider
from app.prices.indices.ine import IneHpiProvider

INDEX_PROVIDERS: tuple[type[IndexProvider], ...] = (
    IneHpiProvider,
    EurostatHpiProvider,
    FhfaHpiProvider,
)


def index_provider_for_source(source: str) -> type[IndexProvider]:
    for cls in INDEX_PROVIDERS:
        if cls.source == source:
            return cls
    raise KeyError(source)
