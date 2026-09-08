"""v5.5.0: retention_policy table for Postgres-backed per-user retention.

The v5.4.0 retention policy store is in-memory. For
multi-user installs, the override needs to survive
restarts (same pattern as the v5.1.0 credentials +
fact stores and the v5.3.0 OAuth state store).

Storage:
- One row per user_id (user_id is the PK)
- daily / weekly / monthly integers
- created_at + updated_at timestamps

Hard rules:
- user_id is UUID, PK
- daily/weekly/monthly are in the global bounds
  (1..30 / 1..12 / 1..12) — enforced in code, not in
  the schema (for migration simplicity)
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


# revision identifiers, used by Alembic.
revision = "20260915_0010"
down_revision = "20260915_0009"  # oauth_state
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "retention_policy",
        sa.Column("user_id", UUID(as_uuid=True), primary_key=True),
        sa.Column("daily", sa.Integer, nullable=False, server_default="7"),
        sa.Column("weekly", sa.Integer, nullable=False, server_default="4"),
        sa.Column("monthly", sa.Integer, nullable=False, server_default="3"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("retention_policy")
