"""Interface translations (gettext; SPEC 12, phase 5): Spanish and English from version 1.

The catalogs are plain ``.po`` files under ``app/i18n/locale`` (the only versioned form); they
are compiled in memory when first used, so no ``.mo`` file has to be built or shipped.
"""

from app.i18n.catalog import (
    DEFAULT_LOCALE,
    N_,
    SUPPORTED_LOCALES,
    Locale,
    N_c,
    negotiate_locale,
    translate,
    translate_context,
    translations,
)

__all__ = [
    "DEFAULT_LOCALE",
    "N_",
    "SUPPORTED_LOCALES",
    "Locale",
    "N_c",
    "negotiate_locale",
    "translate",
    "translate_context",
    "translations",
]
