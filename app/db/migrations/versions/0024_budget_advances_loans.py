"""Automatic budget, money held for others, and disbursements, prepayments and costs of loans (1.1).

New tables: `budget_line`, `budget_special`, `budget_month`, `budget_month_line`,
`recurring_answer`, `observation_dismissal`, `account_up_to_date`, `advance`, `advance_item`,
`loan_cost` and `loan_cost_movement`. `movement.budget_month` is a plain ADD COLUMN.

`loan_event` gains `interest_charge` (`next_installment` in the prepayments there are: they are on
the date of an installment, where it changes nothing) and AUTOINCREMENT, because the links keep
the id of the event.

`loan_payment_link`: kind `disbursement`; the links of a prepayment keep the id of its event
instead of the number of the installment before it, and may be several. The table is rebuilt with
its ids and its sequence. An applied link without its prepayment stops the migration (the service
never leaves one); a dismissed one without it is deleted: there is nothing left to propose.

`loan.opening_fee` goes to `loan_cost`, dated on the signing. The column stays, always NULL:
rebuilding `loan` would delete in cascade its events, rates and links.

No schedule, debt, split or figure changes.

Downgrade drops what was added, and with it the advances, the budget and the links of the
disbursements. It refuses, without touching anything, when the older version could not keep what
there is: a prepayment outside the date of an installment, one linked to several charges, or a
cost of a loan that is not its opening fee.
"""

from __future__ import annotations

from calendar import monthrange
from datetime import date
from decimal import Decimal

import sqlalchemy as sa
from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None

_STEP = {"monthly": 1, "quarterly": 3, "semiannual": 6, "annual": 12}
_CHARGE = (
    "interest_charge IS NULL OR interest_charge IN ('next_installment', 'deducted', 'separate')"
)
_CHARGE_IFF = "(kind = 'prepayment') = (interest_charge IS NOT NULL)"
_NEW_TABLES = (
    "loan_cost_movement",
    "loan_cost",
    "advance_item",
    "advance",
    "budget_month_line",
    "budget_month",
    "budget_special",
    "budget_line",
    "recurring_answer",
    "observation_dismissal",
    "account_up_to_date",
)


def _sequence(table: str) -> int:
    found = op.get_bind().execute(
        sa.text("SELECT seq FROM sqlite_sequence WHERE name = :t"), {"t": table}
    )
    return int(found.scalar() or 0)


def _set_sequence(table: str, value: int) -> None:
    bind = op.get_bind()
    bind.execute(sa.text("DELETE FROM sqlite_sequence WHERE name = :t"), {"t": table})
    bind.execute(
        sa.text("INSERT INTO sqlite_sequence (name, seq) VALUES (:t, :v)"),
        {"t": table, "v": value},
    )


# --------------------------------------------------------------------------- loan_event


def _rebuild_events_up() -> None:
    """Nothing refers to `loan_event` yet, so rebuilding it deletes nothing else."""
    op.add_column("loan_event", sa.Column("interest_charge", sa.Text(), nullable=True))
    op.execute(
        sa.text(
            "UPDATE loan_event SET interest_charge = 'next_installment' WHERE kind = 'prepayment'"
        )
    )
    with op.batch_alter_table(
        "loan_event", recreate="always", table_kwargs={"sqlite_autoincrement": True}
    ) as batch:
        batch.create_check_constraint(op.f("ck_loan_event_interest_charge_enum"), _CHARGE)
        batch.create_check_constraint(
            op.f("ck_loan_event_interest_charge_iff_prepayment"), _CHARGE_IFF
        )


def _rebuild_events_down() -> None:
    with op.batch_alter_table("loan_event", recreate="always") as batch:
        batch.drop_constraint(op.f("ck_loan_event_interest_charge_enum"), type_="check")
        batch.drop_constraint(op.f("ck_loan_event_interest_charge_iff_prepayment"), type_="check")
        batch.drop_column("interest_charge")


# --------------------------------------------------------------------------- loan_payment_link


