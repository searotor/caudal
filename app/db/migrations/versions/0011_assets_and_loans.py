"""house price indices, assets, loans and loan payment links (SPEC 4.2; phase 8c)

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-22

Adds tables and the first-level category `expense.loan_interest`. Block T (SPEC 6.8.10) also adds
`movement.transfer_value`, rebuilds `movement_match` (same rows and ids, new columns and CHECKs)
and creates `movement_match_leg`.
Downgrade is **lossy**: assets, loans and indices are removed, and so are the security transfer
groups (their `cost_override` is restored) and the declared transfer values. It **refuses**
while `expense.loan_interest` is in use (a movement, planned item, rule or subcategory), so
no category a user chose is lost without notice.
"""

from __future__ import annotations

import json

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

# Orden HAC/1501/2025 (BOE-A-2025-26357), anexo IV: vehicles by years of use, «more than k years».
_NORM = "Orden HAC/1501/2025, anexo IV"
_VALID_FROM = 2026
_VEHICLE_AGE: tuple[tuple[int, int], ...] = (
    (0, 100),
    (1, 84),
    (2, 67),
    (3, 56),
    (4, 47),
    (5, 39),
    (6, 34),
    (7, 28),
    (8, 24),
    (9, 19),
    (10, 17),
    (11, 13),
    (12, 10),
)
_TABLES: tuple[str, ...] = (
    "value_series",
    "value_index",
    "depreciation_table",
    "asset",
    "asset_holder",
    "asset_valuation",
    "loan",
    "loan_holder",
    "loan_asset",
    "loan_rate_period",
    "loan_event",
    "loan_payment_link",
)


_MATCH_KINDS_OLD = "kind IN ('transfer', 'charge')"
_MATCH_KINDS_NEW = "kind IN ('transfer', 'charge', 'security_transfer')"
_GROUP_CHECKS: tuple[tuple[str, str], ...] = (
    ("shape_enum", "shape IS NULL OR shape IN ('one_to_many', 'many_to_one')"),
    (
        "quality_enum",
        "quality IS NULL OR quality IN ('exact', 'near', 'estimated', 'cross', 'manual')",
    ),
    (
        "compare_currency_fmt",
        "compare_currency IS NULL OR (length(compare_currency) = 3"
        " AND compare_currency NOT GLOB '*[^A-Z]*')",
    ),
    (
        "legs_key_fmt",
        "legs_key IS NULL OR (length(legs_key) = 64 AND legs_key NOT GLOB '*[^0-9a-f]*')",
    ),
    (
        "group_fields",
        "(kind = 'security_transfer') = (shape IS NOT NULL)"
        " AND (kind = 'security_transfer') = (quality IS NOT NULL)"
        " AND (kind = 'security_transfer') = (legs_key IS NOT NULL)",
    ),
    ("group_no_second", "kind <> 'security_transfer' OR (second_id IS NULL AND action IS NULL)"),
    (
        "group_applied_values",
        "NOT (kind = 'security_transfer' AND status = 'applied') OR"
        " (compare_currency IS NOT NULL AND residual IS NOT NULL AND original IS NOT NULL)",
    ),
)
_GROUP_COLUMNS: tuple[str, ...] = ("shape", "quality", "compare_currency", "residual", "legs_key")


