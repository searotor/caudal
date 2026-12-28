"""Errors of the HTTP layer and the mapping of closed domain codes to statuses (SPEC 8.4 bis)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from app.api.denials import DENIALS
from app.cashflow.errors import SimilarCategoryError
from app.core.calc.loans import PrepaymentTooMuchError
from app.core.calc.model import AssetError, LoanError
from app.logging import correlation_id
from app.wealth.errors import WealthError

FORBIDDEN_BODY: Final = b'{"error":"E_FORBIDDEN"}'  # identical for every denied route (WEB-I4)

_CONFLICT: Final = frozenset(
    {
        "E_BULK_BUSY",
        "E_BULK_STALE",
        "E_SUGGESTION_STALE",
        "E_SUGGESTIONS_OFF",
        "E_GRID_STALE",
        "E_GRID_BUSY",
        "E_GRID_NOT_EDITABLE",
        # why the "File" tab of a preview cannot edit (GET /import/{id}/grid)
        "E_GRID_TRIAL",
        "E_GRID_SOURCE",
        "E_GRID_CLOSED",
        "E_GRID_LEGACY",
        "E_CATEGORY_NAME_EXISTS",
        "E_CATEGORY_HAS_RULES",
        "E_CATEGORY_FACTORY_NAME",
        "E_CATEGORY_SIMILAR",
        "E_CATEGORY_INITIAL",
        "E_CATEGORY_IN_USE_BY_CAUDAL",
        "E_CATEGORY_USED",
        "E_BATCH_CONFLICT",
        "E_OPENING_NOT_MOVABLE",
        "E_BATCH_STATE",
        "E_PREVIEW_STALE",
        "E_NAME_CONFLICT",
        "E_PORTFOLIO_NAME",
        "E_REFERENCE_NAME",
        "E_DUPLICATE",
        "E_DUPLICATE_POSITION",
        "E_INSTRUMENT_EXISTS",
        "E_OPENING_EXISTS",
        "E_RECONCILIATION_LOCKED",
        "E_REFRESH_RUNNING",
        "E_PRIORITY_TAKEN",
        "E_FILE_HASH_MISMATCH",
        "E_PRICE_CONFLICT",
        "E_RULE_DUPLICATE_ID",
        "E_EXPORT_NEEDS_CONFIRMATION",
        "E_USER_EXISTS",
        "E_SELF_ROLE_CHANGE",
        "E_LAST_ADMIN",
        "E_ADMIN_FIXED",
        "E_SETUP_CLOSED",
        "E_BATCH_NOT_READY",
        "E_BATCH_HAS_ERRORS",
        "E_BATCH_HAS_RECONCILIATION",
        "E_BATCH_HAS_MATCHES",
        "E_SETTLEMENT_HAS_MATCHES",
        "E_MATCH_STALE",
        "E_MATCH_NOT_ELIGIBLE",
        "E_MOVEMENT_HAS_MATCH",
        "E_GROUP_INVALID",
        "E_GROUP_MISMATCH",
        "E_GROUP_EMPTY",
        "E_GROUP_NO_WEIGHTS",
        "E_GROUP_UNITS",
        "E_GROUP_WEIGHT",
        "E_PROPOSAL_STALE",
        "E_LINK_STALE",
        "E_LINK_NOT_ELIGIBLE",
        "E_ITEM_HAS_LINKS",
        "E_ASSET_HAS_DEBT",
        "E_LOAN_HAS_LINKS",
        "E_LOAN_EVENT_HAS_COSTS",
        "E_LOAN_COST_HAS_MOVEMENTS",
        "E_LOAN_LINK_CONFLICT",
        "E_LOAN_LINK_STALE",
        "E_LOAN_LINK_NOT_ELIGIBLE",
        "E_MOVEMENT_HAS_LOAN_LINK",
        "E_MOVEMENT_HAS_DEPOSIT",
        "E_ADVANCE_MOVEMENT",
        "E_ADVANCE_CLOSED",
        "E_ADVANCE_STALE",
        "E_BUDGET_ONE_OFF_LIMIT",
        "E_BUDGET_ONE_OFF_MOVEMENT",
        "E_DEPOSIT_TAKEN",
        "E_INTEREST_CHARGE_TAKEN",
        "E_SERIES_IN_USE",
    }
)
_STATUS: Final[Mapping[str, int]] = {
    "E_FORBIDDEN": 403,
    "E_REFRESH_TOO_SOON": 429,
    "E_LOGIN_THROTTLED": 429,
    "E_FILE_TOO_LARGE": 413,
    "E_FILE_LIMIT": 413,
    "E_PROFILE_TOO_LARGE": 413,
    "E_BATCH_TOO_LARGE": 413,
    "E_FILE_TYPE": 415,
    "E_FILE_PROFILE_TYPE": 415,
    "E_READER_BUSY": 503,
    "E_FILE_READER_KILLED": 422,
    "E_BULK_TIMEOUT": 503,
    "E_PROVIDER_NETWORK": 502,
    "E_PROVIDER_HTTP": 502,
    "E_PROVIDER_TIMEOUT": 504,
    "E_PROVIDER_QUOTA": 429,
    "E_REAUTH_REQUIRED": 403,
    "E_CONFIRMATION_REQUIRED": 403,
    "E_LOGIN": 401,
    "E_LOGIN_BUSY": 503,
    "E_HA_USERS_LIMIT": 503,
    "E_AUTH_REQUIRED": 401,
}


def status_for(code: str) -> int:
    """HTTP status of a closed ``E_*`` code: ``*_NOT_FOUND`` 404, conflicts 409, the rest 400."""
    if code in _STATUS:
        return _STATUS[code]
    if code.endswith("_NOT_FOUND") or code in {"E_NOT_FOUND", "E_UNKNOWN_ACCOUNT"}:
        return 404
    if code in _CONFLICT:
        return 409
    return 400


class ApiError(Exception):
    """An error response with a closed code and no data (the handler adds the correlation id)."""

    def __init__(
        self,
        status: int,
        code: str,
        *,
        headers: Mapping[str, str] | None = None,
        extra: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.headers = dict(headers or {})
        self.extra = dict(extra or {})


class Denied(ApiError):
    """The identical generic 403 (level, CSRF, guest on any route)."""

    def __init__(self) -> None:
        super().__init__(403, "E_FORBIDDEN")


# The only exceptions whose `detail`, `links` or `errors` reach the answer.
_WITH_DETAILS = (WealthError, LoanError, AssetError, SimilarCategoryError)


def domain_error(exc: BaseException) -> ApiError | None:
    """Translate a domain exception that carries a closed ``code``; None if it is not one."""
    code = getattr(exc, "code", None)
    if isinstance(exc, PermissionError):
        # The domain raises PermissionError("E_FORBIDDEN") with no errno; an operating-system
        # permission error (errno set) is a server fault, not "no access" (F5-I2).
        if exc.errno is not None:
            return ApiError(500, "E_INTERNAL")
        DENIALS.note("level")
        return Denied()
    if not isinstance(code, str) or not code.startswith("E_"):
        return None
    status = status_for(code)
    if status == 403 and code == "E_FORBIDDEN":
        return Denied()
    extra: dict[str, Any] = {}
    field = getattr(exc, "field", None)
    if isinstance(field, str):
        extra["field"] = field
    # ids, sequence numbers, dates and enumerations only (app.wealth.errors, LoanError)
    names = ("detail", "links", "errors") if isinstance(exc, _WITH_DETAILS) else ()
    for name in names:
        value = getattr(exc, name, None)
        if value and isinstance(value, Mapping | list):
            extra[name] = value
    if isinstance(exc, PrepaymentTooMuchError):  # worked out from what the user has just sent
        extra["maximum"] = f"{exc.maximum:.2f}"
    retry = getattr(exc, "retry_after", None)
    headers: dict[str, str] = {}
    if isinstance(retry, int):
        headers["Retry-After"] = str(retry)
        extra["retry_after"] = retry
    return ApiError(status, code, headers=headers, extra=extra)


def error_payload(error: ApiError) -> dict[str, Any]:
    payload: dict[str, Any] = {"error": error.code, **error.extra}
    cid = correlation_id.get()
    if cid is not None:
        payload["cid"] = cid
    return payload