def _create_links(name: str, kinds: str) -> None:
    op.create_table(
        name,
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
            "(status = 'applied') = (principal IS NOT NULL)"
            " AND (status = 'applied') = (interest IS NOT NULL)"
            " AND (status = 'applied') = (fee IS NOT NULL)",
            name=op.f("ck_loan_payment_link_split_iff_applied"),
        ),
        sa.CheckConstraint(f"kind IN ({kinds})", name=op.f("ck_loan_payment_link_kind_enum")),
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


def _swap_links(kinds: str, due_where: str) -> None:
    """The table again, with the same rows. Nothing refers to it."""
    last = _sequence("loan_payment_link")
    _create_links("loan_payment_link_new", kinds)
    op.execute(
        sa.text(
            "INSERT INTO loan_payment_link_new (id, loan_id, kind, seq, due_on, movement_id,"
            " status, principal, interest, fee, created_at, created_by)"
            " SELECT id, loan_id, kind, seq, due_on, movement_id, status, principal, interest,"
            " fee, created_at, created_by FROM loan_payment_link ORDER BY id"
        )
    )
    op.drop_table("loan_payment_link")
    op.rename_table("loan_payment_link_new", "loan_payment_link")
    _set_sequence("loan_payment_link", last)
    op.create_index("ix_llink_movement", "loan_payment_link", ["movement_id"])
    op.create_index(
        "ux_llink_movement",
        "loan_payment_link",
        ["movement_id"],
        unique=True,
        sqlite_where=sa.text("status = 'applied'"),
    )
    op.create_index(
        "ux_llink_due",
        "loan_payment_link",
        ["loan_id", "kind", "seq"],
        unique=True,
        sqlite_where=sa.text(due_where),
    )
    op.create_index(
        "ux_llink_dismissed",
        "loan_payment_link",
        ["loan_id", "kind", "seq", "movement_id"],
        unique=True,
        sqlite_where=sa.text("status = 'dismissed'"),
    )


def _prepayment_links() -> list[tuple[int, int, str, int, str, int]]:
    return [
        (row.id, row.loan_id, row.due_on, row.movement_id, row.status, row.seq)
        for row in op.get_bind().execute(
            sa.text(
                "SELECT id, loan_id, due_on, movement_id, status, seq FROM loan_payment_link"
                " WHERE kind = 'prepayment' ORDER BY id"
            )
        )
    ]


def _drop_link_indexes() -> None:
    for index in ("ux_llink_due", "ux_llink_dismissed"):
        op.drop_index(index, table_name="loan_payment_link")


def _links_up() -> None:
    bind = op.get_bind()
    events = {
        (row.loan_id, row.on_date): row.id
        for row in bind.execute(
            sa.text("SELECT id, loan_id, on_date FROM loan_event WHERE kind = 'prepayment'")
        )
    }
    rows = _prepayment_links()
    if any(
        status == "applied" and (loan, due) not in events for _i, loan, due, _m, status, _s in rows
    ):
        raise RuntimeError("a prepayment is linked to a movement but is not in its loan")
    _drop_link_indexes()
    seen: set[tuple[int, int]] = set()
    for link, loan, due, movement, status, _seq in rows:
        event = events.get((loan, due))
        if event is None or (status == "dismissed" and (event, movement) in seen):
            bind.execute(sa.text("DELETE FROM loan_payment_link WHERE id = :i"), {"i": link})
            continue
        if status == "dismissed":
            seen.add((event, movement))
        bind.execute(
            sa.text("UPDATE loan_payment_link SET seq = :s WHERE id = :i"), {"s": event, "i": link}
        )
    op.drop_index("ux_llink_movement", table_name="loan_payment_link")
    op.drop_index("ix_llink_movement", table_name="loan_payment_link")
    _swap_links(
        "'installment', 'prepayment', 'disbursement'",
        "status = 'applied' AND kind = 'installment'",
    )


def _boundary(loan: sa.Row[tuple[object, ...]], on: date) -> int | None:
    """The number of the installment on that day (0: the signing), or None."""
    if on == date.fromisoformat(loan.signed_on):
        return 0
    first = date.fromisoformat(loan.first_payment_on)
    months = (on.year - first.year) * 12 + on.month - first.month
    if months < 0 or months % _STEP[loan.frequency]:
        return None
    last = monthrange(on.year, on.month)[1]
    day = last if loan.month_end else min(first.day, last)
    return months // _STEP[loan.frequency] + 1 if on.day == day else None


