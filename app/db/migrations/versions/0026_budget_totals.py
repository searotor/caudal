"""Budget by the whole amount of each category, and items of one month alone (1.1.1).

`budget_line.kind` also takes `total` (a normal month, bills included) and `month` (that month
alone): the table is rebuilt with its rows as they are. What was accepted up to 1.1.0 is turned
into totals at the first start, with the calculation, not here (`app.budget.upgrade`).

New tables: `budget_one_off` and `budget_one_off_movement`.

Downgrade drops the new tables and the lines of the new kinds: the budget goes back to what was
accepted before, and the current month has to be accepted again.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None

_KIND = "ck_budget_line_kind_enum"


def _kinds(*kinds: str) -> None:
    """Nothing refers to `budget_line`: rebuilding it deletes nothing else. The index on an
    expression is not seen by the reflection, so it is made again."""
    op.drop_index("ux_budget_line", table_name="budget_line")
    listed = ", ".join(f"'{k}'" for k in kinds)
    with op.batch_alter_table("budget_line", recreate="always") as batch:
        batch.drop_constraint(op.f(_KIND), type_="check")
        batch.create_check_constraint(op.f(_KIND), f"kind IN ({listed})")
    op.create_index(
        "ux_budget_line",
        "budget_line",
        [sa.text("coalesce(category_id, 0)"), "direction", "kind", "valid_from"],
        unique=True,
    )


def upgrade() -> None:
    _kinds("usual", "contingency", "limit", "total", "month")
    op.create_table(
        "budget_one_off",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("month", sa.Date(), nullable=False),
        sa.Column("amount", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "length(name) BETWEEN 1 AND 60", name=op.f("ck_budget_one_off_name_len")
        ),
        sa.CheckConstraint(
            "CAST(amount AS REAL) >= 0", name=op.f("ck_budget_one_off_amount_nonneg")
        ),
        sa.CheckConstraint("substr(month, 9) = '01'", name=op.f("ck_budget_one_off_month_day")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_budget_one_off")),
    )
    op.create_index("ix_budget_one_off_month", "budget_one_off", ["month"], unique=False)
    op.create_table(
        "budget_one_off_movement",
        sa.Column("movement_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("one_off_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["movement_id"],
            ["movement.id"],
            name=op.f("fk_budget_one_off_movement_movement_id_movement"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["one_off_id"],
            ["budget_one_off.id"],
            name=op.f("fk_budget_one_off_movement_one_off_id_budget_one_off"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("movement_id", name=op.f("pk_budget_one_off_movement")),
    )
    op.create_index(
        "ix_budget_one_off_movement_one_off",
        "budget_one_off_movement",
        ["one_off_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_table("budget_one_off_movement")
    op.drop_table("budget_one_off")
    op.execute(sa.text("DELETE FROM budget_line WHERE kind IN ('total', 'month')"))
    op.execute(sa.text("DELETE FROM setting WHERE key = 'budget_version'"))
    _kinds("usual", "contingency", "limit")
