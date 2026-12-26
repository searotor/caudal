"""Categories, categorization rules and bulk application (SPEC 5.10, 8.4 bis; phase 4b).

``Categories`` is the service behind the ``/categories*`` and ``/movements/.../category`` routes of
phase 5 (the HTTP layer only maps its closed codes to statuses):

* the category tree (two levels at most, the same kind as the parent, one own name per parent);
  the initial categories (``system_key``) keep their parent and kind, can be archived (except
  those Caudal itself uses, ``KEYS_IN_USE``) and reordered, but never moved or deleted; an own
  category is deleted only while nothing uses it (movements, rules, planned items or
  subcategories): otherwise it is archived;
* rules (literal ``equals`` / ``starts_with`` / ``contains``, value normalized and <= 100
  characters, at most 500 per installation, priority 1..100 000, account and sign filters);
* manual assignment of a category to categorizable movements (``manual`` source, batches of at
  most 500 ids) and its release to the rules;
* the proposal of a rule from a movement;
* bulk application of the rules: ``bulk_preview`` counts what would change, by category, and
  ``bulk_confirm`` applies exactly that (a fingerprint of the changes binds both), as one job at a
  time with a time budget of 60 s, auditing counts only (``category.bulk_apply``).

Roles (SPEC 9.1): ``guest`` gets ``PermissionError("E_FORBIDDEN")`` from every method (the HTTP
layer answers the generic 403); ``viewer`` reads (descriptions and counterparties included);
only ``admin`` writes. Errors are ``CategoryError`` with a closed ``code`` and never carry a
description, counterparty, category name or rule value (THREAT_MODEL LCE-I4, INC-I1); neither do
logs or ``audit_log`` rows (ids, column names and counts only).
"""

from __future__ import annotations

import hashlib
import logging
import threading
import time
import unicodedata
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from enum import Enum
from typing import Any, Final, Literal

from sqlalchemy import ColumnElement, and_, delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import InstrumentedAttribute, Session, sessionmaker

from app.cashflow.errors import CashflowDomainError, SimilarCategoryError
from app.cashflow.similar_names import is_generic, similar_names
from app.core.categorize import (
    CATEGORIZABLE_TYPES,
    MAX_RULE_VALUE_CHARS,
    MAX_RULES,
    PRIORITY_MAX,
    CategorizableRow,
    CategorizeError,
    CategoryChange,
    CategoryRuleSpec,
    RuleMatcher,
    RuleTarget,
    apply_rules,
    changes_by_category,
    general_rule_text,
    normalize_rule_value,
)
from app.core.roles import E_FORBIDDEN as E_FORBIDDEN
from app.core.roles import require_admin, require_viewer
from app.core.textnorm import normalize_text
from app.core.types import Actor, CategoryKind
from app.db import models as m
from app.db.audit import AuditAction, acting_as, write_audit
from app.db.category_catalog import (
    CATALOG_LOCALES,
    KEYS_IN_USE,
    CatalogLocale,
    category_display_name,
    category_full_name,
    seed_names,
)
from app.db.repository import SqlLedgerRepository, uncategorized_condition
from app.imports.personal import iban_spans
from app.logging import log_event

_log = logging.getLogger("caudal.categories")

MAX_CATEGORIES: Final = 500
MAX_NAME_CHARS: Final = 60
_MAX_RAW_NAME_CHARS: Final = 240  # a name longer than this is refused before normalizing it
MAX_BATCH_IDS: Final = 500  # movements per manual assignment (SPEC 8.6)
BULK_TIME_BUDGET_SECONDS: Final = 60.0
_CHUNK: Final = 1000
_CHECK_EVERY: Final = 500  # rows between two looks at the clock
PRIORITY_STEP: Final = 10
_MIN_DATE: Final = date(1900, 1, 1)

# Error codes (closed list); the HTTP mapping of phase 5 is 404 for *_NOT_FOUND, 409 for
# conflicts and 400 for the rest.
E_CATEGORY_NOT_FOUND: Final = "E_CATEGORY_NOT_FOUND"
E_CATEGORY_NAME: Final = "E_CATEGORY_NAME"
E_CATEGORY_NAME_EXISTS: Final = "E_CATEGORY_NAME_EXISTS"
E_CATEGORY_KIND: Final = "E_CATEGORY_KIND"
E_CATEGORY_DEPTH: Final = "E_CATEGORY_DEPTH"
E_CATEGORY_SYSTEM: Final = "E_CATEGORY_SYSTEM"
E_CATEGORY_ARCHIVED: Final = "E_CATEGORY_ARCHIVED"
E_CATEGORY_PARENT_ARCHIVED: Final = "E_CATEGORY_PARENT_ARCHIVED"
E_CATEGORY_HAS_RULES: Final = "E_CATEGORY_HAS_RULES"
E_CATEGORY_FACTORY_NAME: Final = "E_CATEGORY_FACTORY_NAME"  # of a renamed one: ask first
E_CATEGORY_IN_USE_BY_CAUDAL: Final = "E_CATEGORY_IN_USE_BY_CAUDAL"
E_CATEGORY_INITIAL: Final = "E_CATEGORY_INITIAL"  # an initial category is never deleted
E_CATEGORY_USED: Final = "E_CATEGORY_USED"
E_CATEGORIES_LIMIT: Final = "E_CATEGORIES_LIMIT"
E_RULE_NOT_FOUND: Final = "E_RULE_NOT_FOUND"
E_RULE_NO_TEXT: Final = "E_RULE_NO_TEXT"
E_RULE_REORDER: Final = "E_RULE_REORDER"
E_RULE_VALUE_PERSONAL: Final = "E_RULE_VALUE_PERSONAL"  # the value holds an IBAN
E_RULE_ZERO_AMOUNT: Final = "E_RULE_ZERO_AMOUNT"  # no sign to propose for an amount of 0
E_ACCOUNT_NOT_FOUND: Final = "E_ACCOUNT_NOT_FOUND"
E_MOVEMENT_NOT_FOUND: Final = "E_MOVEMENT_NOT_FOUND"
E_NOT_CATEGORIZABLE: Final = "E_NOT_CATEGORIZABLE"
E_BATCH_TOO_LARGE: Final = "E_BATCH_TOO_LARGE"
E_BATCH_EMPTY: Final = "E_BATCH_EMPTY"
E_BULK_BUSY: Final = "E_BULK_BUSY"
E_BULK_TIMEOUT: Final = "E_BULK_TIMEOUT"
E_BULK_STALE: Final = "E_BULK_STALE"
E_BULK_RANGE: Final = "E_BULK_RANGE"