def _upgrade_block_t() -> None:
    # ADD COLUMN with a column CHECK: no rebuild of `movement` (its self reference and its
    # expression index would be lost, see 0003).
    op.execute(
        "ALTER TABLE movement ADD COLUMN transfer_value TEXT"
        " CONSTRAINT ck_movement_transfer_value_pos"
        " CHECK (transfer_value IS NULL OR CAST(transfer_value AS REAL) > 0)"
    )
    # Nothing references movement_match yet, so rebuilding it loses nothing.
    with op.batch_alter_table(
        "movement_match", recreate="always", table_kwargs={"sqlite_autoincrement": True}
    ) as batch:
        batch.drop_constraint(op.f("ck_movement_match_kind_enum"), type_="check")
        batch.create_check_constraint(op.f("ck_movement_match_kind_enum"), _MATCH_KINDS_NEW)
        for name in _GROUP_COLUMNS:
            batch.add_column(sa.Column(name, sa.Text(), nullable=True))
        for name, condition in _GROUP_CHECKS:
            batch.create_check_constraint(op.f(f"ck_movement_match_{name}"), condition)
    op.create_index(
        "ux_match_group_applied",
        "movement_match",
        ["first_id"],
        unique=True,
        sqlite_where=sa.text("kind = 'security_transfer' AND status = 'applied'"),
    )
    op.create_index(
        "ux_match_group_dismissed",
        "movement_match",
        ["first_id", "legs_key"],
        unique=True,
        sqlite_where=sa.text("kind = 'security_transfer' AND status = 'dismissed'"),
    )
    op.create_table(
        "movement_match_leg",
        sa.Column("match_id", sa.Integer(), nullable=False),
        sa.Column("movement_id", sa.Integer(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("weight", sa.Text(), nullable=False),
        sa.Column("value_source", sa.Text(), nullable=False),
        sa.CheckConstraint("role IN ('out', 'in')", name=op.f("ck_movement_match_leg_role_enum")),
        sa.CheckConstraint(
            "ordinal BETWEEN 0 AND 12", name=op.f("ck_movement_match_leg_ordinal_range")
        ),
        sa.CheckConstraint(
            "CAST(weight AS REAL) > 0", name=op.f("ck_movement_match_leg_weight_pos")
        ),
        sa.CheckConstraint(
            "value_source IN ('declared', 'estimated')",
            name=op.f("ck_movement_match_leg_value_source_enum"),
        ),
        sa.ForeignKeyConstraint(
            ["match_id"],
            ["movement_match.id"],
            name=op.f("fk_movement_match_leg_match_id_movement_match"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["movement_id"],
            ["movement.id"],
            name=op.f("fk_movement_match_leg_movement_id_movement"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("match_id", "movement_id", name=op.f("pk_movement_match_leg")),
        sa.UniqueConstraint("match_id", "ordinal", name=op.f("uq_movement_match_leg_match_id")),
    )
    op.create_index("ux_match_leg_movement", "movement_match_leg", ["movement_id"], unique=True)


def _downgrade_block_t() -> None:
    bind = op.get_bind()
    applied = bind.execute(
        sa.text(
            "SELECT original FROM movement_match"
            " WHERE kind = 'security_transfer' AND status = 'applied'"
        )
    ).all()
    for (original,) in applied:
        for leg in json.loads(original).get("group", []):
            bind.execute(
                sa.text("UPDATE movement SET cost_override = :cost WHERE id = :id"),
                {"cost": leg["cost_override"], "id": leg["id"]},
            )
    op.drop_table("movement_match_leg")
    op.execute("DELETE FROM movement_match WHERE kind = 'security_transfer'")
    op.drop_index("ux_match_group_dismissed", table_name="movement_match")
    op.drop_index("ux_match_group_applied", table_name="movement_match")
    with op.batch_alter_table(
        "movement_match", recreate="always", table_kwargs={"sqlite_autoincrement": True}
    ) as batch:
        for name, _condition in _GROUP_CHECKS:
            batch.drop_constraint(op.f(f"ck_movement_match_{name}"), type_="check")
        batch.drop_constraint(op.f("ck_movement_match_kind_enum"), type_="check")
        batch.create_check_constraint(op.f("ck_movement_match_kind_enum"), _MATCH_KINDS_OLD)
        for name in _GROUP_COLUMNS:
            batch.drop_column(name)
    op.execute("ALTER TABLE movement DROP COLUMN transfer_value")


def upgrade() -> None:
    _upgrade_block_t()
    op.create_table(
        "value_series",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("frequency", sa.Text(), nullable=False),
        sa.Column("active", sa.Boolean(), server_default="1", nullable=False),
        sa.Column("confirmed_at", sa.Text(), nullable=False),
        sa.Column("confirmed_by", sa.Text(), nullable=False),
        sa.Column("last_ok_on", sa.Date(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "frequency IN ('monthly', 'quarterly')", name=op.f("ck_value_series_frequency_enum")
        ),
        sa.CheckConstraint(
            "source IN ('ine', 'eurostat', 'fhfa', 'manual')",
            name=op.f("ck_value_series_source_enum"),
        ),
        sa.CheckConstraint("active IN (0, 1)", name=op.f("ck_value_series_active_bool")),
        sa.CheckConstraint("length(code) BETWEEN 1 AND 60", name=op.f("ck_value_series_code_len")),
        sa.CheckConstraint("length(name) BETWEEN 1 AND 200", name=op.f("ck_value_series_name_len")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_value_series")),
        sa.UniqueConstraint("source", "code", name=op.f("uq_value_series_source")),
    )
    op.create_index("ix_value_series_source", "value_series", ["source", "active"], unique=False)
    op.create_table(
        "value_index",
        sa.Column("series_id", sa.Integer(), nullable=False),
        sa.Column("on_date", sa.Date(), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("origin", sa.Text(), nullable=False),
        sa.Column("needs_review", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("fetched_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "origin IN ('download', 'manual', 'csv')", name=op.f("ck_value_index_origin_enum")
        ),
        sa.CheckConstraint("strftime('%d', on_date) = '01'", name=op.f("ck_value_index_day_first")),
        sa.CheckConstraint("CAST(value AS REAL) > 0", name=op.f("ck_value_index_value_pos")),
        sa.CheckConstraint("needs_review IN (0, 1)", name=op.f("ck_value_index_needs_review_bool")),
        sa.ForeignKeyConstraint(
            ["series_id"],
            ["value_series.id"],
            name=op.f("fk_value_index_series_id_value_series"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("series_id", "on_date", name=op.f("pk_value_index")),
    )
    op.create_table(
        "depreciation_table",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("table_key", sa.Text(), nullable=False),
        sa.Column("norm", sa.Text(), nullable=False),
        sa.Column("valid_from_year", sa.Integer(), nullable=False),
        sa.Column("min_years", sa.Integer(), nullable=False),
        sa.Column("pct", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "length(table_key) BETWEEN 1 AND 40 AND table_key NOT GLOB '*[^a-z0-9_]*'",
            name=op.f("ck_depreciation_table_table_key_fmt"),
        ),
        sa.CheckConstraint(
            "CAST(pct AS REAL) > 0 AND CAST(pct AS REAL) <= 100",
            name=op.f("ck_depreciation_table_pct_range"),
        ),
        sa.CheckConstraint("length(norm) <= 120", name=op.f("ck_depreciation_table_norm_len")),
        sa.CheckConstraint(
            "min_years BETWEEN 0 AND 50", name=op.f("ck_depreciation_table_min_years_range")
        ),
        sa.CheckConstraint(
            "valid_from_year BETWEEN 1990 AND 2100", name=op.f("ck_depreciation_table_year_range")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_depreciation_table")),
        sa.UniqueConstraint(
            "table_key",
            "valid_from_year",
            "min_years",
            name=op.f("uq_depreciation_table_table_key"),
        ),
    )
    op.create_table(
        "asset",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("asset_class", sa.Text(), nullable=False),
        sa.Column("subtype", sa.Text(), nullable=False),
        sa.Column("currency", sa.Text(), nullable=False),
        sa.Column("acquired_on", sa.Date(), nullable=False),
        sa.Column("acquisition_price", sa.Text(), nullable=True),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("series_id", sa.Integer(), nullable=True),
        sa.Column("table_key", sa.Text(), nullable=True),
        sa.Column("use_start_on", sa.Date(), nullable=True),
        sa.Column("reference_price", sa.Text(), nullable=True),
        sa.Column("annual_rate_pct", sa.Text(), nullable=True),
        sa.Column("sold_on", sa.Date(), nullable=True),
        sa.Column("sale_price", sa.Text(), nullable=True),
        sa.Column("archived_at", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "(model = 'age_table') = (table_key IS NOT NULL)", name=op.f("ck_asset_table_iff_age")
        ),
        sa.CheckConstraint(
            "(model = 'fixed_rate') = (annual_rate_pct IS NOT NULL)",
            name=op.f("ck_asset_rate_iff_fixed"),
        ),
        sa.CheckConstraint(
            "(model = 'index') = (series_id IS NOT NULL)", name=op.f("ck_asset_series_iff_index")
        ),
        sa.CheckConstraint(
            "asset_class IN ('real_estate', 'vehicle', 'other')",
            name=op.f("ck_asset_asset_class_enum"),
        ),
        sa.CheckConstraint(
            "length(currency) = 3 AND currency NOT GLOB '*[^A-Z]*'",
            name=op.f("ck_asset_currency_fmt"),
        ),
        sa.CheckConstraint(
            "model IN ('index', 'age_table', 'fixed_rate', 'none')",
            name=op.f("ck_asset_model_enum"),
        ),
        sa.CheckConstraint(
            "reference_price IS NULL OR (model = 'age_table' AND CAST(reference_price AS REAL) > 0)",
            name=op.f("ck_asset_reference_only_age"),
        ),
        sa.CheckConstraint(
            "subtype IN ('home', 'second_home', 'commercial', 'garage', 'storage', 'land', 'car', 'motorcycle', 'boat', 'other')",
            name=op.f("ck_asset_subtype_enum"),
        ),
        sa.CheckConstraint(
            "use_start_on IS NULL OR model = 'age_table'", name=op.f("ck_asset_use_start_only_age")
        ),
        sa.CheckConstraint(
            "acquisition_price IS NULL OR CAST(acquisition_price AS REAL) > 0",
            name=op.f("ck_asset_price_pos"),
        ),
        sa.CheckConstraint("length(name) BETWEEN 1 AND 80", name=op.f("ck_asset_name_len")),
        sa.CheckConstraint(
            "sale_price IS NULL OR (sold_on IS NOT NULL AND CAST(sale_price AS REAL) > 0)",
            name=op.f("ck_asset_sale_price_needs_sale"),
        ),
        sa.CheckConstraint(
            "sold_on IS NULL OR sold_on >= acquired_on", name=op.f("ck_asset_sold_after_acquired")
        ),
        sa.ForeignKeyConstraint(
            ["series_id"],
            ["value_series.id"],
            name=op.f("fk_asset_series_id_value_series"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_asset")),
    )
    op.create_index("ux_asset_name", "asset", [sa.text("lower(name)")], unique=True)
    op.create_table(
        "asset_holder",
        sa.Column("asset_id", sa.Integer(), nullable=False),
        sa.Column("holder_id", sa.Integer(), nullable=False),
        sa.Column("share_pct", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "CAST(share_pct AS REAL) > 0 AND CAST(share_pct AS REAL) <= 100",
            name=op.f("ck_asset_holder_share_range"),
        ),
        sa.ForeignKeyConstraint(
            ["asset_id"],
            ["asset.id"],
            name=op.f("fk_asset_holder_asset_id_asset"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["holder_id"],
            ["holder.id"],
            name=op.f("fk_asset_holder_holder_id_holder"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("asset_id", "holder_id", name=op.f("pk_asset_holder")),
    )
    op.create_table(
        "asset_valuation",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("asset_id", sa.Integer(), nullable=False),
        sa.Column("on_date", sa.Date(), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("origin", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "origin IN ('appraisal', 'transaction', 'own_estimate')",
            name=op.f("ck_asset_valuation_origin_enum"),
        ),
        sa.CheckConstraint("CAST(value AS REAL) > 0", name=op.f("ck_asset_valuation_value_pos")),
        sa.ForeignKeyConstraint(
            ["asset_id"],
            ["asset.id"],
            name=op.f("fk_asset_valuation_asset_id_asset"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_asset_valuation")),
        sa.UniqueConstraint("asset_id", "on_date", name=op.f("uq_asset_valuation_asset_id")),
    )
    op.create_table(
        "loan",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("currency", sa.Text(), nullable=False),
        sa.Column("principal", sa.Text(), nullable=False),
        sa.Column("signed_on", sa.Date(), nullable=False),
        sa.Column("first_payment_on", sa.Date(), nullable=False),
        sa.Column("n_payments", sa.Integer(), nullable=False),
        sa.Column("frequency", sa.Text(), nullable=False),
        sa.Column("system", sa.Text(), nullable=False),
        sa.Column("day_count", sa.Text(), server_default="30_360", nullable=False),
        sa.Column("rate_type", sa.Text(), nullable=False),
        sa.Column("initial_rate_pct", sa.Text(), nullable=False),
        sa.Column("spread_pct", sa.Text(), nullable=True),
        sa.Column("fixed_months", sa.Integer(), nullable=True),
        sa.Column("review_months", sa.Integer(), nullable=True),
        sa.Column("floor_pct", sa.Text(), nullable=True),
        sa.Column("cap_pct", sa.Text(), nullable=True),
        sa.Column("arm_initial_cap_pct", sa.Text(), nullable=True),
        sa.Column("arm_periodic_cap_pct", sa.Text(), nullable=True),
        sa.Column("arm_lifetime_cap_pct", sa.Text(), nullable=True),
        sa.Column("charge_account_id", sa.Integer(), nullable=True),
        sa.Column("opening_fee", sa.Text(), nullable=True),
        sa.Column("review_notice_days", sa.Integer(), nullable=True),
        sa.Column("include_in_forecast", sa.Boolean(), server_default="1", nullable=False),
        sa.Column("archived_at", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "(rate_type <> 'fixed') = (fixed_months IS NOT NULL)",
            name=op.f("ck_loan_fixed_months_iff_reviewed"),
        ),
        sa.CheckConstraint(
            "(rate_type <> 'fixed') = (review_months IS NOT NULL)",
            name=op.f("ck_loan_review_months_iff_reviewed"),
        ),
        sa.CheckConstraint(
            "(rate_type <> 'fixed') = (spread_pct IS NOT NULL)",
            name=op.f("ck_loan_spread_iff_reviewed"),
        ),
        sa.CheckConstraint(
            "(system = 'us_arm') = (arm_initial_cap_pct IS NOT NULL) AND (system = 'us_arm') = (arm_periodic_cap_pct IS NOT NULL) AND (system = 'us_arm') = (arm_lifetime_cap_pct IS NOT NULL)",
            name=op.f("ck_loan_arm_caps_iff_arm"),
        ),
        sa.CheckConstraint(
            "cap_pct IS NULL OR rate_type <> 'fixed'", name=op.f("ck_loan_cap_only_reviewed")
        ),
        sa.CheckConstraint(
            "day_count IN ('30_360', 'act_365', 'act_360')", name=op.f("ck_loan_day_count_enum")
        ),
        sa.CheckConstraint(
            "fixed_months IS NULL OR (fixed_months >= 0 AND (rate_type <> 'mixed' OR fixed_months > 0))",
            name=op.f("ck_loan_fixed_months_range"),
        ),
        sa.CheckConstraint(
            "floor_pct IS NULL OR rate_type <> 'fixed'", name=op.f("ck_loan_floor_only_reviewed")
        ),
        sa.CheckConstraint(
            "frequency IN ('monthly', 'quarterly', 'semiannual', 'annual')",
            name=op.f("ck_loan_frequency_enum"),
        ),
        sa.CheckConstraint(
            "length(currency) = 3 AND currency NOT GLOB '*[^A-Z]*'",
            name=op.f("ck_loan_currency_fmt"),
        ),
        sa.CheckConstraint(
            "purpose IN ('mortgage', 'vehicle', 'personal', 'other')",
            name=op.f("ck_loan_purpose_enum"),
        ),
        sa.CheckConstraint(
            "rate_type IN ('fixed', 'variable', 'mixed')", name=op.f("ck_loan_rate_type_enum")
        ),
        sa.CheckConstraint(
            "system IN ('french', 'german', 'bullet', 'us_fixed', 'us_arm')",
            name=op.f("ck_loan_system_enum"),
        ),
        sa.CheckConstraint("CAST(principal AS REAL) > 0", name=op.f("ck_loan_principal_pos")),
        sa.CheckConstraint("include_in_forecast IN (0, 1)", name=op.f("ck_loan_include_bool")),
        sa.CheckConstraint("length(name) BETWEEN 1 AND 80", name=op.f("ck_loan_name_len")),
        sa.CheckConstraint("n_payments BETWEEN 1 AND 600", name=op.f("ck_loan_n_payments_range")),
        sa.CheckConstraint(
            "opening_fee IS NULL OR CAST(opening_fee AS REAL) >= 0",
            name=op.f("ck_loan_opening_fee_nonneg"),
        ),
        sa.CheckConstraint(
            "review_months IS NULL OR review_months BETWEEN 1 AND 120",
            name=op.f("ck_loan_review_months_range"),
        ),
        sa.CheckConstraint(
            "review_notice_days IS NULL OR review_notice_days BETWEEN 1 AND 90",
            name=op.f("ck_loan_review_notice_range"),
        ),
        sa.ForeignKeyConstraint(
            ["charge_account_id"],
            ["account.id"],
            name=op.f("fk_loan_charge_account_id_account"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_loan")),
    )
    op.create_index("ux_loan_name", "loan", [sa.text("lower(name)")], unique=True)
    op.create_table(
        "loan_holder",
        sa.Column("loan_id", sa.Integer(), nullable=False),
        sa.Column("holder_id", sa.Integer(), nullable=False),
        sa.Column("share_pct", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "CAST(share_pct AS REAL) > 0 AND CAST(share_pct AS REAL) <= 100",
            name=op.f("ck_loan_holder_share_range"),
        ),
        sa.ForeignKeyConstraint(
            ["holder_id"],
            ["holder.id"],
            name=op.f("fk_loan_holder_holder_id_holder"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["loan_id"], ["loan.id"], name=op.f("fk_loan_holder_loan_id_loan"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("loan_id", "holder_id", name=op.f("pk_loan_holder")),
    )
    op.create_table(
        "loan_asset",
        sa.Column("loan_id", sa.Integer(), nullable=False),
        sa.Column("asset_id", sa.Integer(), nullable=False),
        sa.Column("share_pct", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "share_pct IS NULL OR (CAST(share_pct AS REAL) > 0 AND CAST(share_pct AS REAL) <= 100)",
            name=op.f("ck_loan_asset_share_range"),
        ),
        sa.ForeignKeyConstraint(
            ["asset_id"],
            ["asset.id"],
            name=op.f("fk_loan_asset_asset_id_asset"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["loan_id"], ["loan.id"], name=op.f("fk_loan_asset_loan_id_loan"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("loan_id", "asset_id", name=op.f("pk_loan_asset")),
    )
    op.create_index("ix_loan_asset_asset", "loan_asset", ["asset_id"], unique=False)
    op.create_table(
        "loan_rate_period",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("loan_id", sa.Integer(), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("value_pct", sa.Text(), nullable=False),
        sa.CheckConstraint("kind IN ('index', 'rate')", name=op.f("ck_loan_rate_period_kind_enum")),
        sa.CheckConstraint(
            "CAST(value_pct AS REAL) >= -10 AND CAST(value_pct AS REAL) <= 100",
            name=op.f("ck_loan_rate_period_value_range"),
        ),
        sa.ForeignKeyConstraint(
            ["loan_id"],
            ["loan.id"],
            name=op.f("fk_loan_rate_period_loan_id_loan"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_loan_rate_period")),
        sa.UniqueConstraint("loan_id", "effective_from", name=op.f("uq_loan_rate_period_loan_id")),
    )
    op.create_table(
        "loan_event",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("loan_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("on_date", sa.Date(), nullable=False),
        sa.Column("amount", sa.Text(), nullable=True),
        sa.Column("fee", sa.Text(), nullable=True),
        sa.Column("mode", sa.Text(), nullable=True),
        sa.Column("periods", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "(kind = 'prepayment') = (amount IS NOT NULL)",
            name=op.f("ck_loan_event_amount_iff_prepayment"),
        ),
        sa.CheckConstraint(
            "(kind = 'prepayment') = (mode IS NOT NULL)",
            name=op.f("ck_loan_event_mode_iff_prepayment"),
        ),
        sa.CheckConstraint(
            "(kind IN ('grace', 'novation')) = (periods IS NOT NULL)",
            name=op.f("ck_loan_event_periods_iff_term_change"),
        ),
        sa.CheckConstraint(
            "fee IS NULL OR kind = 'prepayment'", name=op.f("ck_loan_event_fee_only_prepayment")
        ),
        sa.CheckConstraint(
            "kind IN ('prepayment', 'grace', 'novation')", name=op.f("ck_loan_event_kind_enum")
        ),
        sa.CheckConstraint(
            "mode IS NULL OR mode IN ('reduce_term', 'reduce_payment')",
            name=op.f("ck_loan_event_mode_enum"),
        ),
        sa.CheckConstraint(
            "periods IS NULL OR (periods >= 1 AND (kind <> 'grace' OR periods <= 120) AND periods <= 600)",
            name=op.f("ck_loan_event_periods_range"),
        ),
        sa.CheckConstraint(
            "amount IS NULL OR CAST(amount AS REAL) > 0", name=op.f("ck_loan_event_amount_pos")
        ),
        sa.CheckConstraint(
            "fee IS NULL OR CAST(fee AS REAL) >= 0", name=op.f("ck_loan_event_fee_nonneg")
        ),
        sa.ForeignKeyConstraint(
            ["loan_id"], ["loan.id"], name=op.f("fk_loan_event_loan_id_loan"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_loan_event")),
        sa.UniqueConstraint("loan_id", "on_date", "kind", name=op.f("uq_loan_event_loan_id")),
    )
    op.create_table(
        "loan_payment_link",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("loan_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("due_on", sa.Date(), nullable=False),
        sa.Column("movement_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("principal", sa.Text(), nullable=True),
        sa.Column("interest", sa.Text(), nullable=True),
        sa.Column("fee", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("created_by", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "(status = 'applied') = (principal IS NOT NULL) AND (status = 'applied') = (interest IS NOT NULL) AND (status = 'applied') = (fee IS NOT NULL)",
            name=op.f("ck_loan_payment_link_split_iff_applied"),
        ),
        sa.CheckConstraint(
            "kind IN ('installment', 'prepayment')", name=op.f("ck_loan_payment_link_kind_enum")
        ),
        sa.CheckConstraint(
            "status IN ('applied', 'dismissed')", name=op.f("ck_loan_payment_link_status_enum")
        ),
        sa.CheckConstraint(
            "fee IS NULL OR CAST(fee AS REAL) >= 0", name=op.f("ck_loan_payment_link_fee_nonneg")
        ),
        sa.CheckConstraint(
            "interest IS NULL OR CAST(interest AS REAL) >= 0",
            name=op.f("ck_loan_payment_link_interest_nonneg"),
        ),
        sa.CheckConstraint(
            "principal IS NULL OR CAST(principal AS REAL) >= 0",
            name=op.f("ck_loan_payment_link_principal_nonneg"),
        ),
        sa.CheckConstraint("seq >= 0", name=op.f("ck_loan_payment_link_seq_nonneg")),
        sa.ForeignKeyConstraint(
            ["loan_id"],
            ["loan.id"],
            name=op.f("fk_loan_payment_link_loan_id_loan"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["movement_id"],
            ["movement.id"],
            name=op.f("fk_loan_payment_link_movement_id_movement"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_loan_payment_link")),
        sqlite_autoincrement=True,
    )
    op.create_index("ix_llink_movement", "loan_payment_link", ["movement_id"], unique=False)
    op.create_index(
        "ux_llink_dismissed",
        "loan_payment_link",
        ["loan_id", "kind", "seq", "movement_id"],
        unique=True,
        sqlite_where=sa.text("status = 'dismissed'"),
    )
    op.create_index(
        "ux_llink_due",
        "loan_payment_link",
        ["loan_id", "kind", "seq"],
        unique=True,
        sqlite_where=sa.text("status = 'applied'"),
    )
    op.create_index(
        "ux_llink_movement",
        "loan_payment_link",
        ["movement_id"],
        unique=True,
        sqlite_where=sa.text("status = 'applied'"),
    )

    table = sa.table(
        "depreciation_table",
        sa.column("table_key", sa.Text()),
        sa.column("norm", sa.Text()),
        sa.column("valid_from_year", sa.Integer()),
        sa.column("min_years", sa.Integer()),
        sa.column("pct", sa.Text()),
    )
    op.bulk_insert(
        table,
        [
            {
                "table_key": "es_vehicle_age",
                "norm": _NORM,
                "valid_from_year": _VALID_FROM,
                "min_years": years,
                "pct": f"{pct}.0000",
            }
            for years, pct in _VEHICLE_AGE
        ],
    )
    op.execute(
        sa.text(
            "INSERT INTO category (parent_id, kind, system_key, sort_order)"
            " SELECT NULL, 'expense', 'expense.loan_interest',"
            " COALESCE(MAX(sort_order), -1) + 1 FROM category"
        )
    )
    _clear_derived_cache()


def _clear_derived_cache() -> None:
    """Received lots now enter the FIFO queue by acquisition date, so `cost_base` of days
    already cached may differ; the refresh only extends what is stored, so the derived cache is
    emptied and rebuilt (SPEC 5.9). No other table keeps a computed cost."""
    op.execute(sa.text("DELETE FROM daily_account_value"))
    op.execute(sa.text("DELETE FROM daily_flow"))


def _refuse_if_category_in_use() -> None:
    used = (
        op.get_bind()
        .execute(
            sa.text(
                "WITH c AS (SELECT id FROM category WHERE system_key = 'expense.loan_interest')"
                " SELECT EXISTS (SELECT 1 FROM movement WHERE category_id IN (SELECT id FROM c))"
                " OR EXISTS (SELECT 1 FROM planned_item WHERE category_id IN (SELECT id FROM c))"
                " OR EXISTS (SELECT 1 FROM category_rule WHERE category_id IN (SELECT id FROM c))"
                " OR EXISTS (SELECT 1 FROM category WHERE parent_id IN (SELECT id FROM c))"
            )
        )
        .scalar()
    )
    if used:
        raise RuntimeError(
            "cannot downgrade 0011: the category expense.loan_interest is in use;"
            " reassign what uses it first"
        )


def downgrade() -> None:
    _refuse_if_category_in_use()  # before anything changes
    _downgrade_block_t()
    _clear_derived_cache()  # the previous code orders the lots the other way
    for name in reversed(_TABLES):
        op.drop_table(name)
    op.execute(sa.text("DELETE FROM category WHERE system_key = 'expense.loan_interest'"))
