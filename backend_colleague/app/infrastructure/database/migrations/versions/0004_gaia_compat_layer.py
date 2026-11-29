"""GAIA compatibility layer: accounts, OTP requests, camera commands.

Additive only (three new tables); no colleague table or view is altered.

Revision ID: 0004_gaia_compat_layer
Revises: 0003_agent_a_conversations
Create Date: 2026-11-29
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from app.infrastructure.database.base import UTCDateTime

revision = "0004_gaia_compat_layer"
down_revision = "0003_agent_a_conversations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "compat_accounts",
        sa.Column("user_id", sa.String(64), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("username", sa.String(24), nullable=True),
        sa.Column("username_lc", sa.String(24), nullable=True, unique=True),
        sa.Column("phone", sa.String(20), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(256), nullable=True),
        sa.Column("theme", sa.String(8), nullable=False, server_default="system"),
        sa.Column("status", sa.String(12), nullable=False, server_default="pending"),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("activated_at", UTCDateTime(), nullable=True),
    )
    op.create_table(
        "compat_otp_requests",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.String(64), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("phone", sa.String(20), nullable=False),
        sa.Column("purpose", sa.String(8), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="pending"),
        sa.Column("otp_hash", sa.String(64), nullable=True),
        sa.Column("expires_at", UTCDateTime(), nullable=True),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("sent_at", UTCDateTime(), nullable=True),
        sa.Column("verified_at", UTCDateTime(), nullable=True),
        sa.Column("consumed_at", UTCDateTime(), nullable=True),
    )
    op.create_index("ix_compat_otp_status_created", "compat_otp_requests", ["status", "created_at"])
    op.create_table(
        "compat_camera_commands",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True, autoincrement=True),
        sa.Column("device_id", sa.String(64), sa.ForeignKey("devices.id", ondelete="CASCADE"), nullable=False),
        sa.Column("requested_at", UTCDateTime(), nullable=False),
        sa.Column("completed_at", UTCDateTime(), nullable=True),
        sa.Column("image_path", sa.String(500), nullable=True),
    )
    op.create_index("ix_compat_camera_device", "compat_camera_commands", ["device_id", "completed_at"])


def downgrade() -> None:
    op.drop_index("ix_compat_camera_device", table_name="compat_camera_commands")
    op.drop_table("compat_camera_commands")
    op.drop_index("ix_compat_otp_status_created", table_name="compat_otp_requests")
    op.drop_table("compat_otp_requests")
    op.drop_table("compat_accounts")
