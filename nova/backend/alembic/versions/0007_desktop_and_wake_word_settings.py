"""Add desktop_actions_enabled, wake_word_enabled, and wake_word to users table.

Revision ID: 0007
Revises: 0006
"""

revision = "0007"
down_revision = "0006"

from alembic import op
import sqlalchemy as sa


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "desktop_actions_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
    )
    op.add_column(
        "users",
        sa.Column(
            "wake_word_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.add_column(
        "users",
        sa.Column(
            "wake_word",
            sa.String(50),
            nullable=False,
            server_default="jarvis",
        ),
    )


def downgrade() -> None:
    op.drop_column("users", "wake_word")
    op.drop_column("users", "wake_word_enabled")
    op.drop_column("users", "desktop_actions_enabled")