RuleSource = Literal["manual", "rule"]


class _Unset(Enum):
    UNSET = 0


UNSET: Final = _Unset.UNSET  # "leave the parent as it is" (None means "make it first-level")


class CategoryError(CashflowDomainError):
    """A refused action; ``code`` is one of the ``E_*`` constants above (never a text)."""


# --------------------------------------------------------------------------- views


@dataclass(frozen=True, slots=True)
class CategoryView:
    """A category for the tree; ``name`` is the display name in the requested locale."""

    id: int
    parent_id: int | None
    kind: CategoryKind
    system_key: str | None
    name: str
    sort_order: int
    archived: bool
    full_name: str  # with its parent, «Housing › Other» (`category_full_name`)
    in_use_by_caudal: bool = False  # one of `KEYS_IN_USE`: cannot be archived
    factory_names: tuple[str, ...] = ()  # of a renamed initial category

    @property
    def seeded(self) -> bool:
        return self.system_key is not None


@dataclass(frozen=True, slots=True)
class CategoryUses:
    """What keeps a category from being deleted: counts, never ids or texts."""

    movements: int = 0
    rules: int = 0
    planned_items: int = 0
    subcategories: int = 0

    @property
    def total(self) -> int:
        return self.movements + self.rules + self.planned_items + self.subcategories


@dataclass(frozen=True, slots=True)
class RuleInput:
    """The values of a rule. ``value`` is raw text: the service normalizes it (IMPORT_PROFILES 2).

    ``priority=None`` puts the rule after the existing ones (last priority + 10).
    """

    field: Literal["description", "counterparty"]
    op: Literal["equals", "starts_with", "contains"]
    value: str
    category_id: int
    sign: Literal["any", "positive", "negative"] = "any"
    account_id: int | None = None
    priority: int | None = None
    active: bool = True


@dataclass(frozen=True, slots=True)
class RuleView:
    id: int
    priority: int
    field: str
    op: str
    value: str
    sign: str
    account_id: int | None
    category_id: int
    active: bool


@dataclass(frozen=True, slots=True)
class RuleProposal:
    """A rule proposed from a movement (the user picks the category and may shorten it)."""

    field: Literal["description", "counterparty"]
    op: Literal["equals", "starts_with", "contains"]  # "contains": «always do this» only
    value: str
    sign: Literal["positive", "negative"]
    account_id: int | None  # None: any account («always do this»)
    movement_id: int


@dataclass(frozen=True, slots=True)
class BulkOptions:
    """Bulk application: an optional inclusive date range and which movements to consider.

    ``only_uncategorized=True`` only fills movements without category («solo sin categoría»);
    ``False`` also re-evaluates those assigned by rules («también las asignadas por reglas»).
    Manual categories are never touched.
    """

    date_from: date | None = None
    date_to: date | None = None
    only_uncategorized: bool = True


@dataclass(frozen=True, slots=True)
class BulkPreview:
    options: BulkOptions
    scanned: int  # categorizable movements in range that are not manual
    changes: int  # movements that would change
    by_category: Mapping[int | None, int]  # new category (None = removed) -> movements
    fingerprint: str  # binds `bulk_confirm` to exactly these changes


@dataclass(frozen=True, slots=True)
class BulkResult:
    scanned: int
    changed: int
    by_category: Mapping[int | None, int]


# --------------------------------------------------------------------------- helpers


_bulk_lock = threading.Lock()  # one bulk job at a time per process (SPEC 5.10)


@contextmanager
def _single_job() -> Iterator[None]:
    if not _bulk_lock.acquire(blocking=False):
        raise CategoryError(E_BULK_BUSY)
    try:
        yield
    finally:
        _bulk_lock.release()


def _clean_name(raw: str) -> str:
    if not isinstance(raw, str) or len(raw) > _MAX_RAW_NAME_CHARS:
        raise CategoryError(E_CATEGORY_NAME)
    text = " ".join(unicodedata.normalize("NFC", raw).split())
    if not text or len(text) > MAX_NAME_CHARS:
        raise CategoryError(E_CATEGORY_NAME)
    if any(unicodedata.category(ch)[0] == "C" for ch in text):
        raise CategoryError(E_CATEGORY_NAME)
    return text


def _folded(text: str) -> str:
    return normalize_text(text)


