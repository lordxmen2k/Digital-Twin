"""Migration 0014: shares table (v6.0)

Adds the v6.0 share-mode table.

New table:
- shares: per-user share link
  columns: share_id (PK, 32+ chars url-safe),
  owner_user_id, share_type (read-only / interact /
  full), shared_with_email, label, created_at,
  expires_at, revoked_at, access_count,
  last_accessed_at

The friend accesses the butler via /share/{share_id}.
The share_id is ~192 bits of entropy, which is
enough to prevent guessing attacks.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = "0014_shares"
down_revision = "0013_credential_expiry"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "shares",
        sa.Column("share_id", sa.Text(), nullable=False),
        sa.Column("owner_user_id", sa.Text(), nullable=False),
        sa.Column("share_type", sa.Text(), nullable=False),
        sa.Column("shared_with_email", sa.Text(), nullable=True),
        sa.Column("label", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("expires_at", sa.Float(), nullable=True),
        sa.Column("revoked_at", sa.Float(), nullable=True),
        sa.Column("access_count", sa.Integer(),
                  nullable=False, server_default="0"),
        sa.Column("last_accessed_at", sa.Float(), nullable=True),
        sa.PrimaryKeyConstraint("share_id"),
    )
    op.create_index(
        "idx_shares_owner",
        "shares",
        ["owner_user_id"],
    )
    op.create_index(
        "idx_shares_expires",
        "shares",
        ["expires_at"],
    )


def downgrade() -> None:
    op.drop_index("idx_shares_expires", table_name="shares")
    op.drop_index("idx_shares_owner", table_name="shares")
    op.drop_table("shares")
