"""Add software collection audit columns and activation boundary.

Revision ID: 0002_sensor_collection_events
Revises: 0001_initial_schema
Create Date: 2026-11-28
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from app.infrastructure.database.base import UTCDateTime

revision = "0002_sensor_collection_events"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "sensor_state_events",
        sa.Column("previous_state", sa.String(24), nullable=True),
    )
    op.add_column(
        "sensor_state_events",
        sa.Column("event_source", sa.String(32), nullable=False, server_default="device"),
    )
    op.add_column(
        "sensor_state_events",
        sa.Column("sequence_no", sa.Integer(), nullable=True),
    )
    op.create_index(
        "ix_sensor_state_device_toggle_seq",
        "sensor_state_events",
        ["device_id", "toggle", "sequence_no"],
    )

    op.add_column(
        "devices",
        sa.Column("collection_control_enabled_at", UTCDateTime(), nullable=True),
    )
    # Pre-existing devices enter software collection control at migration time without
    # retroactively invalidating historical telemetry recorded prior to this boundary.
    op.execute(
        sa.text(
            "UPDATE devices SET collection_control_enabled_at = CURRENT_TIMESTAMP "
            "WHERE collection_control_enabled_at IS NULL"
        )
    )


def downgrade() -> None:
    op.drop_column("devices", "collection_control_enabled_at")
    op.drop_index("ix_sensor_state_device_toggle_seq", table_name="sensor_state_events")
    op.drop_column("sensor_state_events", "sequence_no")
    op.drop_column("sensor_state_events", "event_source")
    op.drop_column("sensor_state_events", "previous_state")