def _refuse_or_boundaries() -> dict[int, int]:
    """Prepayment -> number of the installment on its date, or an error before any change."""
    bind = op.get_bind()
    other = bind.execute(
        sa.text("SELECT 1 FROM loan_cost WHERE kind <> 'opening_fee' LIMIT 1")
    ).first()
    if other is not None:
        raise RuntimeError("a loan has costs that the older version cannot keep")
    several = bind.execute(
        sa.text(
            "SELECT 1 FROM loan_payment_link WHERE kind = 'prepayment' AND status = 'applied'"
            " GROUP BY loan_id, seq HAVING count(*) > 1 LIMIT 1"
        )
    ).first()
    if several is not None:
        raise RuntimeError("a prepayment is linked to several charges")
    out: dict[int, int] = {}
    for row in bind.execute(
        sa.text(
            "SELECT e.id, e.on_date, l.signed_on, l.first_payment_on, l.frequency, l.month_end"
            " FROM loan_event e JOIN loan l ON l.id = e.loan_id WHERE e.kind = 'prepayment'"
        )
    ):
        found = _boundary(row, date.fromisoformat(row.on_date))
        if found is None:
            raise RuntimeError("a prepayment is not on the date of an installment")
        out[row.id] = found
    return out


def _links_down(boundaries: dict[int, int]) -> None:
    bind = op.get_bind()
    bind.execute(sa.text("DELETE FROM loan_payment_link WHERE kind = 'disbursement'"))
    rows = _prepayment_links()
    _drop_link_indexes()
    for link, _loan, _due, _movement, _status, event in rows:
        if event not in boundaries:
            bind.execute(sa.text("DELETE FROM loan_payment_link WHERE id = :i"), {"i": link})
            continue
        bind.execute(
            sa.text("UPDATE loan_payment_link SET seq = :s WHERE id = :i"),
            {"s": boundaries[event], "i": link},
        )
    op.drop_index("ux_llink_movement", table_name="loan_payment_link")
    op.drop_index("ix_llink_movement", table_name="loan_payment_link")
    _swap_links("'installment', 'prepayment'", "status = 'applied'")


# --------------------------------------------------------------------------- opening fee


def _opening_fees_up() -> None:
    op.execute(
        sa.text(
            "INSERT INTO loan_cost (loan_id, kind, on_date, amount, paid)"
            " SELECT id, 'opening_fee', signed_on, opening_fee, 'charged' FROM loan"
            " WHERE CAST(opening_fee AS REAL) > 0 ORDER BY id"
        )
    )
    op.execute(sa.text("UPDATE loan SET opening_fee = NULL WHERE opening_fee IS NOT NULL"))


def _opening_fees_down() -> None:
    bind = op.get_bind()
    totals: dict[int, Decimal] = {}
    for loan, amount in bind.execute(sa.text("SELECT loan_id, amount FROM loan_cost")):
        totals[loan] = totals.get(loan, Decimal(0)) + Decimal(amount)
    for loan, total in totals.items():
        bind.execute(
            sa.text("UPDATE loan SET opening_fee = :a WHERE id = :i"),
            {"a": format(total, "f"), "i": loan},
        )


# --------------------------------------------------------------------------- new tables