def _view(c: m.Category, locale: CatalogLocale, parent: m.Category | None) -> CategoryView:
    name = category_display_name(c.system_key, c.name, locale)
    over = None if parent is None else category_display_name(parent.system_key, parent.name, locale)
    return CategoryView(
        id=c.id,
        parent_id=c.parent_id,
        kind=c.kind.value,
        system_key=c.system_key,
        name=name,
        sort_order=c.sort_order,
        archived=c.archived_at is not None,
        full_name=category_full_name(name, over),
        in_use_by_caudal=c.system_key in KEYS_IN_USE,
        factory_names=() if c.name is None else tuple(sorted(seed_names(c.system_key))),
    )


def _rule_view(r: m.CategoryRule) -> RuleView:
    return RuleView(
        r.id,
        r.priority,
        r.field.value,
        r.op.value,
        r.value,
        r.sign.value,
        r.account_id,
        r.category_id,
        r.active,
    )


def _check_locale(locale: str) -> CatalogLocale:
    if locale not in CATALOG_LOCALES:
        raise CategoryError("E_LOCALE")
    return locale


def pending_condition() -> ColumnElement[bool]:
    """A movement nobody has decided about: categorizable, no category and no source (a category
    removed by hand stays removed), and not a payment linked to a loan installment."""
    return and_(
        uncategorized_condition(),
        m.Movement.category_source.is_(None),
        m.Movement.id.not_in(
            select(m.LoanPaymentLink.movement_id).where(
                m.LoanPaymentLink.status == m.LoanLinkStatus.APPLIED
            )
        ),
    )


# --------------------------------------------------------------------------- service


