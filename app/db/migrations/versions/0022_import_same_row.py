"""Rows the user said are a movement already stored (possible duplicates of the preview).

New table `import_same_row`: the key of the omitted row and the key of the movement it is, so the
same text is not asked again in another statement. No text is kept. Downgrade drops it: the
question would be asked again, and no movement changes.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None

_HEX = "length({c}) = 64 AND {c} NOT GLOB '*[^0-9a-f]*'"


def upgrade() -> None:
    op.create_table(
        "import_same_row",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("batch_id", sa.Integer(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("dedupe_key", sa.Text(), nullable=False),
        sa.Column("kept_key", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            _HEX.format(c="dedupe_key"), name=op.f("ck_import_same_row_dedupe_key_fmt")
        ),
        sa.CheckConstraint(_HEX.format(c="kept_key"), name=op.f("ck_import_same_row_kept_key_fmt")),
        sa.CheckConstraint("kept_key <> dedupe_key", name=op.f("ck_import_same_row_two_keys")),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["account.id"],
            name=op.f("fk_import_same_row_account_id_account"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["batch_id"],
            ["import_batch.id"],
            name=op.f("fk_import_same_row_batch_id_import_batch"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_import_same_row")),
    )
    op.create_index("ux_same_row_key", "import_same_row", ["dedupe_key", "account_id"], unique=True)
    op.create_index("ix_same_row_batch", "import_same_row", ["batch_id"])


def downgrade() -> None:
    op.drop_table("import_same_row")
