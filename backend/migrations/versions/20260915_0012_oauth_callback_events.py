"""Migration 0012: oauth_callback_events table (v5.8.0)

The v5.7.0 InMemoryCallbackEventStore is process-local.
v5.8.0 adds a Postgres-backed implementation so the
cross-tab callback signaling works across multiple
butler processes (multi-user / multi-instance installs).

The table stores the most recent callback event per
(user_id, service_id) pair. Older events are garbage
collected via cleanup_expired() (60-second TTL).
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = "0012_oauth_callback_events"
down_revision = "0011_oauth_refresh_log"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "oauth_callback_events",
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("service_id", sa.Text(), nullable=False),
        sa.Column("event_id", sa.Text(), nullable=False),
        sa.Column("completed_at", sa.Float(), nullable=False),
        sa.Column("success", sa.Boolean(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("user_id", "service_id"),
    )
    op.create_index(
        "idx_oauth_callback_events_completed_at",
        "oauth_callback_events",
        ["completed_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "idx_oauth_callback_events_completed_at",
        table_name="oauth_callback_events",
    )
    op.drop_table("oauth_callback_events")
