"""movement description limit 200 -> 500 (real statements have longer descriptions)

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-21

Replaces the CHECK `ck_movement_description_len` of `movement`. `movement` is rebuilt (batch
mode): see the warning on transfer pairs and the AUTOINCREMENT high-water mark in 0003; the same
helpers are repeated here (a revision file is standalone). Downgrade cuts descriptions longer
than 200 characters first (the old limit), so no row is lost.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

_TABLE_KWARGS = {"sqlite_autoincrement": True}
_NAME = "ck_movement_description_len"


def _peers() -> list[tuple[int, int]]:
    rows = op.get_bind().execute(
        sa.text("SELECT id, transfer_peer_id FROM movement WHERE transfer_peer_id IS NOT NULL")
    )
    return [(r[0], r[1]) for r in rows]


def _sequence() -> int | None:
    value = (
        op.get_bind()
        .execute(sa.text("SELECT seq FROM sqlite_sequence WHERE name = 'movement'"))
        .scalar()
    )
    return None if value is None else int(value)


def _restore(peers: list[tuple[int, int]], seq: int | None) -> None:
    """The rebuild drops `movement`: its implicit DELETE fires the self-referencing SET NULL."""
    bind = op.get_bind()
    for movement_id, peer_id in peers:
        bind.execute(
            sa.text("UPDATE movement SET transfer_peer_id = :peer WHERE id = :id"),
            {"peer": peer_id, "id": movement_id},
        )
    if seq is None:
        return
    updated = bind.execute(
        sa.text("UPDATE sqlite_sequence SET seq = max(seq, :seq) WHERE name = 'movement'"),
        {"seq": seq},
    ).rowcount
    if not updated:
        bind.execute(
            sa.text("INSERT INTO sqlite_sequence (name, seq) VALUES ('movement', :seq)"),
            {"seq": seq},
        )


def _create_opening_index() -> None:
    op.create_index(
        "ux_movement_opening",
        "movement",
        ["account_id", sa.text("ifnull(instrument_id, 0)"), "currency"],
        unique=True,
        sqlite_where=sa.text("reconciliation_kind = 'opening'"),
    )


def _rebuild(limit: int) -> None:
    # The rebuild does not reflect expression indexes: drop `ux_movement_opening` and recreate it.
    op.drop_index("ux_movement_opening", table_name="movement")
    peers, seq = _peers(), _sequence()
    with op.batch_alter_table("movement", table_kwargs=_TABLE_KWARGS) as batch:
        batch.drop_constraint(op.f(_NAME), type_="check")
        batch.create_check_constraint(
            op.f(_NAME), f"description IS NULL OR length(description) <= {limit}"
        )
    _restore(peers, seq)
    _create_opening_index()


def upgrade() -> None:
    _rebuild(500)


def downgrade() -> None:
    op.execute(
        sa.text(
            "UPDATE movement SET description = substr(description, 1, 200) "
            "WHERE length(description) > 200"
        )
    )
    _rebuild(200)
