"""create global_data_actions table

Revision ID: 5f5f02993b9e
Revises: 465c1c3ad988
Create Date: 2026-12-15 23:57:22.957824

"""

from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import uuid4

import sqlalchemy as sa
from alembic import op

revision: str = "5f5f02993b9e"
down_revision: str | Sequence[str] | None = "465c1c3ad988"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DEFAULT_GLOBAL_ACTIONS = ("select", "insert", "update", "delete", "manage")


def upgrade() -> None:
    global_table = op.create_table(
        "global_data_actions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_global_data_actions_name"),
        "global_data_actions",
        ["name"],
        unique=True,
    )

    now = datetime.now(UTC)
    op.bulk_insert(
        global_table,
        [{"id": uuid4(), "name": name, "created_at": now} for name in DEFAULT_GLOBAL_ACTIONS],
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_global_data_actions_name"), table_name="global_data_actions")
    op.drop_table("global_data_actions")
