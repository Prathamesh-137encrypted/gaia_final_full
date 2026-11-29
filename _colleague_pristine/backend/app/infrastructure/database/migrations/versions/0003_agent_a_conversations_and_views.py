"""Add Agent A conversation persistence tables and project language/dimensions on knowledge view.

Revision ID: 0003_agent_a_conversations
Revises: 0002_sensor_collection_events
Create Date: 2026-11-28
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from app.infrastructure.database.base import JSONType, UTCDateTime
from app.infrastructure.database.views import AGENT_KNOWLEDGE_CHUNKS_VIEW_SQL

revision = "0003_agent_a_conversations"
down_revision = "0002_sensor_collection_events"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "assistant_sessions",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.String(64), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("farm_id", sa.String(64), sa.ForeignKey("farms.id", ondelete="SET NULL"), nullable=True),
        sa.Column("plot_id", sa.String(64), sa.ForeignKey("plots.id", ondelete="SET NULL"), nullable=True),
        sa.Column("mode", sa.String(32), nullable=False, server_default="query_my_farm"),
        sa.Column("language", sa.String(8), nullable=False, server_default="en"),
        sa.Column("title", sa.String(200), nullable=False, server_default="Farm Assistant Chat"),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
    )
    op.create_index("ix_assistant_sessions_user_updated", "assistant_sessions", ["user_id", "updated_at"])

    op.create_table(
        "assistant_messages",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column(
            "session_id",
            sa.String(64),
            sa.ForeignKey("assistant_sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("user_id", sa.String(64), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("farm_id", sa.String(64), sa.ForeignKey("farms.id", ondelete="SET NULL"), nullable=True),
        sa.Column("agent_request_id", sa.String(128), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("mode", sa.String(32), nullable=False, server_default="query_my_farm"),
        sa.Column("language", sa.String(8), nullable=False, server_default="en"),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="completed"),
        sa.Column("text_generation_status", sa.String(24), nullable=True),
        sa.Column("structured_response", JSONType, nullable=True),
        sa.Column("warnings", JSONType, nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
    )
    op.create_index("ix_assistant_messages_session_created", "assistant_messages", ["session_id", "created_at"])
    op.create_index("ix_assistant_messages_req", "assistant_messages", ["agent_request_id"])

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(sa.text(AGENT_KNOWLEDGE_CHUNKS_VIEW_SQL))


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            sa.text(
                """
                CREATE OR REPLACE VIEW agent_knowledge_chunks_v AS
                SELECT
                    kc.id, kc.farm_id, kc.plot_id, kc.source_type, kc.source_id,
                    kc.title, kc.content, kc.embedding, kc.embedding_model,
                    kc.embedding_version, kc.time_start, kc.time_end, kc.metadata
                FROM knowledge_chunks kc
                WHERE
                    (current_user <> 'gaia_agent_reader' OR kc.farm_id = NULLIF(current_setting('app.current_farm_id', true), ''))
                    AND (NULLIF(current_setting('app.current_plot_id', true), '') IS NULL OR kc.plot_id = NULLIF(current_setting('app.current_plot_id', true), ''));
                """
            )
        )
    op.drop_index("ix_assistant_messages_req", table_name="assistant_messages")
    op.drop_index("ix_assistant_messages_session_created", table_name="assistant_messages")
    op.drop_table("assistant_messages")
    op.drop_index("ix_assistant_sessions_user_updated", table_name="assistant_sessions")
    op.drop_table("assistant_sessions")
