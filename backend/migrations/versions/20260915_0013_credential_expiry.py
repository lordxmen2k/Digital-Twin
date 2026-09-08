"""Migration 0013: credential_expiry_policies + protected flag (v5.9.0)

Adds:
- credential_expiry_policies (per-user policy)
  columns: user_id (PK), enabled, max_age_days,
  soon_warning_days, protect_recently_used_days,
  created_at, updated_at
- credentials.metadata column (JSONB) — stores the
  'protect' flag + future per-credential metadata
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = "0013_credential_expiry"
down_revision = "0012_oauth_callback_events"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Per-user policy
    op.create_table(
        "credential_expiry_policies",
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False,
                  server_default="false"),
        sa.Column("max_age_days", sa.Integer(), nullable=False,
                  server_default="90"),
        sa.Column("soon_warning_days", sa.Integer(), nullable=False,
                  server_default="7"),
        sa.Column("protect_recently_used_days", sa.Integer(),
                  nullable=False, server_default="1"),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("updated_at", sa.Float(), nullable=False),
        sa.PrimaryKeyConstraint("user_id"),
    )
    # Per-credential metadata (used for 'protect' flag)
    op.add_column(
        "user_credentials",
        sa.Column("metadata", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("user_credentials", "metadata")
    op.drop_table("credential_expiry_policies")
