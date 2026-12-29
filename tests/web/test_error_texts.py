"""Every closed ``E_*`` code the API layer can emit has a translated message (phase 5, I5)."""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
APP = REPO / "app"
TEXTS = APP / "web" / "templates" / "_error_texts.html"
CODE = re.compile(r'"(E_[A-Z][A-Z0-9_]*)"')

# Codes that never reach a browser as an API error, with the reason.
INTERNAL: dict[str, str] = {
    "E_USER_DISABLED": "container CLI refusal (reset-password on a disabled user)",
    "E_INDEX_JOB": "log code of the daily price-index job (no HTTP path)",
    "E_BUDGET_JOB": "log code of the daily job that keeps the finished months (no HTTP path)",
    "E_BUDGET_UPGRADE": "log code of the conversion of 1.1.0 budgets at start-up (no HTTP path)",
    "E_ADDON_OPTIONS": "add-on options validated at start-up",
    "E_ALLOWED_HOSTS_INVALID": "configuration error at start-up",
    "E_ALLOWED_HOSTS_WILDCARD": "configuration error at start-up",
    "E_CONFIG": "command-line configuration error",
    "E_PORT": "command-line configuration error",
    "E_HOST": "MQTT supervisor log code",
    "E_TOPIC": "MQTT topic validation (no HTTP path)",
    "E_DATA_SYMLINK": "start-up check of the data directory",
    "E_DB_CORRUPT": "start-up database check",
    "E_DB_MIGRATION": "start-up database check",
    "E_DB_MISSING": "start-up check of the data directory",
    "E_PREMIGRATION_COPY": "start-up database check",
    "E_PREMIGRATION_SPACE": "start-up database check",
    "E_KEYS_MISSING": "start-up check of the data directory",
    "E_KEYS_MISMATCH": "start-up check of the data directory",
    "E_PREMIGRATION_RESTORE": "start-up database check",
    "E_DB_INTEGRITY": "start-up database check",
    "E_DB_NO_MIGRATIONS": "start-up database check",
    "E_DB_REVISION": "start-up database check",
    "E_DB_UNREADABLE": "start-up database check",
    "E_SCHEMA_FUTURE": "start-up database check",
    "E_SCHEMA_MIGRATION": "start-up database check",
    "E_INGRESS_NO_OPTIONS": "start-up check of the add-on",
    "E_INSTALL_ID_INVALID": "start-up check of the data directory",
    "E_TLS_EXPIRED": "start-up TLS check",
    "E_TLS_INVALID": "start-up TLS check",
    "E_TLS_MISSING": "start-up TLS check",
    "E_TLS_MODE": "start-up TLS check",
    "E_TLS_PROXY_NEEDS_PROXIES": "start-up TLS check",
    "E_TRUSTED_PROXIES_INVALID": "configuration error at start-up",
    "E_CHANGE_HOOK": "log code of the change hook",
    "E_DAILY_JOB": "log code of the scheduler",
    "E_HOUSEKEEPING": "log code of the scheduler",
    "E_BACKUP_JOB": "log code of a background job",
    "E_RESTORE_PLACE": "start-up change of the files of a restoration",
    "E_BULK_JOB": "log code of a background job",
    "E_ERROR_PAGE": "log code of the HTML error page",
    "E_UNHANDLED": "log code of an unhandled exception (the client sees E_INTERNAL)",
}
INTERNAL_PREFIXES: dict[str, str] = {"E_COM_": "community-catalog CI checks (command line)"}


def _translated() -> set[str]:
    return set(CODE.findall(TEXTS.read_text(encoding="utf-8")))


def _emitted() -> set[str]:
    codes: set[str] = set()
    for path in APP.rglob("*.py"):
        codes.update(CODE.findall(path.read_text(encoding="utf-8")))
    return codes


def test_every_api_error_code_has_a_translated_message() -> None:
    translated = _translated()
    assert len(translated) > 200
    missing = sorted(
        c
        for c in _emitted()
        if c not in translated
        and c not in INTERNAL
        and not any(c.startswith(p) for p in INTERNAL_PREFIXES)
    )
    assert not missing, f"add to _error_texts.html (or to INTERNAL with a reason): {missing}"


