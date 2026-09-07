"""credentials_vault — v4.7.0 secure user credentials + integrations

Revision ID: 20260915_0007
Revises: 20260915_0006
Create Date: 2026-09-15 20:00:00.000000

Adds the v4.7.0 credentials vault runtime. Purely additive.

New table:
- user_credentials: per-(user, service) encrypted token
  Each row stores ONE Fernet-encrypted personal token for a
  service the user has connected (Spotify, Strava, Notion,
  Todoist, Pocket in v4.7.0). Tokens are encrypted at rest
  with the user's per-user master key.

Modified:
- user_preferences: add credentials_master_key column. Stores
  the per-user Fernet key used to encrypt/decrypt that user's
  credentials. Set on first credential save, never returned
  in any API response, never logged.

  Also adds 2 audit columns used by the v4.7.0 credentials
  page (no PHI, just timestamps for the UI):
  - credentials_created_at: when the first credential was added
  - credentials_last_used_at: most recent successful API call

  We do NOT log token values, service_ids together with user_ids
  in any third-party-facing log, or the contents of any
  user_credentials row in any log statement. The
  credentials_vault.fetch() helper returns a token only to
  the skill runner's outbound call layer.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID


revision: str = "20260915_0007"
down_revision: Union[str, None] = "20260915_0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, None] = None


def upgrade() -> None:
    # user_credentials table
    op.execute("""
        CREATE TABLE IF NOT EXISTS user_credentials (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id UUID NOT NULL
                REFERENCES users(id) ON DELETE CASCADE,
            service_id VARCHAR(40) NOT NULL,
            label VARCHAR(120),
            encrypted_value BYTEA NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
            last_used_at TIMESTAMP WITH TIME ZONE,
            revoked_at TIMESTAMP WITH TIME ZONE,
            key_version INTEGER NOT NULL DEFAULT 1,
            UNIQUE(user_id, service_id)
        );
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_user_credentials_user_id
        ON user_credentials(user_id);
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_user_credentials_user_service
        ON user_credentials(user_id, service_id)
        WHERE revoked_at IS NULL;
    """)

    # user_preferences additions
    op.execute("""
        ALTER TABLE user_preferences
        ADD COLUMN IF NOT EXISTS credentials_master_key TEXT;
    """)
    op.execute("""
        ALTER TABLE user_preferences
        ADD COLUMN IF NOT EXISTS credentials_created_at TIMESTAMP WITH TIME ZONE;
    """)
    op.execute("""
        ALTER TABLE user_preferences
        ADD COLUMN IF NOT EXISTS credentials_last_used_at TIMESTAMP WITH TIME ZONE;
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE user_preferences
        DROP COLUMN IF EXISTS credentials_last_used_at;
    """)
    op.execute("""
        ALTER TABLE user_preferences
        DROP COLUMN IF EXISTS credentials_created_at;
    """)
    op.execute("""
        ALTER TABLE user_preferences
        DROP COLUMN IF EXISTS credentials_master_key;
    """)
    op.execute("DROP TABLE IF EXISTS user_credentials;")