class Categories:
    def __init__(
        self,
        factory: sessionmaker[Session],
        *,
        clock: Callable[[], float] = time.monotonic,
        time_budget: float = BULK_TIME_BUDGET_SECONDS,
    ) -> None:
        self._factory = factory
        self._repo = SqlLedgerRepository(factory)
        self._clock = clock
        self._budget = time_budget

    # ------------------------------------------------------------------ reading

    def tree(
        self, actor: Actor, locale: str = "es", *, include_archived: bool = False
    ) -> list[CategoryView]:
        """Depth-first: each first-level category followed by its children, by ``sort_order``."""
        require_viewer(actor)
        loc = _check_locale(locale)
        with self._factory() as session:
            rows = list(
                session.scalars(select(m.Category).order_by(m.Category.sort_order, m.Category.id))
            )
        by_id = {c.id: c for c in rows}
        views = [
            _view(c, loc, None if c.parent_id is None else by_id.get(c.parent_id))
            for c in rows
            if include_archived or c.archived_at is None
        ]
        children: dict[int | None, list[CategoryView]] = {}
        for v in views:
            children.setdefault(v.parent_id, []).append(v)
        out: list[CategoryView] = []
        for root in children.get(None, []):
            out.append(root)
            out.extend(children.get(root.id, []))
        return out

    def rules(self, actor: Actor) -> list[RuleView]:
        """Every rule, in evaluation order (priority, then id)."""
        require_viewer(actor)
        with self._factory() as session:
            stmt = select(m.CategoryRule).order_by(m.CategoryRule.priority, m.CategoryRule.id)
            return [_rule_view(r) for r in session.scalars(stmt)]

    # ------------------------------------------------------------------ categories (A)

    @staticmethod
    def _check_name(
        session: Session,
        parent_id: int | None,
        names: Iterable[str],
        *,
        exclude: int | None,
        allow_factory_name: bool,
    ) -> None:
        """No sibling has one of these names, own or translated (``E_CATEGORY_NAME_EXISTS``).
        The original name of a sibling that was renamed is most likely that same category under
        another name: ``E_CATEGORY_FACTORY_NAME``, unless the user insists."""
        wanted = {_folded(n) for n in names}
        factory = False
        stmt = select(m.Category).where(
            m.Category.parent_id.is_(None)
            if parent_id is None
            else m.Category.parent_id == parent_id
        )
        for sib in session.scalars(stmt):
            if sib.id == exclude:
                continue
            originals = {_folded(n) for n in seed_names(sib.system_key)}
            current = originals if sib.name is None else {_folded(sib.name)}
            if current & wanted:
                raise CategoryError(E_CATEGORY_NAME_EXISTS)
            factory = factory or bool(originals & wanted)
        if factory and not allow_factory_name:
            raise CategoryError(E_CATEGORY_FACTORY_NAME)

    @staticmethod
    def _check_similar(session: Session, parent_id: int | None, kind: str, name: str) -> None:
        """An active category of the same kind with almost this name is most likely the one the
        user wants: ``E_CATEGORY_SIMILAR``. A subcategory is compared with those of its own
        category; a first-level one, with all of them, except for names like «Other»."""
        stmt = (
            select(m.Category)
            .where(m.Category.kind == m.CategoryKindEnum(kind), m.Category.archived_at.is_(None))
            .order_by(m.Category.parent_id.is_not(None), m.Category.sort_order, m.Category.id)
        )
        for other in session.scalars(stmt):
            if other.parent_id != parent_id and (parent_id is not None or is_generic(name)):
                continue
            names = seed_names(other.system_key) if other.name is None else (other.name,)
            if any(similar_names(name, n) for n in names):
                raise SimilarCategoryError(other.id)

    @staticmethod
    def _fresh_id(session: Session) -> int:
        """An id no category had before. The table has no AUTOINCREMENT, so SQLite would give the
        id of a deleted category to the next one, and a page or an import preview opened before
        the deletion would then classify movements in a category nobody chose."""
        last = session.scalar(select(func.max(m.Category.id))) or 0
        deleted = session.scalar(
            select(func.max(m.AuditLog.object_id)).where(
                m.AuditLog.object_type == "category",
                m.AuditLog.action == AuditAction.CATEGORY_DELETE.value,
            )
        )
        return max(last, deleted or 0) + 1

    def create_category(
        self,
        name: str,
        actor: Actor,
        *,
        parent_id: int | None = None,
        kind: CategoryKind | None = None,
        allow_factory_name: bool = False,
        allow_similar: bool = False,
    ) -> int:
        """A new own category. With a parent it takes the parent's kind (``kind`` must agree or
        be None) and the parent must be a first-level, active category; without a parent,
        ``kind`` is required."""
        require_admin(actor)
        clean = _clean_name(name)
        with acting_as(actor), self._factory.begin() as session:
            total = session.scalar(select(func.count()).select_from(m.Category)) or 0
            if total >= MAX_CATEGORIES:
                raise CategoryError(E_CATEGORIES_LIMIT)
            if parent_id is None:
                if kind not in ("income", "expense", "internal"):
                    raise CategoryError(E_CATEGORY_KIND)
                final_kind = kind
            else:
                parent = session.get(m.Category, parent_id)
                if parent is None:
                    raise CategoryError(E_CATEGORY_NOT_FOUND)
                if parent.parent_id is not None:
                    raise CategoryError(E_CATEGORY_DEPTH)
                if parent.archived_at is not None:
                    raise CategoryError(E_CATEGORY_PARENT_ARCHIVED)
                if kind is not None and kind != parent.kind.value:
                    raise CategoryError(E_CATEGORY_KIND)
                final_kind = parent.kind.value
            self._check_name(
                session, parent_id, [clean], exclude=None, allow_factory_name=allow_factory_name
            )
            if not allow_similar:
                self._check_similar(session, parent_id, final_kind, clean)
            order = (
                session.scalar(
                    select(func.max(m.Category.sort_order)).where(
                        m.Category.parent_id.is_(None)
                        if parent_id is None
                        else m.Category.parent_id == parent_id
                    )
                )
                or 0
            )
            row = m.Category(
                id=self._fresh_id(session),
                parent_id=parent_id,
                kind=m.CategoryKindEnum(final_kind),
                name=clean,
                sort_order=int(order) + 1,
            )
            session.add(row)
            try:
                session.flush()
            except IntegrityError:
                raise CategoryError(E_CATEGORY_NAME_EXISTS) from None
            new_id = row.id
        log_event(_log, logging.INFO, "category.create", category_id=new_id)
        return new_id

    def update_category(
        self,
        category_id: int,
        actor: Actor,
        *,
        name: str | None = None,
        parent_id: int | _Unset | None = UNSET,
        sort_order: int | None = None,
        allow_factory_name: bool = False,
    ) -> None:
        """Rename, move (an own category only; a category with children cannot get a parent)
        and reorder.

        Initial categories keep their parent; those of income and expenses can be renamed
        (0.1.0.dev10), keeping their key, rules and movements, and the name of the catalog in any
        language takes them back to the translated name. Internal ones only take ``sort_order``.
        Sending the current name or parent again is not a change (``E_CATEGORY_SYSTEM``
        otherwise)."""
        require_admin(actor)
        if sort_order is not None and not 0 <= sort_order <= 100_000:
            raise CategoryError("E_RANGE")
        with acting_as(actor), self._factory.begin() as session:
            cat = session.get(m.Category, category_id)
            if cat is None:
                raise CategoryError(E_CATEGORY_NOT_FOUND)
            new_name = cat.name if name is None else _clean_name(name)
            new_parent = cat.parent_id if isinstance(parent_id, _Unset) else parent_id
            if cat.system_key is not None:
                if new_parent != cat.parent_id:
                    raise CategoryError(E_CATEGORY_SYSTEM)
                seeds = seed_names(cat.system_key)
                if new_name is not None and new_name in seeds:
                    new_name = None  # back to the translated name
                if new_name != cat.name and cat.kind is m.CategoryKindEnum.INTERNAL:
                    raise CategoryError(E_CATEGORY_SYSTEM)
            if new_parent != cat.parent_id:
                self._check_move(session, cat, new_parent)
            moved = new_name != cat.name or new_parent != cat.parent_id
            if moved:
                self._check_name(
                    session,
                    new_parent,
                    # back to the translated name: free in every language
                    seed_names(cat.system_key) if new_name is None else [new_name],
                    exclude=cat.id,
                    allow_factory_name=allow_factory_name,
                )
            cat.name = new_name
            cat.parent_id = new_parent
            if sort_order is not None:
                cat.sort_order = sort_order
            try:
                session.flush()
            except IntegrityError:
                raise CategoryError(E_CATEGORY_NAME_EXISTS) from None
        log_event(_log, logging.INFO, "category.update", category_id=category_id)

    @staticmethod
    def _check_move(session: Session, cat: m.Category, new_parent: int | None) -> None:
        if new_parent is None:
            return
        parent = session.get(m.Category, new_parent)
        if parent is None:
            raise CategoryError(E_CATEGORY_NOT_FOUND)
        if parent.id == cat.id or parent.parent_id is not None:
            raise CategoryError(E_CATEGORY_DEPTH)
        if parent.archived_at is not None:
            raise CategoryError(E_CATEGORY_PARENT_ARCHIVED)
        if parent.kind != cat.kind:
            raise CategoryError(E_CATEGORY_KIND)
        has_children = session.scalar(
            select(func.count()).select_from(m.Category).where(m.Category.parent_id == cat.id)
        )
        if has_children:
            raise CategoryError(E_CATEGORY_DEPTH)

    def archive_category(self, category_id: int, actor: Actor, *, archived: bool = True) -> None:
        """Archive (or restore) a category. Archiving also archives its children and is refused
        while a rule points at the category or one of its children (``E_CATEGORY_HAS_RULES``) and
        for those Caudal uses (``E_CATEGORY_IN_USE_BY_CAUDAL``; restoring one is always allowed).
        Archived categories stay on the movements they already classify; they cannot be assigned
        again. Restoring a child needs its parent restored first."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            cat = session.get(m.Category, category_id)
            if cat is None:
                raise CategoryError(E_CATEGORY_NOT_FOUND)
            family = [
                cat,
                *session.scalars(select(m.Category).where(m.Category.parent_id == cat.id)),
            ]
            if archived:
                if any(c.system_key in KEYS_IN_USE for c in family):
                    raise CategoryError(E_CATEGORY_IN_USE_BY_CAUDAL)
                ids = [c.id for c in family]
                used = session.scalar(
                    select(func.count())
                    .select_from(m.CategoryRule)
                    .where(m.CategoryRule.category_id.in_(ids))
                )
                if used:
                    raise CategoryError(E_CATEGORY_HAS_RULES)
                stamp = _now()
                for c in family:
                    if c.archived_at is None:
                        c.archived_at = stamp
            else:
                if cat.parent_id is not None:
                    parent = session.get(m.Category, cat.parent_id)
                    if parent is not None and parent.archived_at is not None:
                        raise CategoryError(E_CATEGORY_PARENT_ARCHIVED)
                cat.archived_at = None
            session.flush()
        log_event(_log, logging.INFO, "category.archive", category_id=category_id)

    @staticmethod
    def _uses(session: Session, category_id: int | None = None) -> dict[int, CategoryUses]:
        """Uses by category, of all of them or of one; one without uses may be missing."""

        def count(column: InstrumentedAttribute[Any]) -> dict[int, int]:
            stmt = select(column, func.count()).where(column.is_not(None)).group_by(column)
            if category_id is not None:
                stmt = stmt.where(column == category_id)
            return {cid: n for cid, n in session.execute(stmt)}

        movements = count(m.Movement.category_id)
        rules = count(m.CategoryRule.category_id)
        planned = count(m.PlannedItem.category_id)
        children = count(m.Category.parent_id)
        return {
            i: CategoryUses(
                movements.get(i, 0), rules.get(i, 0), planned.get(i, 0), children.get(i, 0)
            )
            for i in movements.keys() | rules.keys() | planned.keys() | children.keys()
        }

    def uses(self, actor: Actor) -> dict[int, CategoryUses]:
        """What each category is used in (those without uses are missing)."""
        require_admin(actor)
        with self._factory() as session:
            return self._uses(session)

    def delete_category(self, category_id: int, actor: Actor) -> None:
        """Delete an own category that nothing uses, archived or not. An initial one is refused
        (``E_CATEGORY_INITIAL``), and one with movements, rules, planned items or subcategories
        too (``E_CATEGORY_USED``): the check and the deletion are one write transaction."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            cat = session.get(m.Category, category_id)
            if cat is None:
                raise CategoryError(E_CATEGORY_NOT_FOUND)
            if cat.system_key is not None:
                raise CategoryError(E_CATEGORY_INITIAL)
            if self._uses(session, category_id):
                raise CategoryError(E_CATEGORY_USED)
            session.execute(
                delete(m.ForecastDismissal).where(
                    m.ForecastDismissal.group_kind == m.GroupKind.CATEGORY,
                    m.ForecastDismissal.group_key == str(category_id),
                )
            )
            session.delete(cat)
        log_event(_log, logging.INFO, "category.delete", category_id=category_id)

    # ------------------------------------------------------------------ rules (A)

    @staticmethod
    def _spec(session: Session, data: RuleInput, rule_id: int, priority: int) -> CategoryRuleSpec:
        """Validate a rule with the same class the matcher uses; closed codes only."""
        try:
            value = normalize_rule_value(data.value)
            spec = CategoryRuleSpec(
                id=rule_id,
                priority=priority,
                field=data.field,
                op=data.op,
                value=value,
                sign=data.sign,
                account_id=data.account_id,
                category_id=data.category_id,
            )
        except CategorizeError as error:
            raise CategoryError(error.code) from None
        if iban_spans(spec.value):  # a rule value is shown to every viewer and audited by id
            raise CategoryError(E_RULE_VALUE_PERSONAL)
        cat = session.get(m.Category, spec.category_id)
        if cat is None:
            raise CategoryError(E_CATEGORY_NOT_FOUND)
        if cat.archived_at is not None:
            raise CategoryError(E_CATEGORY_ARCHIVED)
        if spec.account_id is not None and session.get(m.Account, spec.account_id) is None:
            raise CategoryError(E_ACCOUNT_NOT_FOUND)
        return spec

    @staticmethod
    def _next_priority(session: Session) -> int:
        top = session.scalar(select(func.max(m.CategoryRule.priority)))
        return min(PRIORITY_MAX, (top or 0) + PRIORITY_STEP)

    def create_rule(self, data: RuleInput, actor: Actor) -> int:
        """Add a rule. More than 500 rules in the installation: ``E_RULES_LIMIT``."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            new_id = self._add_rule(session, data)
        log_event(_log, logging.INFO, "category_rule.create", rule_id=new_id)
        return new_id

    def _add_rule(self, session: Session, data: RuleInput) -> int:
        total = session.scalar(select(func.count()).select_from(m.CategoryRule)) or 0
        if total >= MAX_RULES:
            raise CategoryError("E_RULES_LIMIT")
        priority = self._next_priority(session) if data.priority is None else data.priority
        spec = self._spec(session, data, 0, priority)
        row = m.CategoryRule(
            priority=spec.priority,
            field=m.RuleField(spec.field),
            op=m.RuleOp(spec.op),
            value=spec.value,
            sign=m.RuleSign(spec.sign),
            account_id=spec.account_id,
            category_id=spec.category_id,
            active=data.active,
        )
        session.add(row)
        session.flush()
        return row.id

    # ------------------------------------------------------------------ «always do this» (A)

    def propose_general_rule(self, movement_id: int, actor: Actor) -> RuleProposal:
        """A rule for the movements equal to this one, numbers and references left out: on the
        counterparty, or else the description, of any account. Nothing is written."""
        require_admin(actor)
        with self._factory() as session:
            [mv] = self._load_categorizable(session, [movement_id])
            if mv.amount == 0:
                raise CategoryError(E_RULE_ZERO_AMOUNT)
            for name, text in (("counterparty", mv.counterparty), ("description", mv.description)):
                found = general_rule_text(text)
                if found is None:
                    continue
                return RuleProposal(
                    field=name,  # type: ignore[arg-type]
                    op=found[0],
                    value=found[1],
                    sign="positive" if mv.amount > 0 else "negative",
                    account_id=None,
                    movement_id=mv.id,
                )
        raise CategoryError(E_RULE_NO_TEXT)

    def _pending_for(self, session: Session, rule_id: int, spec: CategoryRuleSpec) -> list[int]:
        """Ids of the undecided movements that ``spec`` would categorise: those it fits and no
        earlier rule does (``rule_id`` 0 for a rule not saved yet)."""
        others = [r for r in self._repo.load_category_rules(session=session) if r.id != rule_id]
        matcher = RuleMatcher([*others, spec])
        rows = session.execute(
            select(
                m.Movement.id,
                m.Movement.account_id,
                m.Movement.amount,
                m.Movement.description,
                m.Movement.counterparty,
            )
            .where(pending_condition())
            .execution_options(yield_per=_CHUNK)
        )
        out: list[int] = []
        for r in rows:
            hit = matcher.match(
                CategorizableRow(r.account_id, r.amount, r.description, r.counterparty)
            )
            if hit is not None and hit.id == rule_id:
                out.append(r.id)
        return out

    def count_pending_matches(self, data: RuleInput, actor: Actor) -> int:
        """How many movements ``create_rule_and_apply`` would categorise now."""
        require_admin(actor)
        with self._factory() as session:
            total = session.scalar(select(func.count()).select_from(m.CategoryRule)) or 0
            if total >= MAX_RULES:
                raise CategoryError("E_RULES_LIMIT")
            priority = self._next_priority(session) if data.priority is None else data.priority
            spec = self._spec(session, data, 0, priority)
            return len(self._pending_for(session, 0, spec))

    def create_rule_and_apply(self, data: RuleInput, actor: Actor) -> tuple[int, int]:
        """Add the rule (last, unless it has a priority) and apply it to the undecided movements
        it wins; earlier rules keep theirs. Returns (rule id, movements categorised)."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            new_id = self._add_rule(session, data)
            row = session.get_one(m.CategoryRule, new_id)
            spec = self._spec(session, data, new_id, row.priority)
            ids = self._pending_for(session, new_id, spec) if data.active else []
            for start in range(0, len(ids), _CHUNK):
                for mv in session.scalars(
                    select(m.Movement).where(m.Movement.id.in_(ids[start : start + _CHUNK]))
                ):
                    mv.category_id = spec.category_id
                    mv.category_source = m.CategorySource.RULE
                    mv.category_rule_id = new_id
                session.flush()
        log_event(_log, logging.INFO, "category_rule.create", rule_id=new_id, n=len(ids))
        return new_id, len(ids)

    def update_rule(self, rule_id: int, data: RuleInput, actor: Actor) -> None:
        """Replace the values of a rule (``priority=None`` keeps its priority)."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            row = session.get(m.CategoryRule, rule_id)
            if row is None:
                raise CategoryError(E_RULE_NOT_FOUND)
            priority = row.priority if data.priority is None else data.priority
            spec = self._spec(session, data, rule_id, priority)
            row.priority = spec.priority
            row.field = m.RuleField(spec.field)
            row.op = m.RuleOp(spec.op)
            row.value = spec.value
            row.sign = m.RuleSign(spec.sign)
            row.account_id = spec.account_id
            row.category_id = spec.category_id
            row.active = data.active
            session.flush()
        log_event(_log, logging.INFO, "category_rule.update", rule_id=rule_id)

    def delete_rule(self, rule_id: int, actor: Actor) -> None:
        """Delete a rule. Movements it assigned keep their category (``rule_id`` becomes NULL)."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            row = session.get(m.CategoryRule, rule_id)
            if row is None:
                raise CategoryError(E_RULE_NOT_FOUND)
            session.delete(row)
            session.flush()
        log_event(_log, logging.INFO, "category_rule.delete", rule_id=rule_id)

    def reorder_rules(self, ordered_ids: Sequence[int], actor: Actor) -> None:
        """Give the rules priorities 10, 20, 30... in this order. ``ordered_ids`` must list every
        rule exactly once (``E_RULE_REORDER``)."""
        require_admin(actor)
        if len(ordered_ids) > MAX_RULES:  # bounded before sorting or loading anything
            raise CategoryError(E_RULE_REORDER)
        with acting_as(actor), self._factory.begin() as session:
            rows = {r.id: r for r in session.scalars(select(m.CategoryRule))}
            if sorted(ordered_ids) != sorted(rows):
                raise CategoryError(E_RULE_REORDER)
            for position, rid in enumerate(ordered_ids, start=1):
                priority = position * PRIORITY_STEP
                if rows[rid].priority != priority:
                    rows[rid].priority = priority
            session.flush()
        log_event(_log, logging.INFO, "category_rule.reorder", n=len(ordered_ids))

    def propose_rule(
        self,
        movement_id: int,
        actor: Actor,
        *,
        field: Literal["counterparty", "description"] = "counterparty",
    ) -> RuleProposal:
        """«Crear regla a partir de este movimiento» (SPEC 5.10): an ``equals`` rule on the
        normalized counterparty (or, if it has none or ``field="description"`` is asked, on the
        description). A text longer than 100 characters becomes a ``starts_with`` of its first 100.
        Nothing is written; the user chooses the category and may shorten the rule."""
        require_admin(actor)
        with self._factory() as session:
            row = session.execute(
                select(m.Movement, m.Account.track_cashflow)
                .join(m.Account, m.Account.id == m.Movement.account_id)
                .where(m.Movement.id == movement_id)
            ).first()
            if row is None:
                raise CategoryError(E_MOVEMENT_NOT_FOUND)
            mv, tracked = row
            if not (tracked and mv.instrument_id is None and mv.type in CATEGORIZABLE_TYPES):
                raise CategoryError(E_NOT_CATEGORIZABLE)
            if mv.amount == 0:
                raise CategoryError(E_RULE_ZERO_AMOUNT)
            texts = {"counterparty": mv.counterparty, "description": mv.description}
            order = ("counterparty", "description") if field == "counterparty" else ("description",)
            for name in order:
                text = normalize_text(texts[name] or "")
                if not text:
                    continue
                return RuleProposal(
                    field=name,  # type: ignore[arg-type]
                    op="equals" if len(text) <= MAX_RULE_VALUE_CHARS else "starts_with",
                    value=text[:MAX_RULE_VALUE_CHARS].rstrip(),
                    sign="positive" if mv.amount > 0 else "negative",
                    account_id=mv.account_id,
                    movement_id=mv.id,
                )
        raise CategoryError(E_RULE_NO_TEXT)

    # ------------------------------------------------------------------ manual assignment (A)

    @staticmethod
    def _load_categorizable(session: Session, ids: Sequence[int]) -> list[m.Movement]:
        unique = sorted(set(ids))
        if not unique:
            raise CategoryError(E_BATCH_EMPTY)
        if len(unique) > MAX_BATCH_IDS:
            raise CategoryError(E_BATCH_TOO_LARGE)
        rows = session.execute(
            select(m.Movement, m.Account.track_cashflow)
            .join(m.Account, m.Account.id == m.Movement.account_id)
            .where(m.Movement.id.in_(unique))
            .order_by(m.Movement.id)
        ).all()
        if len(rows) != len(unique):
            raise CategoryError(E_MOVEMENT_NOT_FOUND)
        for mv, tracked in rows:
            if not (tracked and mv.instrument_id is None and mv.type in CATEGORIZABLE_TYPES):
                raise CategoryError(E_NOT_CATEGORIZABLE)
        return [mv for mv, _ in rows]

    def set_category(
        self,
        movement_ids: Sequence[int],
        category_id: int | None,
        actor: Actor,
        *,
        suggested: bool = False,
    ) -> int:
        """Set (or, with ``None``, remove) the category of categorizable movements as ``manual``.

        Rules never touch a manual assignment, a removal included. All or nothing: a movement that
        is not categorizable (``E_NOT_CATEGORIZABLE``), unknown (``E_MOVEMENT_NOT_FOUND``), more
        than 500 ids (``E_BATCH_TOO_LARGE``) or an archived category refuses the whole batch.
        Returns the number of movements."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            if category_id is not None:
                cat = session.get(m.Category, category_id)
                if cat is None:
                    raise CategoryError(E_CATEGORY_NOT_FOUND)
                if cat.archived_at is not None:
                    raise CategoryError(E_CATEGORY_ARCHIVED)
            movements = self._load_categorizable(session, movement_ids)
            for mv in movements:
                mv.category_id = category_id
                mv.category_source = m.CategorySource.MANUAL
                mv.category_rule_id = None
                # False: confirmed or changed by hand; True: the proposed one, as proposed
                mv.category_suggested = suggested and category_id is not None
            session.flush()
            n = len(movements)
        log_event(_log, logging.INFO, "category.assign", n=n)
        return n

    def release_to_rules(self, movement_ids: Sequence[int], actor: Actor) -> int:
        """Drop the manual mark: the movements go back to the rules and take their result now."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            movements = self._load_categorizable(session, movement_ids)
            matcher = RuleMatcher(self._repo.load_category_rules(session=session))
            for mv in movements:
                hit = matcher.match(
                    CategorizableRow(mv.account_id, mv.amount, mv.description, mv.counterparty)
                )
                mv.category_id = None if hit is None else hit.category_id
                mv.category_source = None if hit is None else m.CategorySource.RULE
                mv.category_rule_id = None if hit is None else hit.id
                mv.category_suggested = False
            session.flush()
            n = len(movements)
        log_event(_log, logging.INFO, "category.release", n=n)
        return n

    # ------------------------------------------------------------------ bulk application (A)

    def bulk_preview(self, options: BulkOptions, actor: Actor) -> BulkPreview:
        """How many movements would change, and to which category, if the rules were applied now.

        Read only, but it takes the bulk slot (one job at a time: ``E_BULK_BUSY``) and has the
        same time budget (``E_BULK_TIMEOUT``)."""
        require_admin(actor)
        _check_options(options)
        with _single_job():
            deadline = self._clock() + self._budget
            with self._factory() as session:
                scanned, changes = self._compute(session, options, deadline)
        return _preview_of(options, scanned, changes)

    def bulk_confirm(self, preview: BulkPreview, actor: Actor) -> BulkResult:
        """Apply exactly what ``preview`` showed. If the movements or the rules changed since
        (the fingerprint differs) nothing is written (``E_BULK_STALE``): preview again. Runs as the
        only bulk job with a 60 s budget (``E_BULK_BUSY``, ``E_BULK_TIMEOUT``: all or nothing)
        and leaves one ``category.bulk_apply`` row in ``audit_log`` with counts only."""
        require_admin(actor)
        _check_options(preview.options)
        with _single_job():
            deadline = self._clock() + self._budget
            with acting_as(actor), self._factory.begin() as session:
                scanned, changes = self._compute(session, preview.options, deadline)
                fresh = _preview_of(preview.options, scanned, changes)
                if fresh.fingerprint != preview.fingerprint:
                    raise CategoryError(E_BULK_STALE)
                for start in range(0, len(changes), _CHUNK):
                    self._check_deadline(deadline)
                    chunk = changes[start : start + _CHUNK]
                    session.execute(
                        update(m.Movement),
                        [
                            {
                                "id": c.movement_id,
                                "category_id": c.new_category_id,
                                "category_source": None
                                if c.source is None
                                else m.CategorySource(c.source),
                                "category_rule_id": c.rule_id,
                            }
                            for c in chunk
                        ],
                    )
                write_audit(
                    session.connection(),
                    AuditAction.CATEGORY_BULK_APPLY,
                    object_type="category",
                    detail={
                        "scanned": scanned,
                        "changed": len(changes),
                        "categories": len(fresh.by_category),
                        "only_uncategorized": preview.options.only_uncategorized,
                    },
                    actor=actor,
                )
        log_event(_log, logging.INFO, "category.bulk_apply", scanned=scanned, changed=len(changes))
        return BulkResult(scanned, len(changes), dict(fresh.by_category))

    def _check_deadline(self, deadline: float) -> None:
        if self._clock() > deadline:
            raise CategoryError(E_BULK_TIMEOUT)

    def _compute(
        self, session: Session, options: BulkOptions, deadline: float
    ) -> tuple[int, list[CategoryChange]]:
        matcher = RuleMatcher(self._repo.load_category_rules(session=session))
        stmt = (
            select(
                m.Movement.id,
                m.Movement.account_id,
                m.Movement.amount,
                m.Movement.description,
                m.Movement.counterparty,
                m.Movement.category_id,
                m.Movement.category_source,
                m.Movement.category_rule_id,
            )
            .join(m.Account, m.Account.id == m.Movement.account_id)
            .where(
                m.Account.track_cashflow.is_(True),
                m.Movement.instrument_id.is_(None),
                m.Movement.type.in_(sorted(CATEGORIZABLE_TYPES)),
            )
            .order_by(m.Movement.id)
            .execution_options(yield_per=_CHUNK)
        )
        if options.date_from is not None:
            stmt = stmt.where(m.Movement.trade_date >= options.date_from)
        if options.date_to is not None:
            stmt = stmt.where(m.Movement.trade_date <= options.date_to)
        counter = 0

        def targets() -> Iterator[RuleTarget]:
            nonlocal counter
            for r in session.execute(stmt):
                counter += 1
                if counter % _CHECK_EVERY == 0:
                    self._check_deadline(deadline)
                if r.category_source is m.CategorySource.MANUAL:
                    continue  # never touched, not even counted as scanned
                yield RuleTarget(
                    r.id,
                    CategorizableRow(r.account_id, r.amount, r.description, r.counterparty),
                    r.category_id,
                    None if r.category_source is None else r.category_source.value,
                    r.category_rule_id,
                )

        scanned = 0

        def counted(it: Iterable[RuleTarget]) -> Iterator[RuleTarget]:
            nonlocal scanned
            for t in it:
                scanned += 1
                yield t

        changes = apply_rules(
            counted(targets()), matcher, only_uncategorized=options.only_uncategorized
        )
        self._check_deadline(deadline)
        return scanned, changes


def _check_options(options: BulkOptions) -> None:
    for d in (options.date_from, options.date_to):
        if d is not None and not (_MIN_DATE <= d <= date(2200, 12, 31)):
            raise CategoryError(E_BULK_RANGE)
    if options.date_from and options.date_to and options.date_to < options.date_from:
        raise CategoryError(E_BULK_RANGE)


def _preview_of(options: BulkOptions, scanned: int, changes: list[CategoryChange]) -> BulkPreview:
    digest = hashlib.sha256()
    digest.update(repr((options.date_from, options.date_to, options.only_uncategorized)).encode())
    for c in changes:
        digest.update(repr((c.movement_id, c.new_category_id, c.source, c.rule_id)).encode())
    return BulkPreview(
        options=options,
        scanned=scanned,
        changes=len(changes),
        by_category=dict(changes_by_category(changes)),
        fingerprint=digest.hexdigest(),
    )


def _now() -> str:
    from app.db.types import utc_now_text

    return utc_now_text()
