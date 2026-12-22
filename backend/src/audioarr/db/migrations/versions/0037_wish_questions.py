"""Questions of a request to the person who asked for it, instead of a rejection.

``wish_questions`` holds what AudioARR or an admin asks about a wish and what the person
answered (``core/questions.py``). The occasion ``question`` ("Frage an dich") is added to the
stored notification choices: a question waits for the person, so everyone hears about it.

Revision ID: 0037
Revises: 0035
Create Date: 2026-11-24
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0037"
down_revision: str | None = "0035"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_preferences = sa.table(
    "notification_preferences",
    sa.column("user_id", sa.Integer()),
    sa.column("events", sa.JSON()),
)


def upgrade() -> None:
    op.create_table(
        "wish_questions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("wish_id", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(length=32), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("asked_by", sa.String(length=255), nullable=True),
        sa.Column("text", sa.Text(), nullable=True),
        sa.Column("params", sa.JSON(), nullable=False),
        sa.Column("offer_book_id", sa.Integer(), nullable=True),
        sa.Column("offer_edition_id", sa.Integer(), nullable=True),
        sa.Column("answer", sa.String(length=8), nullable=True),
        sa.Column("answer_text", sa.Text(), nullable=True),
        sa.Column("answered_by", sa.String(length=255), nullable=True),
        sa.Column("asked_at", sa.DateTime(), nullable=False),
        sa.Column("answered_at", sa.DateTime(), nullable=True),
        sa.Column("reminder_sent_at", sa.DateTime(), nullable=True),
        sa.Column("closed_at", sa.DateTime(), nullable=True),
        sa.Column("undo", sa.JSON(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["offer_book_id"],
            ["books.id"],
            name=op.f("fk_wish_questions_offer_book_id_books"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["offer_edition_id"],
            ["editions.id"],
            name=op.f("fk_wish_questions_offer_edition_id_editions"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["wish_id"],
            ["wishes.id"],
            name=op.f("fk_wish_questions_wish_id_wishes"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_wish_questions")),
    )
    with op.batch_alter_table("wish_questions", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_wish_questions_offer_book_id"), ["offer_book_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_wish_questions_offer_edition_id"), ["offer_edition_id"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_wish_questions_state"), ["state"], unique=False)
        batch_op.create_index(batch_op.f("ix_wish_questions_wish_id"), ["wish_id"], unique=False)

    connection = op.get_bind()
    for user_id, events in connection.execute(
        sa.select(_preferences.c.user_id, _preferences.c.events)
    ).all():
        chosen = list(events or [])
        if "question" not in chosen:
            connection.execute(
                _preferences.update()
                .where(_preferences.c.user_id == user_id)
                .values(events=sorted([*chosen, "question"]))
            )


def downgrade() -> None:
    connection = op.get_bind()
    for user_id, events in connection.execute(
        sa.select(_preferences.c.user_id, _preferences.c.events)
    ).all():
        chosen = list(events or [])
        if "question" in chosen:
            connection.execute(
                _preferences.update()
                .where(_preferences.c.user_id == user_id)
                .values(events=[event for event in chosen if event != "question"])
            )
    with op.batch_alter_table("wish_questions", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_wish_questions_wish_id"))
        batch_op.drop_index(batch_op.f("ix_wish_questions_state"))
        batch_op.drop_index(batch_op.f("ix_wish_questions_offer_edition_id"))
        batch_op.drop_index(batch_op.f("ix_wish_questions_offer_book_id"))
    op.drop_table("wish_questions")
