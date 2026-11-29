"""Add LLM TTFT and active provider telemetry columns to usage_records.

Revision ID: 0009
Revises: 0008
"""

revision = "0009"
down_revision = "0008"

from alembic import op
import sqlalchemy as sa


def upgrade() -> None:
    op.add_column("usage_records", sa.Column("llm_ttft_ms", sa.Float(), nullable=True))
    op.add_column("usage_records", sa.Column("stt_provider", sa.String(length=64), nullable=True))
    op.add_column("usage_records", sa.Column("llm_provider", sa.String(length=64), nullable=True))
    op.add_column("usage_records", sa.Column("tts_provider", sa.String(length=64), nullable=True))


def downgrade() -> None:
    op.drop_column("usage_records", "tts_provider")
    op.drop_column("usage_records", "llm_provider")
    op.drop_column("usage_records", "stt_provider")
    op.drop_column("usage_records", "llm_ttft_ms")
