"""add sso_subject to users and allow password-less SSO accounts

Revision ID: b7d2e4f6a813
Revises: 3a8d6e2c4b91
Create Date: 2026-12-16 10:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b7d2e4f6a813"
down_revision: str | Sequence[str] | None = "3a8d6e2c4b91"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("sso_subject", sa.String(length=255), nullable=True))
    op.create_index(op.f("ix_users_sso_subject"), "users", ["sso_subject"], unique=True)
    op.alter_column("users", "password_hash", existing_type=sa.String(length=255), nullable=True)


def downgrade() -> None:
    # SSO-only accounts get an unusable password hash so they cannot sign in locally
    op.execute("UPDATE users SET password_hash = '!' WHERE password_hash IS NULL")
    op.alter_column(
        "users", "password_hash", existing_type=sa.String(length=255), nullable=False
    )
    op.drop_index(op.f("ix_users_sso_subject"), table_name="users")
    op.drop_column("users", "sso_subject")
