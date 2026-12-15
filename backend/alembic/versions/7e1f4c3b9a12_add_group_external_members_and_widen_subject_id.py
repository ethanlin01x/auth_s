"""add group_external_members and widen data_grants.subject_id

Revision ID: 7e1f4c3b9a12
Revises: 9c4b2a8f1e07
Create Date: 2026-12-16 00:25:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7e1f4c3b9a12"
down_revision: str | Sequence[str] | None = "9c4b2a8f1e07"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "group_external_members",
        sa.Column("group_id", sa.Uuid(), nullable=False),
        sa.Column("user_identifier", sa.String(length=128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["group_id"], ["groups.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("group_id", "user_identifier"),
    )
    op.create_index(
        op.f("ix_group_external_members_user_identifier"),
        "group_external_members",
        ["user_identifier"],
        unique=False,
    )

    op.alter_column(
        "data_grants",
        "subject_id",
        existing_type=sa.String(length=64),
        type_=sa.String(length=128),
        existing_nullable=False,
    )


def downgrade() -> None:
    op.alter_column(
        "data_grants",
        "subject_id",
        existing_type=sa.String(length=128),
        type_=sa.String(length=64),
        existing_nullable=False,
    )
    op.drop_index(
        op.f("ix_group_external_members_user_identifier"),
        table_name="group_external_members",
    )
    op.drop_table("group_external_members")
