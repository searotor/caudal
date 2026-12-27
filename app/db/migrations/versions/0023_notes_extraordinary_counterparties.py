"""Notes, extraordinary movements, groups of counterparties and new subcategories (1.1).

`movement.note` and `movement.extraordinary`: plain ADD COLUMN with inline CHECKs, without
rebuilding `movement` (its self reference and its expression index would be lost, see 0003).
Tables `counterparty_group`, `counterparty_group_key` and `counterparty_dismissal`: keys, never
the texts of the movements.

Seven seeded subcategories, under «Taxes and fees» (the new name of `expense.taxes`, only in the
catalogs) and «Insurance». An own subcategory of the same parent with that name is adopted: it
takes the key and keeps its name, state, movements and rules. If the user moved the parent inside
another category, it gets no subcategory (there are only two levels). No movement, rule or planned item
changes.

Downgrade drops what was added. A seeded subcategory with a name of its own or in use
stays as an own category; the rest are deleted.
"""

from __future__ import annotations

import unicodedata

import sqlalchemy as sa
from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None

_HEX = "length({c}) = 64 AND {c} NOT GLOB '*[^0-9a-f]*'"
_TAXES = "expense.taxes"
# Frozen copy of the catalogs at this revision: key, Spanish name, English name.
_CHILDREN: tuple[tuple[str, str, str], ...] = (
    ("expense.taxes.taxes", "Impuestos", "Taxes"),
    ("expense.taxes.admin_fees", "Tasas administrativas", "Administrative fees"),
    ("expense.insurance.home", "Hogar", "Home"),
    ("expense.insurance.vehicle", "Vehículo", "Vehicle"),
    ("expense.insurance.health", "Salud", "Health"),
    ("expense.insurance.life", "Vida", "Life"),
    ("expense.insurance.other", "Otros", "Other"),
)
# New name of `expense.taxes` in a language, and the one it had.
_TAXES_NAMES: tuple[tuple[str, str], ...] = (
    ("Impuestos y tasas", "Impuestos"),
    ("Taxes and fees", "Taxes"),
)


def _norm(name: str) -> str:
    """Without accents, case or repeated spaces."""
    plain = unicodedata.normalize("NFKD", name)
    return " ".join("".join(c for c in plain if not unicodedata.combining(c)).casefold().split())


def _add_columns() -> None:
    op.execute(
        sa.text(
            "ALTER TABLE movement ADD COLUMN note TEXT CONSTRAINT ck_movement_note_len"
            " CHECK (note IS NULL OR length(note) BETWEEN 1 AND 500)"
        )
    )
    op.execute(
        sa.text(
            "ALTER TABLE movement ADD COLUMN extraordinary TEXT"
            " CONSTRAINT ck_movement_extraordinary_enum"
            " CHECK (extraordinary IS NULL OR extraordinary IN ('yes', 'no'))"
        )
    )


