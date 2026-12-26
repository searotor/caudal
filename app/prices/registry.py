"""Static registry of providers (SPEC 7.2, THREAT_MODEL PRE-E2).

Adding a provider is a reviewed code change: no dynamic imports, entry points or files in /data.
"""

from __future__ import annotations

from collections.abc import Mapping

from app.prices.indices.registry import INDEX_PROVIDERS
from app.prices.providers.ecb import EcbProvider
from app.prices.providers.eodhd import EodhdProvider
from app.prices.providers.yahoo import YahooProvider
from app.prices.types import FxProvider, PriceProvider

PROVIDERS: tuple[type[PriceProvider], ...] = (EodhdProvider, YahooProvider)
FX_PROVIDERS: tuple[type[FxProvider], ...] = (EcbProvider,)

PROVIDER_IDS: frozenset[str] = frozenset(p.id for p in PROVIDERS) | frozenset(
    p.id for p in FX_PROVIDERS
)
# House price index sources (SPEC 7.6): switched on and off like the others, off by default.
INDEX_PROVIDER_IDS: frozenset[str] = frozenset(p.id for p in INDEX_PROVIDERS)
DEFAULT_ENABLED: tuple[str, ...] = ("ecb",)


def price_provider(provider_id: str) -> type[PriceProvider]:
    for cls in PROVIDERS:
        if cls.id == provider_id:
            return cls
    raise KeyError(provider_id)


def allowed_hosts() -> Mapping[str, frozenset[str]]:
    hosts: dict[str, frozenset[str]] = {p.id: p.hosts for p in PROVIDERS}
    hosts.update({p.id: p.hosts for p in FX_PROVIDERS})
    hosts.update({p.id: p.hosts for p in INDEX_PROVIDERS})
    return hosts
