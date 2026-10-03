"""Create usage_records table for turn metrics and observability telemetry.

Revision ID: 0006
Revises: 0005
"""

revision = "0006"
down_revision = "0005"

from alembic import op
import sqlalchemy as sa


def upgrade() -> None:
    op.create_table(
        "usage_records",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.String(100), nullable=True),
        sa.Column("conversation_id", sa.String(100), nullable=True),
        sa.Column("user_id", sa.String(100), nullable=True),
        sa.Column("turn_index", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("agent_name", sa.String(100), nullable=False),
        sa.Column("routing_reason", sa.String(255), nullable=True),
        sa.Column("stt_latency_ms", sa.Float(), nullable=True),
        sa.Column("llm_latency_ms", sa.Float(), nullable=True),
        sa.Column("tts_latency_ms", sa.Float(), nullable=True),
        sa.Column("tool_latency_ms", sa.Float(), nullable=True),
        sa.Column("total_turn_latency_ms", sa.Float(), nullable=False),
        sa.Column("tool_name", sa.String(100), nullable=True),
        sa.Column("tool_success", sa.Boolean(), nullable=True),
        sa.Column("token_usage_prompt", sa.Integer(), nullable=True),
        sa.Column("token_usage_completion", sa.Integer(), nullable=True),
        sa.Column("token_usage_total", sa.Integer(), nullable=True),
        sa.Column("error_type", sa.String(100), nullable=True),
        sa.Column("error_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_usage_records_session_id", "usage_records", ["session_id"])
    op.create_index("ix_usage_records_conversation_id", "usage_records", ["conversation_id"])
    op.create_index("ix_usage_records_user_id", "usage_records", ["user_id"])
    op.create_index("ix_usage_records_agent_name", "usage_records", ["agent_name"])
    op.create_index("ix_usage_records_tool_name", "usage_records", ["tool_name"])
    op.create_index("ix_usage_records_created_at", "usage_records", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_usage_records_created_at", table_name="usage_records")
    op.drop_index("ix_usage_records_tool_name", table_name="usage_records")
    op.drop_index("ix_usage_records_agent_name", table_name="usage_records")
    op.drop_index("ix_usage_records_user_id", table_name="usage_records")
    op.drop_index("ix_usage_records_conversation_id", table_name="usage_records")
    op.drop_index("ix_usage_records_session_id", table_name="usage_records")
    op.drop_table("usage_records")
