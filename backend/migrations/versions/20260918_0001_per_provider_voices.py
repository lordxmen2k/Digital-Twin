"""Migration 0017: per-provider voice IDs on twins.

When TTS_PROVIDER switched between MiniMax (English_Upbeat_Woman, etc.)
and Piper (en_US-amy-medium, etc.), the existing single voice_id column
broke because the IDs are provider-specific. A user with a MiniMax voice
saved would get 'Unknown Piper voice: English_Upbeat_Woman' if they
switched to Piper.

This migration adds two new columns:
  - piper_voice_id    VARCHAR(100) NULL  -- the user's Piper voice
  - minimax_voice_id  VARCHAR(100) NULL  -- the user's MiniMax voice

The original `current_voice_id` column is preserved as the "default"
when a provider-specific value isn't set. On first read after a
provider switch, if the new provider's column is NULL, the system
falls back to the provider's default voice (en_US-amy-medium for Piper,
English_Trustworth_Man for MiniMax).

Behavior:
  1. Switching TTS_PROVIDER never breaks - each provider has its own saved voice
  2. Both new columns are nullable so existing rows don't need data
  3. New code paths write to both columns when the user picks a voice

Migration is idempotent via ALTER TABLE ADD COLUMN IF NOT EXISTS.

Note: app/db/models.py:Twin needs the corresponding columns added.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = "20260918_0001"
down_revision = "20260916_0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Piper voice - per-user Piper voice preference
    op.execute(
        "ALTER TABLE twins ADD COLUMN IF NOT EXISTS piper_voice_id "
        "VARCHAR(100)"
    )
    # MiniMax voice - per-user MiniMax voice preference (the original curated list)
    op.execute(
        "ALTER TABLE twins ADD COLUMN IF NOT EXISTS minimax_voice_id "
        "VARCHAR(100)"
    )
    # Also store the display names so the UI can render the picker without
    # needing to know which provider is active
    op.execute(
        "ALTER TABLE twins ADD COLUMN IF NOT EXISTS piper_voice_name "
        "VARCHAR(100)"
    )
    op.execute(
        "ALTER TABLE twins ADD COLUMN IF NOT EXISTS minimax_voice_name "
        "VARCHAR(100)"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS minimax_voice_name")
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS piper_voice_name")
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS minimax_voice_id")
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS piper_voice_id")
