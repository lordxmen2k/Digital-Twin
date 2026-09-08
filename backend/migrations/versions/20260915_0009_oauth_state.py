"""v5.3.0: oauth_state table for Postgres-backed OAuth state.

The v5.2.0 OAuth state store is in-memory. v5.3.0 ships a
Postgres-backed store that survives restarts.

Storage:
- One row per state token (state_token is the PK; already
  43 chars of URL-safe base64, so we can use it as the PK
  without collision risk)
- Index on user_id for per-user cleanup
- Index on created_at for the periodic expiry sweep

Hard rules:
- state_token is the PK (no surrogate id needed)
- user_id is UUID, indexed
- service_id is varchar(40) — same as user_credentials
- code_verifier is varchar(128) — PKCE verifier is 64 chars
- redirect_after is varchar(500) — generous cap
- created_at is timestamptz — used for TTL calculation
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


# revision identifiers, used by Alembic.
revision = "20260915_0009"
down_revision = "20260915_0008"  # user_stated_facts
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "oauth_state",
        sa.Column("state_token", sa.String(64), primary_key=True),
        sa.Column("user_id", UUID(as_uuid=True), nullable=False),
        sa.Column("service_id", sa.String(40), nullable=False),
        sa.Column("code_verifier", sa.String(128), nullable=True),
        sa.Column("redirect_after", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_oauth_state_user_id",
        "oauth_state",
        ["user_id"],
    )
    op.create_index(
        "ix_oauth_state_created_at",
        "oauth_state",
        ["created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_oauth_state_created_at", table_name="oauth_state")
    op.drop_index("ix_oauth_state_user_id", table_name="oauth_state")
    op.drop_table("oauth_state")