def _create_tables() -> None:
    op.create_table(
        "counterparty_group",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("parent_id", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "length(name) BETWEEN 1 AND 120", name=op.f("ck_counterparty_group_name_len")
        ),
        sa.CheckConstraint(
            "parent_id IS NULL OR parent_id <> id",
            name=op.f("ck_counterparty_group_parent_not_self"),
        ),
        sa.ForeignKeyConstraint(
            ["parent_id"],
            ["counterparty_group.id"],
            name=op.f("fk_counterparty_group_parent_id_counterparty_group"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_counterparty_group")),
    )
    op.create_index("ix_counterparty_group_parent", "counterparty_group", ["parent_id"])
    op.create_table(
        "counterparty_group_key",
        sa.Column("text_key", sa.Text(), nullable=False),
        sa.Column("group_id", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            _HEX.format(c="text_key"), name=op.f("ck_counterparty_group_key_text_key_fmt")
        ),
        sa.ForeignKeyConstraint(
            ["group_id"],
            ["counterparty_group.id"],
            name=op.f("fk_counterparty_group_key_group_id_counterparty_group"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("text_key", name=op.f("pk_counterparty_group_key")),
    )
    op.create_index("ix_counterparty_group_key_group", "counterparty_group_key", ["group_id"])
    op.create_table(
        "counterparty_dismissal",
        sa.Column("key_a", sa.Text(), nullable=False),
        sa.Column("key_b", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            _HEX.format(c="key_a"), name=op.f("ck_counterparty_dismissal_key_a_fmt")
        ),
        sa.CheckConstraint(
            _HEX.format(c="key_b"), name=op.f("ck_counterparty_dismissal_key_b_fmt")
        ),
        sa.CheckConstraint("key_a < key_b", name=op.f("ck_counterparty_dismissal_ordered")),
        sa.PrimaryKeyConstraint("key_a", "key_b", name=op.f("pk_counterparty_dismissal")),
    )


def _keep_the_old_name_of_taxes() -> None:
    """Another own first-level category may already have the new name: then `expense.taxes` keeps
    the old one, written as its own, so that there are not two with the same name."""
    bind = op.get_bind()
    taxes = bind.execute(
        sa.text("SELECT id, name FROM category WHERE system_key = :k"), {"k": _TAXES}
    ).one_or_none()
    if taxes is None or taxes.name is not None:
        return
    own = {
        _norm(name)
        for (name,) in bind.execute(
            sa.text("SELECT name FROM category WHERE parent_id IS NULL AND name IS NOT NULL")
        )
    }
    for new, old in _TAXES_NAMES:
        if _norm(new) in own:
            name, n = old, 2
            while _norm(name) in own:
                name, n = f"{old} ({n})", n + 1
            bind.execute(
                sa.text("UPDATE category SET name = :n WHERE id = :i"), {"n": name, "i": taxes.id}
            )
            return


def _add_children() -> None:
    bind = op.get_bind()
    order = bind.execute(sa.text("SELECT COALESCE(MAX(sort_order), -1) FROM category")).scalar_one()
    # SQLite would give again the id of a deleted category, which an import preview may still name
    last = bind.execute(
        sa.text(
            "SELECT MAX((SELECT COALESCE(MAX(id), 0) FROM category), (SELECT"
            " COALESCE(MAX(object_id), 0) FROM audit_log WHERE object_type = 'category'"
            " AND action = 'category.delete'))"
        )
    ).scalar_one()
    for key, spanish, english in _CHILDREN:
        order += 1
        parent = bind.execute(
            sa.text("SELECT id, parent_id, archived_at FROM category WHERE system_key = :k"),
            {"k": key.rsplit(".", 1)[0]},
        ).one_or_none()
        if parent is None or parent.parent_id is not None:
            continue  # the user put it inside another category: there are only two levels
        names = {_norm(spanish), _norm(english)}
        adopted = next(
            (
                row.id
                for row in bind.execute(
                    sa.text(
                        "SELECT id, name FROM category WHERE parent_id = :p"
                        " AND system_key IS NULL ORDER BY archived_at IS NOT NULL, id"
                    ),
                    {"p": parent.id},
                )
                if _norm(row.name) in names
            ),
            None,
        )
        if adopted is not None:
            bind.execute(
                sa.text("UPDATE category SET system_key = :k WHERE id = :i"),
                {"k": key, "i": adopted},
            )
            continue
        last += 1
        bind.execute(
            sa.text(
                "INSERT INTO category (id, parent_id, kind, system_key, sort_order, archived_at)"
                " VALUES (:i, :p, 'expense', :k, :o, :a)"
            ),
            {"i": last, "p": parent.id, "k": key, "o": order, "a": parent.archived_at},
        )


def upgrade() -> None:
    _add_columns()
    _create_tables()
    _keep_the_old_name_of_taxes()
    _add_children()


def downgrade() -> None:
    bind = op.get_bind()
    for key, spanish, _english in _CHILDREN:
        row = bind.execute(
            sa.text(
                "SELECT c.id, c.name, c.parent_id, EXISTS (SELECT 1 FROM movement WHERE category_id = c.id)"
                " OR EXISTS (SELECT 1 FROM planned_item WHERE category_id = c.id)"
                " OR EXISTS (SELECT 1 FROM category_rule WHERE category_id = c.id) AS used"
                " FROM category c WHERE c.system_key = :k"
            ),
            {"k": key},
        ).one_or_none()
        if row is None:
            continue
        if row.name is None and not row.used:
            bind.execute(sa.text("DELETE FROM category WHERE id = :i"), {"i": row.id})
        else:
            name, n = row.name or spanish, 2
            while (
                row.name is None
                and bind.execute(
                    sa.text(
                        "SELECT 1 FROM category WHERE parent_id = :p AND lower(name) = lower(:n)"
                    ),
                    {"p": row.parent_id, "n": name},
                ).one_or_none()
            ):
                name, n = f"{spanish} ({n})", n + 1
            bind.execute(
                sa.text("UPDATE category SET system_key = NULL, name = :n WHERE id = :i"),
                {"n": name, "i": row.id},
            )
    for table in ("counterparty_dismissal", "counterparty_group_key", "counterparty_group"):
        op.drop_table(table)
    op.execute(sa.text("ALTER TABLE movement DROP COLUMN extraordinary"))
    op.execute(sa.text("ALTER TABLE movement DROP COLUMN note"))
