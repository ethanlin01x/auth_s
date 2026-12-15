"""add is_admin to users and owner_id to data_sources

Revision ID: 9c4b2a8f1e07
Revises: 5f5f02993b9e
Create Date: 2026-12-16 00:10:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9c4b2a8f1e07"
down_revision: str | Sequence[str] | None = "5f5f02993b9e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "is_admin",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )

    # Promote existing bootstrap admin user (or earliest user if none is named 'admin')
    op.execute(sa.text("UPDATE users SET is_admin = TRUE WHERE username = 'admin'"))
    op.execute(
        sa.text(
            """
            UPDATE users
            SET is_admin = TRUE
            WHERE id = (
                SELECT id FROM users ORDER BY created_at ASC LIMIT 1
            )
            AND NOT EXISTS (SELECT 1 FROM users WHERE is_admin = TRUE)
            """
        )
    )

    op.add_column(
        "data_sources",
        sa.Column("owner_id", sa.Uuid(), nullable=True),
    )
    op.create_index(
        op.f("ix_data_sources_owner_id"),
        "data_sources",
        ["owner_id"],
        unique=False,
    )
    op.create_foreign_key(
        "fk_data_sources_owner_id_users",
        "data_sources",
        "users",
        ["owner_id"],
        ["id"],
        ondelete="RESTRICT",
    )

    # Backfill existing data_sources to an admin user before enforcing NOT NULL
    op.execute(
        sa.text(
            """
            UPDATE data_sources
            SET owner_id = (
                SELECT id FROM users ORDER BY is_admin DESC, created_at ASC LIMIT 1
            )
            WHERE owner_id IS NULL
            """
        )
    )
    op.alter_column("data_sources", "owner_id", nullable=False)


def downgrade() -> None:
    op.drop_constraint("fk_data_sources_owner_id_users", "data_sources", type_="foreignkey")
    op.drop_index(op.f("ix_data_sources_owner_id"), table_name="data_sources")
    op.drop_column("data_sources", "owner_id")
    op.drop_column("users", "is_admin")
