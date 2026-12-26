"""Learned category suggestions (SPEC 5.10): the service around ``app.core.suggest``.

The model is trained on this book only, in memory, from the categories set by the user (accepted
suggestions included: the user confirmed them) or by a rule. Nothing is stored and nothing leaves
the machine. A suggestion is made only for a categorizable movement nobody has decided about (no
category and no source: a category removed by hand stays removed) that no rule matches: rules
come first.

Besides the texts, the model looks at the date and the amount of each movement, at its account and
institution, and at whether it repeats (``recurring_movements`` over the whole book).

The model and the pending suggestions are kept until something they are computed from is written
(``categorisation_generation``).

Roles (SPEC 9.1): ``viewer`` and ``admin`` read, ``admin`` accepts, ``guest`` gets nothing.
Logs and audit rows carry ids and counts, never texts or amounts.
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Hashable, Iterator, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Final

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from app.cashflow.categories import CategoryError, pending_condition
from app.core.calc.recurring import recurring_movements
from app.core.categorize import CategorizableRow, RuleMatcher
from app.core.roles import require_admin, require_viewer
from app.core.suggest import (
    MAX_TRAINING,
    CategoryKindName,
    CategoryModel,
    Context,
    Example,
    Suggestion,
    significant_words,
)
from app.core.types import Actor
from app.db import models as m
from app.db.audit import acting_as
from app.db.engine import categorisation_generation
from app.db.repository import (
    SqlLedgerRepository,
    categorizable_condition,
    uncategorized_condition,
)
from app.logging import log_event

_log = logging.getLogger("caudal.suggestions")

SETTING_KEY: Final = "category_suggestions"
MAX_PENDING: Final = 5_000  # uncategorised movements looked at, the most recent ones
MAX_PICKS: Final = 500
_CHUNK: Final = 500
E_SUGGESTIONS_OFF: Final = "E_SUGGESTIONS_OFF"
E_SUGGESTION_STALE: Final = "E_SUGGESTION_STALE"


def enabled(session: Session) -> bool:
    """The setting of the screen «Settings»; on unless it was turned off."""
    row = session.get(m.Setting, SETTING_KEY)
    return row is None or json.loads(row.value) is not False


def _recurrence(session: Session) -> dict[int, str]:
    """Which categorizable movements repeat: the same payee (or concept) without numbers, the same
    sign and a similar amount. Categorised or not: the category plays no part."""
    rows = session.execute(
        select(
            m.Movement.id,
            m.Movement.trade_date,
            m.Movement.amount,
            m.Movement.description,
            m.Movement.counterparty,
        )
        .where(categorizable_condition())
        .order_by(m.Movement.trade_date.desc(), m.Movement.id.desc())
        .limit(MAX_TRAINING + MAX_PENDING)
        .execution_options(yield_per=_CHUNK)
    )

    def entries() -> Iterator[tuple[int, Hashable, date, Decimal]]:
        words: dict[tuple[str | None, str | None], int] = {}
        for movement_id, on, amount, description, counterparty in rows:
            key = words.get((counterparty, description))
            if key is None:
                found = significant_words(counterparty) or significant_words(description)
                key = words[(counterparty, description)] = hash(found) if found else 0
            if key and amount:
                yield movement_id, (amount > 0, key), on, amount

    return dict(recurring_movements(entries()))


@dataclass(frozen=True, slots=True)
class Trained:
    """The model with what it needs to describe any movement of the book it was trained on."""

    model: CategoryModel
    institutions: dict[int, int]  # account -> institution
    recurrence: dict[int, str]  # movement -> periodicity, of those that repeat

    def context(self, movement_id: int, account_id: int, on: date) -> Context:
        return Context(
            on,
            account_id,
            self.institutions.get(account_id),
            self.recurrence.get(movement_id, "none"),
        )

    def suggest(
        self,
        movement_id: int,
        account_id: int,
        on: date,
        amount: Decimal,
        description: str | None,
        counterparty: str | None,
    ) -> Suggestion | None:
        return self.model.suggest(
            amount, description, counterparty, self.context(movement_id, account_id, on)
        )


class Suggestions:
    def __init__(self, factory: sessionmaker[Session]) -> None:
        self._factory = factory
        self._repo = SqlLedgerRepository(factory)
        self._lock = threading.Lock()
        self._cache: tuple[int, dict[int, Suggestion]] | None = None
        self._fits: tuple[int, dict[int, int]] | None = None
        self._model_lock = threading.Lock()
        self._model: tuple[int, Trained] | None = None

    def model(self, session: Session) -> Trained | None:
        """The model trained on the book, for a caller that already reads it; ``None`` when
        suggestions are turned off."""
        if not enabled(session):
            return None
        with self._model_lock:
            generation = categorisation_generation()
            if self._model is None or self._model[0] != generation:
                # a session opened after the generation was taken
                with self._factory() as fresh:
                    self._model = (generation, self._train(fresh))
            return self._model[1]

    def current(self, movement_id: int, actor: Actor) -> Suggestion | None:
        """What is proposed for one pending movement, scored on its own with the model the lists
        were made with (even if something was written since): neither a new training nor a new
        look at every pending movement. A model is trained only if there is none yet."""
        require_viewer(actor)
        with self._factory() as session:
            if not enabled(session):
                return None
            row = session.execute(
                select(
                    m.Movement.account_id,
                    m.Movement.trade_date,
                    m.Movement.amount,
                    m.Movement.description,
                    m.Movement.counterparty,
                ).where(m.Movement.id == movement_id, pending_condition())
            ).one_or_none()
            if row is None:
                return None
            # as `pending`: only the most recent ones are looked at
            later = session.scalar(
                select(func.count())
                .select_from(m.Movement)
                .where(
                    pending_condition(),
                    or_(
                        m.Movement.trade_date > row.trade_date,
                        and_(m.Movement.trade_date == row.trade_date, m.Movement.id > movement_id),
                    ),
                )
            )
            if (later or 0) >= MAX_PENDING:
                return None
            with self._model_lock:
                kept = self._model
            trained = self.model(session) if kept is None else kept[1]
            if trained is None:
                return None
            rules = RuleMatcher(self._repo.load_category_rules(session=session))
            if rules.match(
                CategorizableRow(row.account_id, row.amount, row.description, row.counterparty)
            ):
                return None  # the rule decides, as in `pending`
            return trained.suggest(
                movement_id,
                row.account_id,
                row.trade_date,
                row.amount,
                row.description,
                row.counterparty,
            )

    def pending(self, actor: Actor) -> dict[int, Suggestion]:
        """Movement id -> suggestion, for every movement that has one. Empty when turned off."""
        require_viewer(actor)
        with self._lock:
            generation = categorisation_generation()  # before reading: a later write makes it stale
            if self._cache is None or self._cache[0] != generation:
                with self._factory() as session:
                    self._cache = (generation, self._compute(session))
            return self._cache[1]

    def rule_fits(self, actor: Actor) -> dict[int, int]:
        """Pending movement id -> category of the rule that fits it (the rules are not applied
        yet). Those movements have no suggestion: the rule decides."""
        require_viewer(actor)
        with self._lock:
            generation = categorisation_generation()
            if self._fits is None or self._fits[0] != generation:
                with self._factory() as session:
                    rules = RuleMatcher(self._repo.load_category_rules(session=session))
                    found = {
                        r.id: rules.match(
                            CategorizableRow(r.account_id, r.amount, r.description, r.counterparty)
                        )
                        for r in self._pending_rows(session)
                    }
                self._fits = (generation, {i: x.category_id for i, x in found.items() if x})
            return self._fits[1]

    @staticmethod
    def _pending_rows(session: Session) -> Sequence[Any]:
        return session.execute(
            select(
                m.Movement.id,
                m.Movement.account_id,
                m.Movement.trade_date,
                m.Movement.amount,
                m.Movement.description,
                m.Movement.counterparty,
            )
            .where(pending_condition())
            .order_by(m.Movement.trade_date.desc(), m.Movement.id.desc())
            .limit(MAX_PENDING)
        ).all()

    def _compute(self, session: Session) -> dict[int, Suggestion]:
        if not enabled(session):
            return {}
        rows = self._pending_rows(session)
        if not rows:
            return {}
        trained = self.model(session)
        if trained is None:
            return {}
        rules = RuleMatcher(self._repo.load_category_rules(session=session))
        out: dict[int, Suggestion] = {}
        for r in rows:
            found = trained.suggest(
                r.id, r.account_id, r.trade_date, r.amount, r.description, r.counterparty
            )
            if found is None:
                continue
            row = CategorizableRow(r.account_id, r.amount, r.description, r.counterparty)
            if rules.match(row) is None:  # a rule that fits decides, when applied
                out[r.id] = found
        return out

    @staticmethod
    def _train(session: Session) -> Trained:
        kinds: dict[int, CategoryKindName] = {
            category_id: kind.value
            for category_id, kind in session.execute(
                select(m.Category.id, m.Category.kind).where(m.Category.archived_at.is_(None))
            )
        }
        institutions: dict[int, int] = {
            account: institution
            for account, institution in session.execute(
                select(m.Account.id, m.Account.institution_id)
            )
        }
        trained = Trained(CategoryModel((), {}), institutions, _recurrence(session))
        rows = session.execute(
            select(
                m.Movement.id,
                m.Movement.account_id,
                m.Movement.trade_date,
                m.Movement.amount,
                m.Movement.description,
                m.Movement.counterparty,
                m.Movement.category_id,
            )
            .where(
                m.Movement.category_id.is_not(None),
                m.Movement.category_source.in_([m.CategorySource.MANUAL, m.CategorySource.RULE]),
                categorizable_condition(),
            )
            .order_by(m.Movement.trade_date.desc(), m.Movement.id.desc())
            .limit(MAX_TRAINING)
            .execution_options(yield_per=_CHUNK)
        )
        model = CategoryModel(
            (
                Example(
                    r.amount,
                    r.description,
                    r.counterparty,
                    r.category_id,
                    trained.context(r.id, r.account_id, r.trade_date),
                )
                for r in rows
            ),
            kinds,
        )
        return Trained(model, institutions, trained.recurrence)

    # ------------------------------------------------------------------ accepting (A)

    def accept(self, picks: Sequence[tuple[int, int]], actor: Actor) -> int:
        """Accept (movement id, category id) pairs as they were shown. A pair that is no longer
        the current suggestion is skipped; if none is left, ``E_SUGGESTION_STALE``."""
        current = self._current(actor)
        chosen = {
            movement: category
            for movement, category in picks
            if movement in current and current[movement].category_id == category
        }
        if not chosen:
            raise CategoryError(E_SUGGESTION_STALE)
        return self._apply(chosen, actor)

    def accept_confident(self, actor: Actor) -> int:
        """Accept every suggestion of high confidence."""
        current = self._current(actor)
        return self._apply({i: s.category_id for i, s in current.items() if s.confident}, actor)

    def _current(self, actor: Actor) -> dict[int, Suggestion]:
        require_admin(actor)
        with self._factory() as session:
            if not enabled(session):
                raise CategoryError(E_SUGGESTIONS_OFF)
        return self.pending(actor)

    def _apply(self, chosen: dict[int, int], actor: Actor) -> int:
        done = 0
        ids = sorted(chosen)
        with acting_as(actor), self._factory.begin() as session:
            live = set(
                session.scalars(select(m.Category.id).where(m.Category.archived_at.is_(None)))
            )
            for start in range(0, len(ids), _CHUNK):
                # only what is still undecided: a change made meanwhile wins
                for mv in session.scalars(
                    select(m.Movement).where(
                        m.Movement.id.in_(ids[start : start + _CHUNK]),
                        m.Movement.category_source.is_(None),
                        uncategorized_condition(),
                    )
                ):
                    if chosen[mv.id] not in live:
                        continue
                    mv.category_id = chosen[mv.id]
                    mv.category_source = m.CategorySource.MANUAL  # the user's choice
                    mv.category_suggested = True
                    mv.category_rule_id = None
                    done += 1
        log_event(_log, logging.INFO, "category.suggestions_accept", n=done)
        return done
