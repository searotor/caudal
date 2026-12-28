"""Mechanical audit trail (SPEC 4.2 `audit_log`, THREAT_MODEL LCE-R1).

A flush listener writes one `audit_log` row for every ORM insert, update or delete of an audited
data table, in the same transaction as the change. The `detail` JSON holds only internal ids and
the *names of the changed columns*: never values, amounts, names, aliases, descriptions or file
content.

Known limits (documented, by design): Core/bulk statements (`insert(Table)`, bulk
`update()`/`delete()`) and database-level `ON DELETE CASCADE` bypass the ORM flush; code that
uses them must write an explicit audit row with `write_audit` (e.g. `import.commit`).
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from enum import StrEnum
from typing import Any

from sqlalchemy import Connection, insert, inspect
from sqlalchemy.orm import Session, sessionmaker

from app.core.types import SYSTEM_ACTOR, Actor
from app.db import models
from app.db.models import ActorKind, AuditLog, AuditOutcome
from app.db.types import utc_now_text

MAX_DETAIL_BYTES = 2048


class AuditAction(StrEnum):
    """Closed list of audit actions. Per-table data changes are `<table>.<create|update|delete>`."""

    LOGIN_OK = "login.ok"
    LOGIN_FAIL = "login.fail"
    LOGOUT = "logout"
    SESSION_REVOKE = "session.revoke"
    PASSWORD_CHANGE = "password.change"  # noqa: S105  # nosec B105
    PASSWORD_RESET = "password.reset"  # noqa: S105  # nosec B105
    SETUP_DONE = "setup.done"
    USER_DISABLE = "user.disable"
    EXPORT_PROFILES = "export.profiles"
    SETTINGS_UPDATE = "settings.update"
    IMPORT_COMMIT = "import.commit"
    IMPORT_ROLLBACK = "import.rollback"
    IMPORT_GRID_EDIT = "import.grid_edit"
    EXPORT_DATA = "export.data"
    ROLE_CHANGE = "role.change"
    ROLE_ADMIN_NAME_CONFLICT = "role.admin_name_conflict"
    ROLE_ADMIN_NAME_REFUSED = "role.admin_name_refused"
    PROVIDER_SECRET_SET = "provider_secret.set"  # noqa: S105  # nosec B105
    PROVIDER_SECRET_DELETE = "provider_secret.delete"  # noqa: S105  # nosec B105
    PROVIDER_DISABLED_AUTH = "provider.disabled_auth"
    CATEGORY_BULK_APPLY = "category.bulk_apply"
    MATCH_APPLY = "match.apply"
    MATCH_UNDO = "match.undo"
    MATCH_DISMISS = "match.dismiss"
    MATCH_RESTORE = "match.restore"
    RECONCILIATION_ADJUST = "reconciliation.adjust"
    RECONCILIATION_REVIEW = "reconciliation.review"
    RECONCILIATION_OPENING = "reconciliation.opening"
    RECONCILIATION_ACCEPT = "reconciliation.accept"
    DATA_WIPE = "data.wipe"
    BACKUP_CREATE = "backup.create"
    BACKUP_RESTORE = "backup.restore"
    INSTITUTION_CREATE = "institution.create"
    INSTITUTION_UPDATE = "institution.update"
    INSTITUTION_DELETE = "institution.delete"
    HOLDER_CREATE = "holder.create"
    HOLDER_UPDATE = "holder.update"
    HOLDER_DELETE = "holder.delete"
    ACCOUNT_CREATE = "account.create"
    ACCOUNT_UPDATE = "account.update"
    ACCOUNT_DELETE = "account.delete"
    ACCOUNT_HOLDER_CREATE = "account_holder.create"
    ACCOUNT_HOLDER_UPDATE = "account_holder.update"
    ACCOUNT_HOLDER_DELETE = "account_holder.delete"
    INSTRUMENT_CREATE = "instrument.create"
    INSTRUMENT_UPDATE = "instrument.update"
    INSTRUMENT_DELETE = "instrument.delete"
    INSTRUMENT_PRICE_SOURCE_CREATE = "instrument_price_source.create"
    INSTRUMENT_PRICE_SOURCE_UPDATE = "instrument_price_source.update"
    INSTRUMENT_PRICE_SOURCE_DELETE = "instrument_price_source.delete"
    INSTRUMENT_ALIAS_CREATE = "instrument_alias.create"
    INSTRUMENT_ALIAS_UPDATE = "instrument_alias.update"
    INSTRUMENT_ALIAS_DELETE = "instrument_alias.delete"
    ACCOUNT_ALIAS_CREATE = "account_alias.create"
    ACCOUNT_ALIAS_UPDATE = "account_alias.update"
    ACCOUNT_ALIAS_DELETE = "account_alias.delete"
    PRICE_CREATE = "price.create"
    PRICE_UPDATE = "price.update"
    PRICE_DELETE = "price.delete"
    FX_RATE_CREATE = "fx_rate.create"
    FX_RATE_UPDATE = "fx_rate.update"
    FX_RATE_DELETE = "fx_rate.delete"
    MOVEMENT_CREATE = "movement.create"
    MOVEMENT_UPDATE = "movement.update"
    MOVEMENT_DELETE = "movement.delete"
    POSITION_SNAPSHOT_CREATE = "position_snapshot.create"
    POSITION_SNAPSHOT_UPDATE = "position_snapshot.update"
    POSITION_SNAPSHOT_DELETE = "position_snapshot.delete"
    DECLARED_POSITION_CREATE = "declared_position.create"
    DECLARED_POSITION_UPDATE = "declared_position.update"
    DECLARED_POSITION_DELETE = "declared_position.delete"
    IMPORT_PROFILE_CREATE = "import_profile.create"
    IMPORT_PROFILE_UPDATE = "import_profile.update"
    IMPORT_PROFILE_DELETE = "import_profile.delete"
    IMPORT_BATCH_CREATE = "import_batch.create"
    IMPORT_BATCH_UPDATE = "import_batch.update"
    IMPORT_BATCH_DELETE = "import_batch.delete"
    CATEGORY_CREATE = "category.create"
    CATEGORY_UPDATE = "category.update"
    CATEGORY_DELETE = "category.delete"
    CATEGORY_RULE_CREATE = "category_rule.create"
    CATEGORY_RULE_UPDATE = "category_rule.update"
    CATEGORY_RULE_DELETE = "category_rule.delete"
    COUNTERPARTY_GROUP_CREATE = "counterparty_group.create"
    COUNTERPARTY_GROUP_UPDATE = "counterparty_group.update"
    COUNTERPARTY_GROUP_DELETE = "counterparty_group.delete"
    COUNTERPARTY_MERGE = "counterparty.merge"
    COUNTERPARTY_SPLIT = "counterparty.split"
    COUNTERPARTY_DISMISS = "counterparty.dismiss"
    MOVEMENT_MATCH_CREATE = "movement_match.create"
    MOVEMENT_MATCH_UPDATE = "movement_match.update"
    MOVEMENT_MATCH_DELETE = "movement_match.delete"
    MOVEMENT_MATCH_LEG_CREATE = "movement_match_leg.create"
    MOVEMENT_MATCH_LEG_UPDATE = "movement_match_leg.update"
    MOVEMENT_MATCH_LEG_DELETE = "movement_match_leg.delete"
    FORECAST_PROPOSAL_ACCEPT = "forecast.proposal_accept"
    FORECAST_PROPOSAL_DISMISS = "forecast.proposal_dismiss"
    FORECAST_PROPOSAL_RESTORE = "forecast.proposal_restore"
    FORECAST_LINK_APPLY = "forecast.link_apply"
    FORECAST_LINK_DISMISS = "forecast.link_dismiss"
    FORECAST_LINK_UNDO = "forecast.link_undo"
    FORECAST_LINK_RESTORE = "forecast.link_restore"
    REPORT_EXPORT = "report.export"
    PLANNED_ITEM_CREATE = "planned_item.create"
    PLANNED_ITEM_UPDATE = "planned_item.update"
    PLANNED_ITEM_DELETE = "planned_item.delete"
    PLANNED_LINK_CREATE = "planned_link.create"
    PLANNED_LINK_UPDATE = "planned_link.update"
    PLANNED_LINK_DELETE = "planned_link.delete"
    FORECAST_DISMISSAL_CREATE = "forecast_dismissal.create"
    FORECAST_DISMISSAL_UPDATE = "forecast_dismissal.update"
    FORECAST_DISMISSAL_DELETE = "forecast_dismissal.delete"
    # Kept: rows of before migration 0009 carry these actions.
    PLANNED_EXPENSE_CREATE = "planned_expense.create"
    PLANNED_EXPENSE_UPDATE = "planned_expense.update"
    PLANNED_EXPENSE_DELETE = "planned_expense.delete"
    ASSET_SELL = "asset.sell"
    LOAN_LINK_APPLY = "loan.link_apply"
    LOAN_LINK_DISMISS = "loan.link_dismiss"
    LOAN_LINK_UNDO = "loan.link_undo"
    LOAN_LINK_RESTORE = "loan.link_restore"
    LOAN_SCHEDULE_EXPORT = "loan.schedule_export"
    DEPOSIT_CREATE = "deposit.create"
    DEPOSIT_UPDATE = "deposit.update"
    DEPOSIT_DELETE = "deposit.delete"
    INTEREST_EXPORT = "interest.export"
    WITHHOLDING_RULE_CREATE = "withholding_rule.create"
    WITHHOLDING_RULE_UPDATE = "withholding_rule.update"
    WITHHOLDING_RULE_DELETE = "withholding_rule.delete"
    INTEREST_LINK_CREATE = "interest_link.create"
    INTEREST_LINK_UPDATE = "interest_link.update"
    INTEREST_LINK_DELETE = "interest_link.delete"
    LIST_EXPORT = "list.export"
    INDEX_CONFIRM = "index.confirm"
    INDEX_REFRESH = "index.refresh"
    INDEX_CSV_IMPORT = "index.csv_import"
    INDEX_POINT_SET = "index.point_set"
    INDEX_POINT_DELETE = "index.point_delete"
    INDEX_POINT_REVIEW = "index.point_review"
    VALUE_SERIES_CREATE = "value_series.create"
    VALUE_SERIES_UPDATE = "value_series.update"
    VALUE_SERIES_DELETE = "value_series.delete"
    ASSET_CREATE = "asset.create"
    ASSET_UPDATE = "asset.update"
    ASSET_DELETE = "asset.delete"
    ASSET_HOLDER_CREATE = "asset_holder.create"
    ASSET_HOLDER_UPDATE = "asset_holder.update"
    ASSET_HOLDER_DELETE = "asset_holder.delete"
    ASSET_VALUATION_CREATE = "asset_valuation.create"
    ASSET_VALUATION_UPDATE = "asset_valuation.update"
    ASSET_VALUATION_DELETE = "asset_valuation.delete"
    LOAN_CREATE = "loan.create"
    LOAN_UPDATE = "loan.update"
    LOAN_DELETE = "loan.delete"
    LOAN_HOLDER_CREATE = "loan_holder.create"
    LOAN_HOLDER_UPDATE = "loan_holder.update"
    LOAN_HOLDER_DELETE = "loan_holder.delete"
    LOAN_ASSET_CREATE = "loan_asset.create"
    LOAN_ASSET_UPDATE = "loan_asset.update"
    LOAN_ASSET_DELETE = "loan_asset.delete"
    LOAN_RATE_PERIOD_CREATE = "loan_rate_period.create"
    LOAN_RATE_PERIOD_UPDATE = "loan_rate_period.update"
    LOAN_RATE_PERIOD_DELETE = "loan_rate_period.delete"
    LOAN_EVENT_CREATE = "loan_event.create"
    LOAN_EVENT_UPDATE = "loan_event.update"
    LOAN_EVENT_DELETE = "loan_event.delete"
    LOAN_PAYMENT_LINK_CREATE = "loan_payment_link.create"
    LOAN_PAYMENT_LINK_UPDATE = "loan_payment_link.update"
    LOAN_PAYMENT_LINK_DELETE = "loan_payment_link.delete"
    LOAN_COST_CREATE = "loan_cost.create"
    LOAN_COST_UPDATE = "loan_cost.update"
    LOAN_COST_DELETE = "loan_cost.delete"
    LOAN_COST_MOVEMENT_CREATE = "loan_cost_movement.create"
    LOAN_COST_MOVEMENT_UPDATE = "loan_cost_movement.update"
    LOAN_COST_MOVEMENT_DELETE = "loan_cost_movement.delete"
    ADVANCE_CREATE = "advance.create"
    ADVANCE_UPDATE = "advance.update"
    ADVANCE_DELETE = "advance.delete"
    ADVANCE_ITEM_CREATE = "advance_item.create"
    ADVANCE_ITEM_UPDATE = "advance_item.update"
    ADVANCE_ITEM_DELETE = "advance_item.delete"
    BUDGET_LINE_CREATE = "budget_line.create"
    BUDGET_LINE_UPDATE = "budget_line.update"
    BUDGET_LINE_DELETE = "budget_line.delete"
    BUDGET_ONE_OFF_CREATE = "budget_one_off.create"
    BUDGET_ONE_OFF_UPDATE = "budget_one_off.update"
    BUDGET_ONE_OFF_DELETE = "budget_one_off.delete"
    BUDGET_ONE_OFF_MOVEMENT_CREATE = "budget_one_off_movement.create"
    BUDGET_ONE_OFF_MOVEMENT_UPDATE = "budget_one_off_movement.update"
    BUDGET_ONE_OFF_MOVEMENT_DELETE = "budget_one_off_movement.delete"
    BUDGET_SPECIAL_CREATE = "budget_special.create"
    BUDGET_SPECIAL_UPDATE = "budget_special.update"
    BUDGET_SPECIAL_DELETE = "budget_special.delete"
    RECURRING_ANSWER_CREATE = "recurring_answer.create"
    RECURRING_ANSWER_UPDATE = "recurring_answer.update"
    RECURRING_ANSWER_DELETE = "recurring_answer.delete"
    OBSERVATION_DISMISSAL_CREATE = "observation_dismissal.create"
    OBSERVATION_DISMISSAL_UPDATE = "observation_dismissal.update"
    OBSERVATION_DISMISSAL_DELETE = "observation_dismissal.delete"
    ACCOUNT_UP_TO_DATE_CREATE = "account_up_to_date.create"
    ACCOUNT_UP_TO_DATE_UPDATE = "account_up_to_date.update"
    ACCOUNT_UP_TO_DATE_DELETE = "account_up_to_date.delete"
    REFERENCE_CREATE = "reference.create"
    REFERENCE_UPDATE = "reference.update"
    REFERENCE_DELETE = "reference.delete"
    REFERENCE_PART_CREATE = "reference_part.create"
    REFERENCE_PART_UPDATE = "reference_part.update"
    REFERENCE_PART_DELETE = "reference_part.delete"
    PORTFOLIO_CREATE = "portfolio.create"
    PORTFOLIO_UPDATE = "portfolio.update"
    PORTFOLIO_DELETE = "portfolio.delete"
    PORTFOLIO_POSITION_CREATE = "portfolio_position.create"
    PORTFOLIO_POSITION_UPDATE = "portfolio_position.update"
    PORTFOLIO_POSITION_DELETE = "portfolio_position.delete"
    PORTFOLIO_TARGET_CREATE = "portfolio_target.create"
    PORTFOLIO_TARGET_UPDATE = "portfolio_target.update"
    PORTFOLIO_TARGET_DELETE = "portfolio_target.delete"
    ACCOUNT_BROKER_FEE_CREATE = "account_broker_fee.create"
    ACCOUNT_BROKER_FEE_UPDATE = "account_broker_fee.update"
    ACCOUNT_BROKER_FEE_DELETE = "account_broker_fee.delete"
    APP_USER_CREATE = "app_user.create"
    APP_USER_UPDATE = "app_user.update"
    APP_USER_DELETE = "app_user.delete"
    HA_USER_CREATE = "ha_user.create"
    HA_USER_UPDATE = "ha_user.update"
    HA_USER_DELETE = "ha_user.delete"
    HA_GRANT_CREATE = "ha_grant.create"
    HA_GRANT_UPDATE = "ha_grant.update"
    HA_GRANT_DELETE = "ha_grant.delete"
    ROLE_GRANT_USED = "role.grant_used"
    SETTING_CREATE = "setting.create"
    SETTING_UPDATE = "setting.update"
    SETTING_DELETE = "setting.delete"


current_actor: ContextVar[Actor] = ContextVar("current_actor", default=SYSTEM_ACTOR)


@contextmanager
def acting_as(actor: Actor) -> Iterator[None]:
    token = current_actor.set(actor)
    try:
        yield
    finally:
        current_actor.reset(token)


# table -> columns whose sole change is operational telemetry, not a data modification
_TELEMETRY_ONLY: dict[str, frozenset[str]] = {
    "ha_user": frozenset({"last_seen_at"}),
    "app_user": frozenset(
        {"last_login_at", "failed_logins", "next_attempt_at", "slow_failures", "last_failed_at"}
    ),
    "instrument_price_source": frozenset(
        {"last_ok_on", "last_error", "consecutive_failures", "last_attempt_on", "reload_from"}
    ),
    "value_series": frozenset({"last_ok_on", "last_error"}),
}
_IGNORED_COLUMNS = frozenset({"created_at", "updated_at"})
_SAFE_STR = re.compile(r"[a-z][a-z0-9_.]{0,39}")

_CLASS_TABLE: dict[type, str] = {cls: cls.__tablename__ for cls in models.AUDITED_TABLES}


def _clean_detail(detail: Mapping[str, Any] | None) -> str | None:
    """Serialise `detail`, allowing only ints, bools, None, short codes and lists/dicts of those."""
    if not detail:
        return None

    def check(v: Any) -> Any:
        if v is None or isinstance(v, bool | int):
            return v
        if isinstance(v, str) and _SAFE_STR.fullmatch(v):
            return v
        if isinstance(v, list | tuple):
            return [check(x) for x in v]
        if isinstance(v, Mapping):
            # Keys are checked too: a free-text key would smuggle values into `detail`.
            if not all(isinstance(k, str) and _SAFE_STR.fullmatch(k) for k in v):
                raise ValueError("audit detail key not allowed")
            return {k: check(x) for k, x in v.items()}
        raise ValueError("audit detail value not allowed")

    text = json.dumps(check(dict(detail)), separators=(",", ":"), sort_keys=True)
    if len(text.encode()) > MAX_DETAIL_BYTES:
        raise ValueError("audit detail too large")
    return text


def _row(
    action: AuditAction,
    outcome: AuditOutcome,
    object_type: str | None,
    object_id: int | None,
    detail: str | None,
    actor: Actor,
) -> dict[str, Any]:
    return {
        "at": utc_now_text(),
        "actor_kind": ActorKind(actor.kind),
        "actor_id": actor.id,
        "action": action.value,
        "object_type": object_type,
        "object_id": object_id,
        "outcome": outcome,
        "detail": detail,
    }


def write_audit(
    conn: Connection,
    action: AuditAction,
    *,
    outcome: AuditOutcome = AuditOutcome.OK,
    object_type: str | None = None,
    object_id: int | None = None,
    detail: Mapping[str, Any] | None = None,
    actor: Actor | None = None,
) -> None:
    """Write one explicit audit row (login, import commit, role change...)."""
    row = _row(
        action, outcome, object_type, object_id, _clean_detail(detail), actor or current_actor.get()
    )
    conn.execute(insert(AuditLog), [row])


def _pk(obj: Any) -> dict[str, int]:
    mapper = inspect(obj).mapper
    return {
        col.key: int(val)
        for col, val in zip(mapper.primary_key, mapper.primary_key_from_instance(obj), strict=True)
        if isinstance(val, int) and not isinstance(val, bool)
    }


def _changed_columns(obj: Any) -> list[str]:
    state = inspect(obj)
    return sorted(
        attr.key
        for attr in state.mapper.column_attrs
        if attr.key not in _IGNORED_COLUMNS and state.attrs[attr.key].history.has_changes()
    )


def _after_flush(session: Session, _ctx: Any) -> None:
    actor = current_actor.get()
    rows: list[dict[str, Any]] = []

    def add(obj: Any, op: str, cols: Sequence[str] | None) -> None:
        table = _CLASS_TABLE[type(obj)]
        pk = _pk(obj)
        detail: dict[str, Any] = {}
        object_id: int | None = None
        if len(pk) == 1:
            object_id = next(iter(pk.values()))
        elif pk:
            detail["pk"] = pk
        if isinstance(obj, models.Setting) and _SAFE_STR.fullmatch(obj.key):
            detail["key"] = obj.key
        if cols is not None:
            detail["cols"] = list(cols)
        rows.append(
            _row(
                AuditAction(f"{table}.{op}"),
                AuditOutcome.OK,
                table,
                object_id,
                _clean_detail(detail),
                actor,
            )
        )

    for obj in session.new:
        if type(obj) in _CLASS_TABLE:
            add(obj, "create", None)
    for obj in session.dirty:
        if type(obj) not in _CLASS_TABLE or not session.is_modified(obj):
            continue
        cols = _changed_columns(obj)
        if not cols or set(cols) <= _TELEMETRY_ONLY.get(_CLASS_TABLE[type(obj)], frozenset()):
            continue
        add(obj, "update", cols)
    for obj in session.deleted:
        if type(obj) in _CLASS_TABLE:
            add(obj, "delete", None)
    if rows:
        session.connection().execute(insert(AuditLog), rows)


def install_audit(factory: sessionmaker[Session]) -> None:
    """Attach the audit listener to a session factory."""
    from sqlalchemy import event

    event.listen(factory, "after_flush", _after_flush)