def test_required_codes_are_present() -> None:
    required = {
        "E_CATEGORY_NAME_EXISTS", "E_CATEGORY_HAS_RULES", "E_CATEGORY_DEPTH", "E_CATEGORY_KIND",
        "E_CATEGORY_SYSTEM", "E_CATEGORY_PARENT_ARCHIVED", "E_CATEGORIES_LIMIT",
        "E_FILE_TOO_LARGE", "E_BODY_TOO_LARGE", "E_BATCH_TOO_LARGE", "E_BATCH_HAS_ERRORS",
        "E_PRICE_CONFLICT", "E_DUPLICATE_POSITION", "E_PROJECTION_MONTHS", "E_PROJECTION_RETURN",
        "E_PROJECTION_WINDOW", "E_RULE_NOT_FOUND", "E_MOVEMENT_NOT_FOUND", "E_HA_USER_NOT_FOUND",
        "E_HA_USERS_LIMIT", "E_LOGIN_BUSY", "E_RULE_REORDER", "E_RULE_VALUE_NOT_NORMALIZED",
        "E_PLANNED_CURRENCY", "E_PLANNED_RECURRENCE", "E_PROVIDER_HTTP", "E_PROVIDER_TIMEOUT",
        "E_PROFILE_ENCODING",
    }  # fmt: skip
    assert required <= _translated()


def test_internal_allowlist_has_no_stale_entries() -> None:
    translated = _translated()
    emitted = _emitted()
    assert not [c for c in INTERNAL if c in translated], "translated codes are not internal"
    assert not [c for c in INTERNAL if c not in emitted], "stale allowlist entries"


def _render_error(user: object, code: str, locale: str = "en") -> str:
    from app.api.render import make_environment
    from app.i18n import translations

    tr = translations(locale)
    env = make_environment()
    return env.get_template("error.html").render(
        request=type("R", (), {"url": type("U", (), {"path": "/x"})()})(),
        nonce="n", csrf_token="t", locale=locale, version="0", mode="standalone",
        base_path="/ingress", user=user, is_admin=False, is_viewer=False,
        status=409, code=code, message=None,
        gettext=tr.gettext, ngettext=tr.ngettext, _=tr.gettext,
    )  # fmt: skip


def test_error_page_translates_by_code_for_both_layouts() -> None:
    anon = _render_error(None, "E_CATEGORY_NAME_EXISTS", "es")
    assert "Ya existe una categoría con ese nombre." in anon
    assert 'href="/ingress/"' in anon and "E_CATEGORY_NAME_EXISTS" in anon
    assert "topbar" not in anon
    logged = _render_error({"display_name": "A", "role": "viewer"}, "E_CATEGORY_NAME_EXISTS")
    assert "A category with that name already exists." in logged and "topbar" in logged


def test_error_page_unknown_code_uses_generic_text_and_escapes() -> None:
    page = _render_error(None, "E_<script>")
    assert "The operation could not be completed." in page
    assert "<script>" not in page.split("</title>")[1].split("i18n-data")[0]


def test_every_import_warning_code_has_a_translated_message() -> None:
    warn = re.compile(r'"(W_[A-Z][A-Z0-9_]*)"')
    emitted: set[str] = set()
    for path in (APP / "imports").rglob("*.py"):
        emitted.update(warn.findall(path.read_text(encoding="utf-8")))
    assert len(emitted) >= 10
    translated = set(warn.findall(TEXTS.read_text(encoding="utf-8")))
    assert not sorted(emitted - translated)


def test_every_profile_field_has_a_human_label() -> None:
    from app.imports.profile import ColumnsSpec

    text = TEXTS.read_text(encoding="utf-8")
    block = text[text.index("FIELD_LABELS") :]
    missing = [f for f in ColumnsSpec.model_fields if f'"{f}":' not in block]
    assert not missing