def _create_tables() -> None:
    op.create_table(
        "advance",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("entity", sa.Text(), nullable=True),
        sa.Column("currency", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), server_default="open", nullable=False),
        sa.Column("closed_on", sa.Date(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "(state = 'closed') = (closed_on IS NOT NULL)",
            name=op.f("ck_advance_closed_on_iff_closed"),
        ),
        sa.CheckConstraint(
            "length(currency) = 3 AND currency NOT GLOB '*[^A-Z]*'",
            name=op.f("ck_advance_currency_fmt"),
        ),
        sa.CheckConstraint(
            "state IN ('open', 'settling', 'closed')", name=op.f("ck_advance_state_enum")
        ),
        sa.CheckConstraint(
            "entity IS NULL OR length(entity) BETWEEN 1 AND 120", name=op.f("ck_advance_entity_len")
        ),
        sa.CheckConstraint("length(name) BETWEEN 1 AND 120", name=op.f("ck_advance_name_len")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_advance")),
    )
    op.create_table(
        "budget_month",
        sa.Column("month", sa.Date(), nullable=False),
        sa.Column("provisional", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint("substr(month, 9) = '01'", name=op.f("ck_budget_month_month_day")),
        sa.CheckConstraint("provisional IN (0, 1)", name=op.f("ck_budget_month_provisional_bool")),
        sa.PrimaryKeyConstraint("month", name=op.f("pk_budget_month")),
    )
    op.create_table(
        "observation_dismissal",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("subject", sa.Text(), nullable=False),
        sa.Column("amount", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "kind IN ('growth', 'overrun', 'price_rise', 'double_charge', 'small_purchases', 'bank_fees')",
            name=op.f("ck_observation_dismissal_kind_enum"),
        ),
        sa.CheckConstraint(
            "length(subject) BETWEEN 1 AND 64 AND subject NOT GLOB '*[^0-9a-f]*'",
            name=op.f("ck_observation_dismissal_subject_fmt"),
        ),
        sa.CheckConstraint(
            "CAST(amount AS REAL) >= 0", name=op.f("ck_observation_dismissal_amount_nonneg")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_observation_dismissal")),
        sa.UniqueConstraint("kind", "subject", name=op.f("uq_observation_dismissal_kind")),
    )
    op.create_table(
        "recurring_answer",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("direction", sa.Text(), nullable=False),
        sa.Column("group_kind", sa.Text(), nullable=False),
        sa.Column("group_key", sa.Text(), nullable=False),
        sa.Column("currency", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("amount", sa.Text(), nullable=False),
        sa.Column("answered_on", sa.Date(), nullable=False),
        sa.CheckConstraint(
            "answer IN ('keep', 'cancel', 'not_recurring')",
            name=op.f("ck_recurring_answer_answer_enum"),
        ),
        sa.CheckConstraint(
            "direction IN ('income', 'expense')", name=op.f("ck_recurring_answer_direction_enum")
        ),
        sa.CheckConstraint(
            "group_kind IN ('group', 'text')", name=op.f("ck_recurring_answer_group_kind_enum")
        ),
        sa.CheckConstraint(
            "length(currency) = 3 AND currency NOT GLOB '*[^A-Z]*'",
            name=op.f("ck_recurring_answer_currency_fmt"),
        ),
        sa.CheckConstraint(
            "length(group_key) = 64 AND group_key NOT GLOB '*[^0-9a-f]*'",
            name=op.f("ck_recurring_answer_group_key_fmt"),
        ),
        sa.CheckConstraint(
            "CAST(amount AS REAL) >= 0", name=op.f("ck_recurring_answer_amount_nonneg")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_recurring_answer")),
        sa.UniqueConstraint(
            "direction",
            "group_kind",
            "group_key",
            "currency",
            name=op.f("uq_recurring_answer_direction"),
        ),
    )
    op.create_table(
        "budget_line",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=True),
        sa.Column("direction", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("amount", sa.Text(), nullable=False),
        sa.Column("origin", sa.Text(), nullable=False),
        sa.Column("valid_from", sa.Date(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "direction IN ('income', 'expense')", name=op.f("ck_budget_line_direction_enum")
        ),
        sa.CheckConstraint(
            "kind <> 'contingency' OR category_id IS NULL",
            name=op.f("ck_budget_line_contingency_without_category"),
        ),
        sa.CheckConstraint(
            "kind <> 'limit' OR category_id IS NOT NULL",
            name=op.f("ck_budget_line_limit_with_category"),
        ),
        sa.CheckConstraint(
            "kind IN ('usual', 'contingency', 'limit')", name=op.f("ck_budget_line_kind_enum")
        ),
        sa.CheckConstraint(
            "origin IN ('proposed', 'edited')", name=op.f("ck_budget_line_origin_enum")
        ),
        sa.CheckConstraint(
            "substr(valid_from, 9) = '01'", name=op.f("ck_budget_line_valid_from_day")
        ),
        sa.CheckConstraint("CAST(amount AS REAL) >= 0", name=op.f("ck_budget_line_amount_nonneg")),
        sa.ForeignKeyConstraint(
            ["category_id"],
            ["category.id"],
            name=op.f("fk_budget_line_category_id_category"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_budget_line")),
    )
    op.create_index("ix_budget_line_category", "budget_line", ["category_id"], unique=False)

    op.create_table(
        "budget_month_line",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("month", sa.Date(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=True),
        sa.Column("direction", sa.Text(), nullable=False),
        sa.Column("receipts", sa.Text(), nullable=False),
        sa.Column("usual", sa.Text(), nullable=False),
        sa.Column("special", sa.Text(), nullable=False),
        sa.Column("total", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "direction IN ('income', 'expense')", name=op.f("ck_budget_month_line_direction_enum")
        ),
        sa.CheckConstraint(
            "kind = 'category' OR category_id IS NULL",
            name=op.f("ck_budget_month_line_category_only_in_category"),
        ),
        sa.CheckConstraint(
            "kind IN ('category', 'contingency', 'loan_principal')",
            name=op.f("ck_budget_month_line_kind_enum"),
        ),
        sa.ForeignKeyConstraint(
            ["category_id"],
            ["category.id"],
            name=op.f("fk_budget_month_line_category_id_category"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["month"],
            ["budget_month.month"],
            name=op.f("fk_budget_month_line_month_budget_month"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_budget_month_line")),
    )
    op.create_index(
        "ix_budget_month_line_category", "budget_month_line", ["category_id"], unique=False
    )

    op.create_table(
        "budget_special",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=True),
        sa.Column("group_key", sa.Text(), nullable=True),
        sa.Column("direction", sa.Text(), nullable=False),
        sa.Column("month_of_year", sa.Integer(), nullable=False),
        sa.Column("amount", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("valid_from", sa.Date(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "direction IN ('income', 'expense')", name=op.f("ck_budget_special_direction_enum")
        ),
        sa.CheckConstraint(
            "group_key IS NULL OR (length(group_key) = 64 AND group_key NOT GLOB '*[^0-9a-f]*')",
            name=op.f("ck_budget_special_group_key_fmt"),
        ),
        sa.CheckConstraint(
            "state IN ('possible', 'accepted', 'declined')",
            name=op.f("ck_budget_special_state_enum"),
        ),
        sa.CheckConstraint(
            "substr(valid_from, 9) = '01'", name=op.f("ck_budget_special_valid_from_day")
        ),
        sa.CheckConstraint(
            "typeof(month_of_year) = 'integer' AND month_of_year BETWEEN 1 AND 12",
            name=op.f("ck_budget_special_month_range"),
        ),
        sa.CheckConstraint(
            "(category_id IS NULL) <> (group_key IS NULL)",
            name=op.f("ck_budget_special_category_or_group"),
        ),
        sa.CheckConstraint(
            "CAST(amount AS REAL) >= 0", name=op.f("ck_budget_special_amount_nonneg")
        ),
        sa.ForeignKeyConstraint(
            ["category_id"],
            ["category.id"],
            name=op.f("fk_budget_special_category_id_category"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_budget_special")),
    )
    op.create_index("ix_budget_special_category", "budget_special", ["category_id"], unique=False)

    op.create_table(
        "account_up_to_date",
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("on_date", sa.Date(), nullable=False),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["account.id"],
            name=op.f("fk_account_up_to_date_account_id_account"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("account_id", name=op.f("pk_account_up_to_date")),
    )
    op.create_table(
        "loan_cost",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("loan_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("on_date", sa.Date(), nullable=False),
        sa.Column("amount", sa.Text(), nullable=False),
        sa.Column("paid", sa.Text(), server_default="charged", nullable=False),
        sa.Column("disbursement_id", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "disbursement_id IS NULL OR paid = 'withheld'",
            name=op.f("ck_loan_cost_disbursement_only_withheld"),
        ),
        sa.CheckConstraint(
            "kind <> 'other' OR detail IS NOT NULL", name=op.f("ck_loan_cost_detail_in_other")
        ),
        sa.CheckConstraint(
            "kind IN ('opening_fee', 'appraisal', 'notary', 'registry', 'agency', 'taxes', 'broker', 'other')",
            name=op.f("ck_loan_cost_kind_enum"),
        ),
        sa.CheckConstraint("paid IN ('charged', 'withheld')", name=op.f("ck_loan_cost_paid_enum")),
        sa.CheckConstraint("CAST(amount AS REAL) > 0", name=op.f("ck_loan_cost_amount_pos")),
        sa.CheckConstraint(
            "detail IS NULL OR length(detail) BETWEEN 1 AND 120",
            name=op.f("ck_loan_cost_detail_len"),
        ),
        sa.ForeignKeyConstraint(
            ["disbursement_id"],
            ["loan_event.id"],
            name=op.f("fk_loan_cost_disbursement_id_loan_event"),
            ondelete="NO ACTION",
        ),
        sa.ForeignKeyConstraint(
            ["loan_id"], ["loan.id"], name=op.f("fk_loan_cost_loan_id_loan"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_loan_cost")),
    )
    op.create_index("ix_loan_cost_disbursement", "loan_cost", ["disbursement_id"], unique=False)
    op.create_index("ix_loan_cost_loan", "loan_cost", ["loan_id"], unique=False)

    op.create_table(
        "advance_item",
        sa.Column("movement_id", sa.Integer(), nullable=False),
        sa.Column("advance_id", sa.Integer(), nullable=False),
        sa.Column("own_amount", sa.Text(), nullable=False),
        sa.Column("closing_amount", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "CAST(closing_amount AS REAL) >= 0", name=op.f("ck_advance_item_closing_nonneg")
        ),
        sa.CheckConstraint(
            "CAST(own_amount AS REAL) >= 0", name=op.f("ck_advance_item_own_nonneg")
        ),
        sa.ForeignKeyConstraint(
            ["advance_id"],
            ["advance.id"],
            name=op.f("fk_advance_item_advance_id_advance"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["movement_id"],
            ["movement.id"],
            name=op.f("fk_advance_item_movement_id_movement"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("movement_id", name=op.f("pk_advance_item")),
    )
    op.create_index("ix_advance_item_advance", "advance_item", ["advance_id"], unique=False)

    op.create_table(
        "loan_cost_movement",
        sa.Column("movement_id", sa.Integer(), nullable=False),
        sa.Column("cost_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["cost_id"],
            ["loan_cost.id"],
            name=op.f("fk_loan_cost_movement_cost_id_loan_cost"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["movement_id"],
            ["movement.id"],
            name=op.f("fk_loan_cost_movement_movement_id_movement"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("movement_id", name=op.f("pk_loan_cost_movement")),
    )
    op.create_index("ix_loan_cost_movement_cost", "loan_cost_movement", ["cost_id"], unique=False)
    op.create_index(
        "ux_budget_line",
        "budget_line",
        [sa.text("coalesce(category_id, 0)"), "direction", "kind", "valid_from"],
        unique=True,
    )
    op.create_index(
        "ux_budget_special",
        "budget_special",
        [
            sa.text("coalesce(category_id, 0)"),
            sa.text("coalesce(group_key, '')"),
            "direction",
            "month_of_year",
            "valid_from",
        ],
        unique=True,
    )
    op.create_index(
        "ux_budget_month_line",
        "budget_month_line",
        ["month", "kind", sa.text("coalesce(category_id, 0)"), "direction"],
        unique=True,
    )


def upgrade() -> None:
    _links_up()
    _rebuild_events_up()
    _create_tables()
    _opening_fees_up()
    op.execute(
        sa.text(
            "ALTER TABLE movement ADD COLUMN budget_month DATE"
            " CONSTRAINT ck_movement_budget_month_day"
            " CHECK (budget_month IS NULL OR substr(budget_month, 9) = '01')"
        )
    )


def downgrade() -> None:
    boundaries = _refuse_or_boundaries()
    op.execute(sa.text("ALTER TABLE movement DROP COLUMN budget_month"))
    _opening_fees_down()
    for table in _NEW_TABLES:
        op.drop_table(table)
    _links_down(boundaries)
    _rebuild_events_down()
