"""reconciliation (phase 4): provenance and markers of reconciliation movements

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-20

Sections (more phase 4 changes can be added below as their own `_upgrade_*` / `_downgrade_*`
pair; `upgrade` runs them in order and `downgrade` in reverse order):

1. `movement.reconciliation_kind` / `reconciliation_snapshot_id` / `cost_estimated` (SPEC 4.3,
   security review of phase 4, F4-M2 and F4-B2): the markers that used to live in the free text
   columns `description` (opening) and `external_id` (estimated cost) become columns, so a user
   edit cannot change them. The snapshot that originated an adjustment or an opening cannot be
   deleted while the movements exist (`ON DELETE RESTRICT`; the service refuses first with
   `E_BATCH_HAS_RECONCILIATION`). A partial UNIQUE index allows one opening line per account,
   instrument and currency (defence in depth for the service check).

`movement` is rebuilt (batch mode): see the warning on transfer pairs and the AUTOINCREMENT
high-water mark in 0003; the same helpers are repeated here (a revision file is standalone).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

_TABLE_KWARGS = {"sqlite_autoincrement": True}
_OPENING_TEXT = "posición de apertura"  # the stored description the 0003 service wrote
_ESTIMATED_TEXT = "W_OPENING_COST_ESTIMATED"  # the external_id marker the 0003 service wrote

_CHECKS: tuple[tuple[str, str], ...] = (
    (
        "ck_movement_reconciliation_kind_enum",
        "reconciliation_kind IS NULL OR reconciliation_kind IN ('adjust', 'opening')",
    ),
    (
        "ck_movement_reconciliation_origin",
        "(reconciliation_kind IS NULL AND reconciliation_snapshot_id IS NULL)"
        " OR origin = 'reconciliation'",
    ),
    ("ck_movement_cost_estimated_bool", "cost_estimated IN (0, 1)"),
    (
        "ck_movement_cost_estimated_kind",
        "cost_estimated = 0 OR reconciliation_kind IS NOT NULL",
    ),
)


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


# --------------------------------------------------------------------------- 1. provenance


def _upgrade_provenance() -> None:
    peers, seq = _peers(), _sequence()
    with op.batch_alter_table("movement", table_kwargs=_TABLE_KWARGS) as batch:
        batch.add_column(sa.Column("reconciliation_kind", sa.Text(), nullable=True))
        batch.add_column(
            sa.Column(
                "reconciliation_snapshot_id",
                sa.Integer(),
                sa.ForeignKey(
                    "position_snapshot.id",
                    name=op.f("fk_movement_reconciliation_snapshot_id_position_snapshot"),
                    ondelete="RESTRICT",
                ),
                nullable=True,
            )
        )
        batch.add_column(
            sa.Column("cost_estimated", sa.Boolean(), server_default="0", nullable=False)
        )
        for name, sql in _CHECKS:
            batch.create_check_constraint(op.f(name), sql)
        batch.create_index("ix_movement_recon_snapshot", ["reconciliation_snapshot_id"])
    _restore(peers, seq)
    # Markers of the rows written by the 0003 service (free text until now).
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "UPDATE movement SET reconciliation_kind = CASE WHEN description = :opening "
            "THEN 'opening' ELSE 'adjust' END, "
            "cost_estimated = CASE WHEN external_id = :est THEN 1 ELSE 0 END, "
            "external_id = CASE WHEN external_id = :est THEN NULL ELSE external_id END "
            "WHERE origin = 'reconciliation'"
        ),
        {"opening": _OPENING_TEXT, "est": _ESTIMATED_TEXT},
    )
    # After the backfill: the 0003 service allowed several opening lines of one instrument.
    op.create_index(
        "ux_movement_opening",
        "movement",
        ["account_id", sa.text("ifnull(instrument_id, 0)"), "currency"],
        unique=True,
        sqlite_where=sa.text("reconciliation_kind = 'opening'"),
    )


def _downgrade_provenance() -> None:
    bind = op.get_bind()
    # Back to the free text markers of revision 0003. Limit: the 0003 marker lives in
    # `external_id`, so an estimated-cost movement that has an `external_id` of its own (the
    # user typed one afterwards) keeps it and loses the estimated-cost warning.
    bind.execute(
        sa.text(
            "UPDATE movement SET external_id = :est WHERE cost_estimated = 1 "
            "AND external_id IS NULL"
        ),
        {"est": _ESTIMATED_TEXT},
    )
    bind.execute(
        sa.text(
            "UPDATE movement SET description = :opening "
            "WHERE reconciliation_kind = 'opening' AND (description IS NULL OR description <> :opening)"
        ),
        {"opening": _OPENING_TEXT},
    )
    op.drop_index("ux_movement_opening", table_name="movement")
    peers, seq = _peers(), _sequence()
    with op.batch_alter_table("movement", table_kwargs=_TABLE_KWARGS) as batch:
        batch.drop_index("ix_movement_recon_snapshot")
        for name, _sql in reversed(_CHECKS):
            batch.drop_constraint(op.f(name), type_="check")
        batch.drop_column("cost_estimated")
        batch.drop_column("reconciliation_snapshot_id")
        batch.drop_column("reconciliation_kind")
    _restore(peers, seq)


# --------------------------------------------------------------------------- entry points


def upgrade() -> None:
    _upgrade_provenance()


def downgrade() -> None:
    _downgrade_provenance()
