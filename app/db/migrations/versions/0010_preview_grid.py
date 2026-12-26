"""editable grid of the import preview (SPEC 4.2, 6.7; phase 8b)

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-22

Adds `import_grid_row` and `import_edit_tombstone`, and columns to `import_batch`, `import_row`
and `movement`. The columns are added with plain `ALTER TABLE ... ADD COLUMN` (their checks are
column constraints): rebuilding `movement` or `import_batch` would fire `ON DELETE CASCADE` on the
tables that reference them. Downgrade drops everything the revision added: the grids of the
previews in progress, the tombstones (re-importing the original file of an edited import would
import its corrected rows again), the edit counts and the `edited_row` marks.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

_HEX = "length({c}) = 64 AND {c} NOT GLOB '*[^0-9a-f]*'"

# (table, column, statement), in the order they are added. Constant SQL only.
_COLUMNS: tuple[tuple[str, str, str], ...] = (
    (
        "import_batch",
        "grid_status",
        "ALTER TABLE import_batch ADD COLUMN grid_status TEXT DEFAULT 'none' NOT NULL "
        "CONSTRAINT ck_import_batch_grid_status_enum CHECK "
        "(grid_status IN ('none', 'available', 'unavailable'))",
    ),
    (
        "import_batch",
        "grid_version",
        "ALTER TABLE import_batch ADD COLUMN grid_version INTEGER DEFAULT '0' NOT NULL "
        "CONSTRAINT ck_import_batch_grid_version_nonneg CHECK (grid_version >= 0)",
    ),
    (
        "import_batch",
        "edit_counts",
        "ALTER TABLE import_batch ADD COLUMN edit_counts TEXT "
        "CONSTRAINT ck_import_batch_edit_counts_json CHECK "
        "(edit_counts IS NULL OR json_valid(edit_counts))",
    ),
    ("import_row", "position", "ALTER TABLE import_row ADD COLUMN position INTEGER"),
    (
        "import_row",
        "record_sha",
        "ALTER TABLE import_row ADD COLUMN record_sha TEXT "
        "CONSTRAINT ck_import_row_record_sha_fmt CHECK (record_sha IS NULL OR "
        "(length(record_sha) = 64 AND record_sha NOT GLOB '*[^0-9a-f]*'))",
    ),
    (
        "import_row",
        "record_ord",
        "ALTER TABLE import_row ADD COLUMN record_ord INTEGER "
        "CONSTRAINT ck_import_row_record_ord_pair CHECK ((record_ord IS NULL) = "
        "(record_sha IS NULL) AND (record_ord IS NULL OR record_ord >= 1))",
    ),
    (
        "movement",
        "edited_row",
        "ALTER TABLE movement ADD COLUMN edited_row BOOLEAN DEFAULT '0' NOT NULL "
        "CONSTRAINT ck_movement_edited_row CHECK "
        "(edited_row IN (0, 1) AND (edited_row = 0 OR import_batch_id IS NOT NULL))",
    ),
)


def upgrade() -> None:
    for _table, _column, statement in _COLUMNS:
        op.execute(sa.text(statement))
    op.create_index(
        "ix_import_batch_profile_committed", "import_batch", ["profile_id", "committed_at"]
    )
    op.create_table(
        "import_grid_row",
        sa.Column("batch_id", sa.Integer(), nullable=False),
        sa.Column("sheet_index", sa.Integer(), nullable=False),
        sa.Column("row_key", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("origin", sa.Text(), nullable=False),
        sa.Column("deleted", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("orig_cells", sa.Text(), nullable=True),
        sa.Column("cells", sa.Text(), nullable=True),
        sa.Column("record_sha", sa.Text(), nullable=True),
        sa.Column("record_ord", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "sheet_index BETWEEN 1 AND 50", name=op.f("ck_import_grid_row_sheet_index_range")
        ),
        sa.CheckConstraint("row_key >= 1", name=op.f("ck_import_grid_row_row_key_pos")),
        sa.CheckConstraint(
            "origin IN ('file', 'inserted')", name=op.f("ck_import_grid_row_origin_enum")
        ),
        sa.CheckConstraint("deleted IN (0, 1)", name=op.f("ck_import_grid_row_deleted_bool")),
        sa.CheckConstraint(
            "(orig_cells IS NOT NULL) = (origin = 'file')",
            name=op.f("ck_import_grid_row_orig_iff_file"),
        ),
        sa.CheckConstraint(
            "origin <> 'inserted' OR cells IS NOT NULL",
            name=op.f("ck_import_grid_row_cells_if_inserted"),
        ),
        sa.CheckConstraint(
            "orig_cells IS NULL OR json_valid(orig_cells)",
            name=op.f("ck_import_grid_row_orig_cells_json"),
        ),
        sa.CheckConstraint(
            "cells IS NULL OR json_valid(cells)", name=op.f("ck_import_grid_row_cells_json")
        ),
        sa.CheckConstraint(
            "record_sha IS NULL OR (" + _HEX.format(c="record_sha") + ")",
            name=op.f("ck_import_grid_row_record_sha_fmt"),
        ),
        sa.CheckConstraint(
            "(record_ord IS NULL) = (record_sha IS NULL)",
            name=op.f("ck_import_grid_row_record_pair"),
        ),
        sa.CheckConstraint(
            "record_ord IS NULL OR record_ord >= 1",
            name=op.f("ck_import_grid_row_record_ord_pos"),
        ),
        sa.ForeignKeyConstraint(
            ["batch_id"],
            ["import_batch.id"],
            name=op.f("fk_import_grid_row_batch_id_import_batch"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "batch_id", "sheet_index", "row_key", name=op.f("pk_import_grid_row")
        ),
    )
    op.create_index(
        "ux_grid_position",
        "import_grid_row",
        ["batch_id", "sheet_index", "position"],
        unique=True,
    )
    op.create_table(
        "import_edit_tombstone",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("batch_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("fp", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "kind IN ('transactions', 'cash')", name=op.f("ck_import_edit_tombstone_kind_enum")
        ),
        sa.CheckConstraint(_HEX.format(c="fp"), name=op.f("ck_import_edit_tombstone_fp_fmt")),
        sa.CheckConstraint(
            "reason IN ('edited', 'deleted')", name=op.f("ck_import_edit_tombstone_reason_enum")
        ),
        sa.ForeignKeyConstraint(
            ["batch_id"],
            ["import_batch.id"],
            name=op.f("fk_import_edit_tombstone_batch_id_import_batch"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_import_edit_tombstone")),
    )
    op.create_index("ix_tombstone_fp", "import_edit_tombstone", ["kind", "fp"])
    op.create_index("ix_tombstone_batch", "import_edit_tombstone", ["batch_id"])


def downgrade() -> None:
    op.drop_table("import_edit_tombstone")
    op.drop_table("import_grid_row")
    op.drop_index("ix_import_batch_profile_committed", table_name="import_batch")
    # Native DROP COLUMN (no batch rebuild), in reverse order: record_ord names record_sha.
    for table, column, _statement in reversed(_COLUMNS):
        op.drop_column(table, column)
