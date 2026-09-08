"""v5.6.0: oauth_refresh_log table for the token refresh audit trail.

The v5.6.0 InMemoryRefreshLog is process-local. For
multi-user installs, the audit trail needs to survive
restarts. Same pattern as the v5.1.0 / v5.3.0 / v5.5.0
stores.

Storage:
- One row per refresh attempt (success or failure)
- user_id is UUID
- service_id is varchar(40) (same as user_credentials)
- credential_id is UUID
- refreshed_at is timestamptz (for ordering + cleanup)
- success is boolean
- error is text (nullable; the error message if !success)

Hard rules:
- user_id is UUID, indexed (per-user queries)
- service_id is varchar(40), indexed (per-service queries)
- refreshed_at is timestamptz, indexed (cleanup + ordering)
- success is boolean (NOT NULL)
- error is text (NULL when success)
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


# revision identifiers, used by Alembic.
revision = "20260915_0011"
down_revision = "20260915_0010"  # retention_policy
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "oauth_refresh_log",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", UUID(as_uuid=True), nullable=False),
        sa.Column("service_id", sa.String(40), nullable=False),
        sa.Column("credential_id", UUID(as_uuid=True), nullable=False),
        sa.Column("refreshed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("success", sa.Boolean, nullable=False),
        sa.Column("error", sa.Text, nullable=True),
    )
    op.create_index(
        "ix_oauth_refresh_log_user_id",
        "oauth_refresh_log",
        ["user_id"],
    )
    op.create_index(
        "ix_oauth_refresh_log_service_id",
        "oauth_refresh_log",
        ["service_id"],
    )
    op.create_index(
        "ix_oauth_refresh_log_refreshed_at",
        "oauth_refresh_log",
        ["refreshed_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_oauth_refresh_log_refreshed_at", table_name="oauth_refresh_log")
    op.drop_index("ix_oauth_refresh_log_service_id", table_name="oauth_refresh_log")
    op.drop_index("ix_oauth_refresh_log_user_id", table_name="oauth_refresh_log")
    op.drop_table("oauth_refresh_log")
