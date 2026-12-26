"""phased loan disbursement (0.1.0.dev10)

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-23

`loan_event` accepts the kind `disbursement`, which carries an amount (like a prepayment) and no
mode, fee or periods. No other table refers to `loan_event`, so it is rebuilt in batch mode.
Downgrade deletes the disbursements: they cannot be expressed before this revision.

`loan.month_end` (0, the old behaviour): every payment on the last day of its month.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

_KIND_OLD = "kind IN ('prepayment', 'grace', 'novation')"
_KIND_NEW = "kind IN ('prepayment', 'grace', 'novation', 'disbursement')"
_AMOUNT_OLD = "(kind = 'prepayment') = (amount IS NOT NULL)"
_AMOUNT_NEW = "(kind IN ('prepayment', 'disbursement')) = (amount IS NOT NULL)"


def _swap(kind: str, amount: str) -> None:
    with op.batch_alter_table("loan_event") as batch:
        batch.drop_constraint(op.f("ck_loan_event_kind_enum"), type_="check")
        batch.drop_constraint(op.f("ck_loan_event_amount_iff_prepayment"), type_="check")
        batch.create_check_constraint(op.f("ck_loan_event_kind_enum"), kind)
        batch.create_check_constraint(op.f("ck_loan_event_amount_iff_prepayment"), amount)


def upgrade() -> None:
    _swap(_KIND_NEW, _AMOUNT_NEW)
    # a plain ADD COLUMN: rebuilding `loan` in batch mode would cascade to its events and links
    op.add_column("loan", sa.Column("month_end", sa.Boolean(), nullable=False, server_default="0"))


def downgrade() -> None:
    op.drop_column("loan", "month_end")  # SQLite >= 3.35: no rebuild, nothing cascades
    op.execute("DELETE FROM loan_event WHERE kind = 'disbursement'")
    _swap(_KIND_OLD, _AMOUNT_OLD)
