"""initial schema (phase 1)

Revision ID: 0001
Revises:
Create Date: 2026-12-20
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "app_user",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("username", sa.Text(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("initial_password_expires_at", sa.Text(), nullable=True),
        sa.Column("role", sa.Text(), server_default="guest", nullable=False),
        sa.Column("locale", sa.Text(), nullable=False),
        sa.Column("failed_logins", sa.Integer(), server_default="0", nullable=False),
        sa.Column("next_attempt_at", sa.Text(), nullable=True),
        sa.Column("must_change_password", sa.Boolean(), nullable=False),
        sa.Column("disabled", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("last_login_at", sa.Text(), nullable=True),
        sa.Column("password_changed_at", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint("locale IN ('es', 'en')", name=op.f("ck_app_user_locale_enum")),
        sa.CheckConstraint(
            "role IN ('admin', 'viewer', 'guest')", name=op.f("ck_app_user_role_enum")
        ),
        sa.CheckConstraint("disabled IN (0, 1)", name=op.f("ck_app_user_disabled_bool")),
        sa.CheckConstraint("failed_logins >= 0", name=op.f("ck_app_user_failed_logins_nonneg")),
        sa.CheckConstraint(
            "length(username) BETWEEN 3 AND 64", name=op.f("ck_app_user_username_len")
        ),
        sa.CheckConstraint(
            "must_change_password IN (0, 1)", name=op.f("ck_app_user_must_change_password_bool")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_app_user")),
        sa.UniqueConstraint("username", name=op.f("uq_app_user_username")),
    )
    op.create_table(
        "audit_log",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("at", sa.Text(), nullable=False),
        sa.Column("actor_kind", sa.Text(), nullable=False),
        sa.Column("actor_id", sa.Text(), nullable=True),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("object_type", sa.Text(), nullable=True),
        sa.Column("object_id", sa.Integer(), nullable=True),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "actor_kind IN ('user', 'ha', 'system')", name=op.f("ck_audit_log_actor_kind_enum")
        ),
        sa.CheckConstraint(
            "outcome IN ('ok', 'denied', 'error')", name=op.f("ck_audit_log_outcome_enum")
        ),
        sa.CheckConstraint(
            "actor_id IS NULL OR length(actor_id) <= 64", name=op.f("ck_audit_log_actor_id_len")
        ),
        sa.CheckConstraint(
            "detail IS NULL OR (json_valid(detail) AND length(CAST(detail AS BLOB)) <= 2048)",
            name=op.f("ck_audit_log_detail_json"),
        ),
        sa.CheckConstraint("length(action) BETWEEN 1 AND 64", name=op.f("ck_audit_log_action_len")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_log")),
        sqlite_autoincrement=True,
    )
    op.create_index("ix_audit_log_at", "audit_log", ["at"], unique=False)
    op.create_table(
        "fx_rate",
        sa.Column("currency", sa.Text(), nullable=False),
        sa.Column("on_date", sa.Date(), nullable=False),
        sa.Column("per_eur", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "length(currency) = 3 AND currency NOT GLOB '*[^A-Z]*'",
            name=op.f("ck_fx_rate_currency_fmt"),
        ),
        sa.CheckConstraint("source IN ('ecb', 'manual')", name=op.f("ck_fx_rate_source_enum")),
        sa.CheckConstraint("CAST(per_eur AS REAL) > 0", name=op.f("ck_fx_rate_per_eur_pos")),
        sa.PrimaryKeyConstraint("currency", "on_date", name=op.f("pk_fx_rate")),
    )
    op.create_table(
        "ha_user",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("ha_user_id", sa.Text(), nullable=False),
        sa.Column("ha_username", sa.Text(), nullable=True),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("assigned_role", sa.Text(), server_default="guest", nullable=False),
        sa.Column("bound_admin_name", sa.Text(), nullable=True),
        sa.Column("first_seen_at", sa.Text(), nullable=False),
        sa.Column("last_seen_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "assigned_role IN ('admin', 'viewer', 'guest')",
            name=op.f("ck_ha_user_assigned_role_enum"),
        ),
        sa.CheckConstraint(
            "length(ha_user_id) = 32 AND ha_user_id NOT GLOB '*[^0-9a-f]*'",
            name=op.f("ck_ha_user_ha_user_id_fmt"),
        ),
        sa.CheckConstraint(
            "display_name IS NULL OR length(display_name) <= 64",
            name=op.f("ck_ha_user_display_name_len"),
        ),
        sa.CheckConstraint(
            "ha_username IS NULL OR length(ha_username) <= 64", name=op.f("ck_ha_user_username_len")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ha_user")),
        sa.UniqueConstraint("bound_admin_name", name=op.f("uq_ha_user_bound_admin_name")),
        sa.UniqueConstraint("ha_user_id", name=op.f("uq_ha_user_ha_user_id")),
    )
    op.create_table(
        "holder",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("sensor_slug", sa.Text(), nullable=False),
        sa.Column("archived_at", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "length(sensor_slug) BETWEEN 1 AND 32 AND sensor_slug NOT GLOB '*[^a-z0-9_]*'",
            name=op.f("ck_holder_slug_fmt"),
        ),
        sa.CheckConstraint(
            "length(display_name) BETWEEN 1 AND 40", name=op.f("ck_holder_display_name_len")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_holder")),
        sa.UniqueConstraint("display_name", name=op.f("uq_holder_display_name")),
        sa.UniqueConstraint("sensor_slug", name=op.f("uq_holder_sensor_slug")),
    )
    op.create_table(
        "import_profile",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("schema_version", sa.Integer(), nullable=False),
        sa.Column("origin", sa.Text(), server_default="user", nullable=False),
        sa.Column("catalog_ref", sa.Text(), nullable=True),
        sa.Column("catalog_sha256", sa.Text(), nullable=True),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("yaml", sa.Text(), nullable=False),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("verified_at", sa.Text(), nullable=True),
        sa.Column("verified_by", sa.Text(), nullable=True),
        sa.Column("archived_at", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "catalog_sha256 IS NULL OR (length(catalog_sha256) = 64 AND catalog_sha256 NOT GLOB '*[^0-9a-f]*')",
            name=op.f("ck_import_profile_catalog_sha_fmt"),
        ),
        sa.CheckConstraint(
            "kind IN ('transactions', 'positions', 'cash', 'prices')",
            name=op.f("ck_import_profile_kind_enum"),
        ),
        sa.CheckConstraint(
            "length(sha256) = 64 AND sha256 NOT GLOB '*[^0-9a-f]*'",
            name=op.f("ck_import_profile_sha_fmt"),
        ),
        sa.CheckConstraint(
            "origin IN ('user', 'community')", name=op.f("ck_import_profile_origin_enum")
        ),
        sa.CheckConstraint(
            "status IN ('unverified', 'verified')", name=op.f("ck_import_profile_status_enum")
        ),
        sa.CheckConstraint(
            "catalog_ref IS NULL OR length(catalog_ref) <= 120",
            name=op.f("ck_import_profile_catalog_ref_len"),
        ),
        sa.CheckConstraint(
            "length(CAST(yaml AS BLOB)) <= 65536", name=op.f("ck_import_profile_yaml_size")
        ),
        sa.CheckConstraint(
            "length(name) BETWEEN 1 AND 80", name=op.f("ck_import_profile_name_len")
        ),
        sa.CheckConstraint("revision >= 1", name=op.f("ck_import_profile_revision_min")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_import_profile")),
        sa.UniqueConstraint("name", name=op.f("uq_import_profile_name")),
    )
    op.create_table(
        "institution",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("country", sa.Text(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("archived_at", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "country IS NULL OR (length(country) = 2 AND country NOT GLOB '*[^A-Z]*')",
            name=op.f("ck_institution_country_fmt"),
        ),
        sa.CheckConstraint("length(name) BETWEEN 1 AND 80", name=op.f("ck_institution_name_len")),
        sa.CheckConstraint(
            "notes IS NULL OR length(notes) <= 500", name=op.f("ck_institution_notes_len")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_institution")),
    )
    op.create_table(
        "instrument",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("isin", sa.Text(), nullable=True),
        sa.Column("ticker", sa.Text(), nullable=True),
        sa.Column("exchange_mic", sa.Text(), nullable=True),
        sa.Column("other_code", sa.Text(), nullable=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("asset_class", sa.Text(), nullable=False),
        sa.Column("currency", sa.Text(), nullable=False),
        sa.Column("pricing", sa.Text(), server_default="auto", nullable=False),
        sa.Column("watch", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("archived_at", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "asset_class IN ('equity', 'fixed_income', 'money_market', 'mixed', 'real_estate', 'commodity', 'other')",
            name=op.f("ck_instrument_asset_class_enum"),
        ),
        sa.CheckConstraint(
            "isin IS NOT NULL OR ticker IS NOT NULL OR other_code IS NOT NULL OR kind = 'other'",
            name=op.f("ck_instrument_has_identifier"),
        ),
        sa.CheckConstraint(
            "isin IS NULL OR (length(isin) = 12 AND isin NOT GLOB '*[^A-Z0-9]*')",
            name=op.f("ck_instrument_isin_fmt"),
        ),
        sa.CheckConstraint(
            "kind IN ('fund', 'etf', 'etc', 'stock', 'bond', 'pension_plan', 'other')",
            name=op.f("ck_instrument_kind_enum"),
        ),
        sa.CheckConstraint(
            "length(currency) = 3 AND currency NOT GLOB '*[^A-Z]*'",
            name=op.f("ck_instrument_currency_fmt"),
        ),
        sa.CheckConstraint(
            "pricing IN ('auto', 'manual')", name=op.f("ck_instrument_pricing_enum")
        ),
        sa.CheckConstraint(
            "ticker IS NULL OR (length(ticker) BETWEEN 1 AND 20 AND ticker NOT GLOB '*[^A-Z0-9.^=-]*')",
            name=op.f("ck_instrument_ticker_fmt"),
        ),
        sa.CheckConstraint(
            "exchange_mic IS NULL OR length(exchange_mic) = 4", name=op.f("ck_instrument_mic_len")
        ),
        sa.CheckConstraint("length(name) BETWEEN 1 AND 120", name=op.f("ck_instrument_name_len")),
        sa.CheckConstraint(
            "other_code IS NULL OR length(other_code) <= 20",
            name=op.f("ck_instrument_other_code_len"),
        ),
        sa.CheckConstraint("watch IN (0, 1)", name=op.f("ck_instrument_watch_bool")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_instrument")),
        sa.UniqueConstraint("isin", name=op.f("uq_instrument_isin")),
    )
    op.create_index(
        "ux_instrument_ticker",
        "instrument",
        ["ticker"],
        unique=True,
        sqlite_where=sa.text("ticker IS NOT NULL AND exchange_mic IS NULL"),
    )
    op.create_index(
        "ux_instrument_ticker_mic",
        "instrument",
        ["ticker", "exchange_mic"],
        unique=True,
        sqlite_where=sa.text("ticker IS NOT NULL AND exchange_mic IS NOT NULL"),
    )
    op.create_table(
        "setting",
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.CheckConstraint("json_valid(value)", name=op.f("ck_setting_value_json")),
        sa.PrimaryKeyConstraint("key", name=op.f("pk_setting")),
    )
    op.create_table(
        "account",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("institution_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("type", sa.Text(), nullable=False),
        sa.Column("currency", sa.Text(), nullable=False),
        sa.Column("cash_tracking", sa.Boolean(), nullable=False),
        sa.Column("settlement_account_id", sa.Integer(), nullable=True),
        sa.Column("counts_as_liquidity", sa.Boolean(), nullable=False),
        sa.Column("number_hint", sa.Text(), nullable=True),
        sa.Column("opened_on", sa.Date(), nullable=True),
        sa.Column("closed_on", sa.Date(), nullable=True),
        sa.Column("maturity_on", sa.Date(), nullable=True),
        sa.Column("archived_at", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "length(currency) = 3 AND currency NOT GLOB '*[^A-Z]*'",
            name=op.f("ck_account_currency_fmt"),
        ),
        sa.CheckConstraint(
            "maturity_on IS NULL OR type = 'term_deposit'",
            name=op.f("ck_account_maturity_only_deposit"),
        ),
        sa.CheckConstraint(
            "type IN ('current', 'savings', 'credit_card', 'term_deposit', 'brokerage', 'fund_account', 'pension_plan', 'managed_portfolio')",
            name=op.f("ck_account_type_enum"),
        ),
        sa.CheckConstraint(
            "type NOT IN ('current', 'savings', 'term_deposit') OR (cash_tracking = 1 AND settlement_account_id IS NULL)",
            name=op.f("ck_account_own_cash_types"),
        ),
        sa.CheckConstraint("cash_tracking IN (0, 1)", name=op.f("ck_account_cash_tracking_bool")),
        sa.CheckConstraint(
            "closed_on IS NULL OR opened_on IS NULL OR closed_on >= opened_on",
            name=op.f("ck_account_closed_after_opened"),
        ),
        sa.CheckConstraint(
            "counts_as_liquidity IN (0, 1)", name=op.f("ck_account_counts_as_liquidity_bool")
        ),
        sa.CheckConstraint("length(name) BETWEEN 1 AND 80", name=op.f("ck_account_name_len")),
        sa.CheckConstraint(
            "number_hint IS NULL OR length(number_hint) <= 8",
            name=op.f("ck_account_number_hint_len"),
        ),
        sa.CheckConstraint(
            "settlement_account_id IS NULL OR settlement_account_id <> id",
            name=op.f("ck_account_settlement_not_self"),
        ),
        sa.ForeignKeyConstraint(
            ["institution_id"],
            ["institution.id"],
            name=op.f("fk_account_institution_id_institution"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["settlement_account_id"],
            ["account.id"],
            name=op.f("fk_account_settlement_account_id_account"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_account")),
        sa.UniqueConstraint("institution_id", "name", name=op.f("uq_account_institution_id")),
    )
    op.create_index("ix_account_institution", "account", ["institution_id"], unique=False)
    op.create_table(
        "instrument_alias",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("instrument_id", sa.Integer(), nullable=False),
        sa.Column("alias", sa.Text(), nullable=False),
        sa.Column("profile_id", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "length(alias) BETWEEN 1 AND 200", name=op.f("ck_instrument_alias_alias_len")
        ),
        sa.ForeignKeyConstraint(
            ["instrument_id"],
            ["instrument.id"],
            name=op.f("fk_instrument_alias_instrument_id_instrument"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["profile_id"],
            ["import_profile.id"],
            name=op.f("fk_instrument_alias_profile_id_import_profile"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_instrument_alias")),
        sa.UniqueConstraint("alias", "profile_id", name=op.f("uq_instrument_alias_alias")),
    )
    op.create_index(
        "ux_instrument_alias_global",
        "instrument_alias",
        ["alias"],
        unique=True,
        sqlite_where=sa.text("profile_id IS NULL"),
    )
    op.create_table(
        "instrument_price_source",
        sa.Column("instrument_id", sa.Integer(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("provider_symbol", sa.Text(), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("confirmed_at", sa.Text(), nullable=True),
        sa.Column("confirmed_by", sa.Text(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("last_ok_on", sa.Date(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("consecutive_failures", sa.Integer(), server_default="0", nullable=False),
        sa.CheckConstraint(
            "length(provider_symbol) BETWEEN 1 AND 40 AND provider_symbol NOT GLOB '*[^A-Za-z0-9._-]*'",
            name=op.f("ck_instrument_price_source_symbol_fmt"),
        ),
        sa.CheckConstraint(
            "consecutive_failures >= 0", name=op.f("ck_instrument_price_source_failures_nonneg")
        ),
        sa.CheckConstraint(
            "enabled IN (0, 1)", name=op.f("ck_instrument_price_source_enabled_bool")
        ),
        sa.CheckConstraint(
            "last_error IS NULL OR length(last_error) <= 40",
            name=op.f("ck_instrument_price_source_last_error_len"),
        ),
        sa.CheckConstraint(
            "priority BETWEEN 1 AND 9", name=op.f("ck_instrument_price_source_priority_range")
        ),
        sa.ForeignKeyConstraint(
            ["instrument_id"],
            ["instrument.id"],
            name=op.f("fk_instrument_price_source_instrument_id_instrument"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "instrument_id", "provider", name=op.f("pk_instrument_price_source")
        ),
        sa.UniqueConstraint(
            "instrument_id", "priority", name=op.f("uq_instrument_price_source_instrument_id")
        ),
    )
    op.create_index(
        "ix_instrument_price_source_provider", "instrument_price_source", ["provider"], unique=False
    )
    op.create_table(
        "planned_expense",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("amount", sa.Text(), nullable=False),
        sa.Column("currency", sa.Text(), nullable=False),
        sa.Column("first_due", sa.Date(), nullable=False),
        sa.Column("recurrence", sa.Text(), nullable=False),
        sa.Column("until", sa.Date(), nullable=True),
        sa.Column("holder_id", sa.Integer(), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "length(currency) = 3 AND currency NOT GLOB '*[^A-Z]*'",
            name=op.f("ck_planned_expense_currency_fmt"),
        ),
        sa.CheckConstraint(
            "recurrence IN ('none', 'monthly', 'quarterly', 'semiannual', 'yearly')",
            name=op.f("ck_planned_expense_recurrence_enum"),
        ),
        sa.CheckConstraint("CAST(amount AS REAL) > 0", name=op.f("ck_planned_expense_amount_pos")),
        sa.CheckConstraint("active IN (0, 1)", name=op.f("ck_planned_expense_active_bool")),
        sa.CheckConstraint(
            "length(name) BETWEEN 1 AND 80", name=op.f("ck_planned_expense_name_len")
        ),
        sa.CheckConstraint(
            "until IS NULL OR until >= first_due", name=op.f("ck_planned_expense_until_after_first")
        ),
        sa.ForeignKeyConstraint(
            ["holder_id"],
            ["holder.id"],
            name=op.f("fk_planned_expense_holder_id_holder"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_planned_expense")),
    )
    op.create_table(
        "user_session",
        sa.Column("token_sha256", sa.Text(), nullable=False),
        sa.Column("public_id", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("last_seen_at", sa.Text(), nullable=False),
        sa.Column("reauth_at", sa.Text(), nullable=True),
        sa.Column("idle_expires_at", sa.Text(), nullable=False),
        sa.Column("absolute_expires_at", sa.Text(), nullable=False),
        sa.Column("user_agent_family", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "length(public_id) = 32 AND public_id NOT GLOB '*[^0-9a-f]*'",
            name=op.f("ck_user_session_public_id_fmt"),
        ),
        sa.CheckConstraint(
            "length(token_sha256) = 64 AND token_sha256 NOT GLOB '*[^0-9a-f]*'",
            name=op.f("ck_user_session_token_fmt"),
        ),
        sa.CheckConstraint(
            "user_agent_family IS NULL OR length(user_agent_family) <= 40",
            name=op.f("ck_user_session_ua_len"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["app_user.id"],
            name=op.f("fk_user_session_user_id_app_user"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("token_sha256", name=op.f("pk_user_session")),
        sa.UniqueConstraint("public_id", name=op.f("uq_user_session_public_id")),
    )
    op.create_index(
        "ix_user_session_absolute_expires", "user_session", ["absolute_expires_at"], unique=False
    )
    op.create_index("ix_user_session_user", "user_session", ["user_id"], unique=False)
    op.create_table(
        "account_alias",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("alias", sa.Text(), nullable=False),
        sa.Column("profile_id", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "length(alias) BETWEEN 1 AND 200", name=op.f("ck_account_alias_alias_len")
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["account.id"],
            name=op.f("fk_account_alias_account_id_account"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["profile_id"],
            ["import_profile.id"],
            name=op.f("fk_account_alias_profile_id_import_profile"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_account_alias")),
        sa.UniqueConstraint("alias", "profile_id", name=op.f("uq_account_alias_alias")),
    )
    op.create_index(
        "ux_account_alias_global",
        "account_alias",
        ["alias"],
        unique=True,
        sqlite_where=sa.text("profile_id IS NULL"),
    )
    op.create_table(
        "account_holder",
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("holder_id", sa.Integer(), nullable=False),
        sa.Column("share_pct", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "CAST(share_pct AS REAL) > 0 AND CAST(share_pct AS REAL) <= 100",
            name=op.f("ck_account_holder_share_range"),
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["account.id"],
            name=op.f("fk_account_holder_account_id_account"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["holder_id"],
            ["holder.id"],
            name=op.f("fk_account_holder_holder_id_holder"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("account_id", "holder_id", name=op.f("pk_account_holder")),
    )
    op.create_table(
        "daily_account_value",
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("on_date", sa.Date(), nullable=False),
        sa.Column("value_base", sa.Text(), nullable=False),
        sa.Column("cost_base", sa.Text(), nullable=False),
        sa.Column("flags", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["account.id"],
            name=op.f("fk_daily_account_value_account_id_account"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("account_id", "on_date", name=op.f("pk_daily_account_value")),
    )
    op.create_table(
        "daily_flow",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("on_date", sa.Date(), nullable=False),
        sa.Column("from_account_id", sa.Integer(), nullable=True),
        sa.Column("to_account_id", sa.Integer(), nullable=True),
        sa.Column("value_base", sa.Text(), nullable=False),
        sa.CheckConstraint("CAST(value_base AS REAL) > 0", name=op.f("ck_daily_flow_value_pos")),
        sa.CheckConstraint(
            "from_account_id IS NOT NULL OR to_account_id IS NOT NULL",
            name=op.f("ck_daily_flow_has_account"),
        ),
        sa.CheckConstraint(
            "from_account_id IS NOT to_account_id", name=op.f("ck_daily_flow_distinct_accounts")
        ),
        sa.ForeignKeyConstraint(
            ["from_account_id"],
            ["account.id"],
            name=op.f("fk_daily_flow_from_account_id_account"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["to_account_id"],
            ["account.id"],
            name=op.f("fk_daily_flow_to_account_id_account"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_daily_flow")),
    )
    op.create_table(
        "import_batch",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("profile_id", sa.Integer(), nullable=True),
        sa.Column("profile_sha256", sa.Text(), nullable=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=True),
        sa.Column("file_sha256", sa.Text(), nullable=False),
        sa.Column("file_name", sa.Text(), nullable=False),
        sa.Column("file_size", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("counts", sa.Text(), nullable=False),
        sa.Column("created_by", sa.Text(), nullable=False),
        sa.Column("committed_at", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "kind IN ('transactions', 'positions', 'cash', 'portfolio', 'prices')",
            name=op.f("ck_import_batch_kind_enum"),
        ),
        sa.CheckConstraint(
            "length(file_sha256) = 64 AND file_sha256 NOT GLOB '*[^0-9a-f]*'",
            name=op.f("ck_import_batch_file_sha_fmt"),
        ),
        sa.CheckConstraint(
            "profile_sha256 IS NULL OR (length(profile_sha256) = 64 AND profile_sha256 NOT GLOB '*[^0-9a-f]*')",
            name=op.f("ck_import_batch_profile_sha_fmt"),
        ),
        sa.CheckConstraint(
            "source IN ('profile', 'portfolio_performance', 'price_csv')",
            name=op.f("ck_import_batch_source_enum"),
        ),
        sa.CheckConstraint(
            "status IN ('preview', 'committed', 'discarded', 'rolled_back', 'expired')",
            name=op.f("ck_import_batch_status_enum"),
        ),
        sa.CheckConstraint("file_size >= 0", name=op.f("ck_import_batch_file_size_nonneg")),
        sa.CheckConstraint("json_valid(counts)", name=op.f("ck_import_batch_counts_json")),
        sa.CheckConstraint(
            "length(file_name) BETWEEN 1 AND 255", name=op.f("ck_import_batch_file_name_len")
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["account.id"],
            name=op.f("fk_import_batch_account_id_account"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["profile_id"],
            ["import_profile.id"],
            name=op.f("fk_import_batch_profile_id_import_profile"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_import_batch")),
    )
    op.create_index("ix_import_batch_file_sha256", "import_batch", ["file_sha256"], unique=False)
    op.create_index(
        "ix_import_batch_status_created", "import_batch", ["status", "created_at"], unique=False
    )
    op.create_table(
        "import_row",
        sa.Column("batch_id", sa.Integer(), nullable=False),
        sa.Column("sheet_index", sa.Integer(), nullable=False),
        sa.Column("row_number", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("payload", sa.Text(), nullable=True),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("error_field", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "status IN ('ok', 'duplicate', 'skipped', 'ignored', 'error')",
            name=op.f("ck_import_row_status_enum"),
        ),
        sa.CheckConstraint(
            "payload IS NULL OR json_valid(payload)", name=op.f("ck_import_row_payload_json")
        ),
        sa.ForeignKeyConstraint(
            ["batch_id"],
            ["import_batch.id"],
            name=op.f("fk_import_row_batch_id_import_batch"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "batch_id", "sheet_index", "row_number", name=op.f("pk_import_row")
        ),
    )
    op.create_table(
        "movement",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("instrument_id", sa.Integer(), nullable=True),
        sa.Column("type", sa.Text(), nullable=False),
        sa.Column("trade_date", sa.Date(), nullable=False),
        sa.Column("value_date", sa.Date(), nullable=True),
        sa.Column("seq", sa.Integer(), server_default="0", nullable=False),
        sa.Column("units", sa.Text(), nullable=True),
        sa.Column("price", sa.Text(), nullable=True),
        sa.Column("amount", sa.Text(), nullable=False),
        sa.Column("currency", sa.Text(), nullable=False),
        sa.Column("amount_base", sa.Text(), nullable=True),
        sa.Column("cash_account_id", sa.Integer(), nullable=True),
        sa.Column("fee", sa.Text(), nullable=True),
        sa.Column("tax", sa.Text(), nullable=True),
        sa.Column("cost_override", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("counterparty", sa.Text(), nullable=True),
        sa.Column("external_id", sa.Text(), nullable=True),
        sa.Column("dedupe_key", sa.Text(), nullable=True),
        sa.Column("transfer_peer_id", sa.Integer(), nullable=True),
        sa.Column("import_batch_id", sa.Integer(), nullable=True),
        sa.Column("origin", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "dedupe_key IS NULL OR (length(dedupe_key) = 64 AND dedupe_key NOT GLOB '*[^0-9a-f]*')",
            name=op.f("ck_movement_dedupe_key_fmt"),
        ),
        sa.CheckConstraint(
            "length(currency) = 3 AND currency NOT GLOB '*[^A-Z]*'",
            name=op.f("ck_movement_currency_fmt"),
        ),
        sa.CheckConstraint(
            "origin IN ('manual', 'profile', 'portfolio_performance', 'reconciliation')",
            name=op.f("ck_movement_origin_enum"),
        ),
        sa.CheckConstraint(
            "type IN ('contribution', 'withdrawal', 'buy', 'sell', 'transfer_in', 'transfer_out', 'dividend', 'interest', 'fee', 'tax', 'adjustment')",
            name=op.f("ck_movement_type_enum"),
        ),
        sa.CheckConstraint(
            "cost_override IS NULL OR CAST(cost_override AS REAL) >= 0",
            name=op.f("ck_movement_cost_override_nonneg"),
        ),
        sa.CheckConstraint(
            "counterparty IS NULL OR length(counterparty) <= 120",
            name=op.f("ck_movement_counterparty_len"),
        ),
        sa.CheckConstraint(
            "description IS NULL OR length(description) <= 200",
            name=op.f("ck_movement_description_len"),
        ),
        sa.CheckConstraint(
            "external_id IS NULL OR length(external_id) <= 100",
            name=op.f("ck_movement_external_id_len"),
        ),
        sa.CheckConstraint(
            "fee IS NULL OR CAST(fee AS REAL) >= 0", name=op.f("ck_movement_fee_nonneg")
        ),
        sa.CheckConstraint(
            "price IS NULL OR CAST(price AS REAL) > 0", name=op.f("ck_movement_price_pos")
        ),
        sa.CheckConstraint("seq >= 0", name=op.f("ck_movement_seq_nonneg")),
        sa.CheckConstraint(
            "tax IS NULL OR CAST(tax AS REAL) >= 0", name=op.f("ck_movement_tax_nonneg")
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["account.id"],
            name=op.f("fk_movement_account_id_account"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["cash_account_id"],
            ["account.id"],
            name=op.f("fk_movement_cash_account_id_account"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["import_batch_id"],
            ["import_batch.id"],
            name=op.f("fk_movement_import_batch_id_import_batch"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["instrument_id"],
            ["instrument.id"],
            name=op.f("fk_movement_instrument_id_instrument"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["transfer_peer_id"],
            ["movement.id"],
            name=op.f("fk_movement_transfer_peer_id_movement"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_movement")),
        sa.UniqueConstraint("transfer_peer_id", name=op.f("uq_movement_transfer_peer_id")),
        sqlite_autoincrement=True,
    )
    op.create_index(
        "ix_movement_account_date", "movement", ["account_id", "trade_date", "seq"], unique=False
    )
    op.create_index("ix_movement_batch", "movement", ["import_batch_id"], unique=False)
    op.create_index(
        "ix_movement_instrument_date", "movement", ["instrument_id", "trade_date"], unique=False
    )
    op.create_index(
        "ux_movement_dedupe",
        "movement",
        ["account_id", "dedupe_key"],
        unique=True,
        sqlite_where=sa.text("dedupe_key IS NOT NULL"),
    )
    op.create_table(
        "position_snapshot",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("as_of", sa.Date(), nullable=False),
        sa.Column("complete", sa.Boolean(), nullable=False),
        sa.Column("import_batch_id", sa.Integer(), nullable=True),
        sa.Column("reviewed_at", sa.Text(), nullable=True),
        sa.CheckConstraint("complete IN (0, 1)", name=op.f("ck_position_snapshot_complete_bool")),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["account.id"],
            name=op.f("fk_position_snapshot_account_id_account"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["import_batch_id"],
            ["import_batch.id"],
            name=op.f("fk_position_snapshot_import_batch_id_import_batch"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_position_snapshot")),
    )
    op.create_index(
        "ix_position_snapshot_account_asof",
        "position_snapshot",
        ["account_id", "as_of"],
        unique=False,
    )
    op.create_index(
        "ux_position_snapshot_batch",
        "position_snapshot",
        ["account_id", "as_of", "import_batch_id"],
        unique=True,
        sqlite_where=sa.text("import_batch_id IS NOT NULL"),
    )
    op.create_index(
        "ux_position_snapshot_manual",
        "position_snapshot",
        ["account_id", "as_of"],
        unique=True,
        sqlite_where=sa.text("import_batch_id IS NULL"),
    )
    op.create_table(
        "price",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("instrument_id", sa.Integer(), nullable=False),
        sa.Column("on_date", sa.Date(), nullable=False),
        sa.Column("price", sa.Text(), nullable=False),
        sa.Column("currency", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=True),
        sa.Column("needs_review", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("import_batch_id", sa.Integer(), nullable=True),
        sa.Column("fetched_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "length(currency) = 3 AND currency NOT GLOB '*[^A-Z]*'",
            name=op.f("ck_price_currency_fmt"),
        ),
        sa.CheckConstraint(
            "source IN ('manual', 'csv', 'import', 'provider')", name=op.f("ck_price_source_enum")
        ),
        sa.CheckConstraint("CAST(price AS REAL) > 0", name=op.f("ck_price_price_pos")),
        sa.CheckConstraint("needs_review IN (0, 1)", name=op.f("ck_price_needs_review_bool")),
        sa.ForeignKeyConstraint(
            ["import_batch_id"],
            ["import_batch.id"],
            name=op.f("fk_price_import_batch_id_import_batch"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["instrument_id"],
            ["instrument.id"],
            name=op.f("fk_price_instrument_id_instrument"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_price")),
        sa.UniqueConstraint("instrument_id", "on_date", name=op.f("uq_price_instrument_id")),
        sqlite_autoincrement=True,
    )
    op.create_table(
        "declared_position",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("snapshot_id", sa.Integer(), nullable=False),
        sa.Column("instrument_id", sa.Integer(), nullable=True),
        sa.Column("units", sa.Text(), nullable=True),
        sa.Column("price", sa.Text(), nullable=True),
        sa.Column("price_date", sa.Date(), nullable=True),
        sa.Column("value", sa.Text(), nullable=True),
        sa.Column("cost", sa.Text(), nullable=True),
        sa.Column("currency", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "length(currency) = 3 AND currency NOT GLOB '*[^A-Z]*'",
            name=op.f("ck_declared_position_currency_fmt"),
        ),
        sa.CheckConstraint(
            "units IS NOT NULL OR value IS NOT NULL",
            name=op.f("ck_declared_position_units_or_value"),
        ),
        sa.CheckConstraint(
            "units IS NULL OR CAST(units AS REAL) >= 0",
            name=op.f("ck_declared_position_units_nonneg"),
        ),
        sa.ForeignKeyConstraint(
            ["instrument_id"],
            ["instrument.id"],
            name=op.f("fk_declared_position_instrument_id_instrument"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["snapshot_id"],
            ["position_snapshot.id"],
            name=op.f("fk_declared_position_snapshot_id_position_snapshot"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_declared_position")),
    )
    op.create_index(
        "ux_declared_position_cash",
        "declared_position",
        ["snapshot_id", "currency"],
        unique=True,
        sqlite_where=sa.text("instrument_id IS NULL"),
    )
    op.create_index(
        "ux_declared_position_instrument",
        "declared_position",
        ["snapshot_id", "instrument_id"],
        unique=True,
        sqlite_where=sa.text("instrument_id IS NOT NULL"),
    )

    # Expression indexes: Alembic cannot render/compare them for SQLite, so they are explicit.
    op.create_index(
        "ux_institution_name_lower", "institution", [sa.text("lower(name)")], unique=True
    )
    op.create_index(
        "ux_daily_flow_key",
        "daily_flow",
        ["on_date", sa.text("coalesce(from_account_id, 0)"), sa.text("coalesce(to_account_id, 0)")],
        unique=True,
    )


def downgrade() -> None:
    op.drop_table("declared_position")
    op.drop_table("price")
    op.drop_table("position_snapshot")
    op.drop_table("movement")
    op.drop_table("import_row")
    op.drop_table("import_batch")
    op.drop_table("daily_flow")
    op.drop_table("daily_account_value")
    op.drop_table("account_holder")
    op.drop_table("account_alias")
    op.drop_table("user_session")
    op.drop_table("planned_expense")
    op.drop_table("instrument_price_source")
    op.drop_table("instrument_alias")
    op.drop_table("account")
    op.drop_table("setting")
    op.drop_table("instrument")
    op.drop_table("institution")
    op.drop_table("import_profile")
    op.drop_table("holder")
    op.drop_table("ha_user")
    op.drop_table("fx_rate")
    op.drop_table("audit_log")
    op.drop_table("app_user")
