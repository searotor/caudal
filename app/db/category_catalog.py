"""Initial income and expense categories and their es/en names (SPEC 4.2, 5.10).

The set is created by migration 0005 (which carries its own frozen copy of the keys; a test
checks both agree). Names are looked up here by `system_key` while the category has no name of
its own. The names are in the gettext catalogs of `app/i18n` (phase 5); a test proves no key is
untranslated.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Literal

from app.i18n import N_c, translate_context

CatalogLocale = Literal["es", "en"]
CATALOG_LOCALES: Final[tuple[CatalogLocale, ...]] = ("es", "en")


@dataclass(frozen=True, slots=True)
class SeedCategory:
    system_key: str
    kind: Literal["income", "expense", "internal"]
    parent_key: str | None
    sort_order: int


# Display order = position in this tuple (sort_order). The names live in the gettext catalogs
# (`app/i18n/locale`), under the context "category" and the key as msgid (SPEC 13, phase 5, 9-5c).
_KEYS: Final[tuple[str, ...]] = (
    N_c("category", "income.salary"),
    N_c("category", "income.self_employment"),
    N_c("category", "income.pension_benefits"),
    N_c("category", "income.interest"),
    N_c("category", "income.refunds"),
    N_c("category", "income.other"),
    N_c("category", "expense.housing"),
    N_c("category", "expense.housing.rent_mortgage"),
    N_c("category", "expense.housing.utilities"),
    N_c("category", "expense.housing.community_fees"),
    N_c("category", "expense.housing.maintenance"),
    N_c("category", "expense.food"),
    N_c("category", "expense.food.groceries"),
    N_c("category", "expense.food.restaurants"),
    N_c("category", "expense.transport"),
    N_c("category", "expense.transport.fuel"),
    N_c("category", "expense.transport.public_transport"),
    N_c("category", "expense.transport.vehicle"),
    N_c("category", "expense.health"),
    N_c("category", "expense.education"),
    N_c("category", "expense.leisure"),
    N_c("category", "expense.leisure.subscriptions"),
    N_c("category", "expense.leisure.travel"),
    N_c("category", "expense.shopping"),
    N_c("category", "expense.insurance"),
    N_c("category", "expense.taxes"),
    N_c("category", "expense.bank_fees"),
    N_c("category", "expense.gifts_donations"),
    N_c("category", "expense.other"),
    N_c("category", "internal.own_assets"),
    # Migration 0011 (phase 8c): appended so that the earlier sort orders do not move.
    N_c("category", "expense.loan_interest"),
    # Migration 0023 (1.1), appended for the same reason.
    N_c("category", "expense.taxes.taxes"),
    N_c("category", "expense.taxes.admin_fees"),
    N_c("category", "expense.insurance.home"),
    N_c("category", "expense.insurance.vehicle"),
    N_c("category", "expense.insurance.health"),
    N_c("category", "expense.insurance.life"),
    N_c("category", "expense.insurance.other"),
)  # fmt: skip


def _build() -> tuple[SeedCategory, ...]:
    out: list[SeedCategory] = []
    for order, key in enumerate(_KEYS):
        kind = key.split(".", 1)[0]
        if kind not in ("income", "expense", "internal"):  # pragma: no cover - guards edits
            raise ValueError("unknown category kind")
        parent = key.rsplit(".", 1)[0] if key.count(".") == 2 else None
        out.append(SeedCategory(key, kind, parent, order))  # type: ignore[arg-type]
    return tuple(out)


SEED_CATEGORIES: Final[tuple[SeedCategory, ...]] = _build()


# Caudal looks these up by key: the net interest of deposits, withholdings, the interest and fees
# of loans, and money moved between own accounts, loans or assets. They cannot be archived
# (a test checks that every key used by the code is here).
KEYS_IN_USE: Final[frozenset[str]] = frozenset(
    {
        "income.interest",
        "expense.taxes",
        "expense.bank_fees",
        "expense.loan_interest",
        "internal.own_assets",
    }
)

FULL_NAME_SEPARATOR: Final = " \u203a "  # single right-pointing angle quotation mark


def category_full_name(name: str, parent_name: str | None) -> str:
    """«Housing › Other»: the one way a category is written wherever it is chosen or named out
    of its tree, because subcategories of different categories may have the same name."""
    return name if parent_name is None else f"{parent_name}{FULL_NAME_SEPARATOR}{name}"


def seed_names(system_key: str | None) -> frozenset[str]:
    """The catalog names of a seeded category in every language (none for an own category)."""
    if system_key is None or system_key not in _KEYS:
        return frozenset()
    return frozenset(seed_name(system_key, loc) for loc in CATALOG_LOCALES)


def seed_name(system_key: str, locale: CatalogLocale) -> str:
    """The catalog name of a seeded category; `KeyError` for an unknown key."""
    if system_key not in _KEYS:
        raise KeyError(system_key)
    return translate_context("category", system_key, locale)


def category_display_name(system_key: str | None, name: str | None, locale: CatalogLocale) -> str:
    """Own name if the category has one (a renamed seed), else the translation of its key."""
    if name is not None:
        return name
    if system_key is None:
        raise ValueError("a category needs a name or a system key")
    try:
        return seed_name(system_key, locale)
    except KeyError:
        return system_key
