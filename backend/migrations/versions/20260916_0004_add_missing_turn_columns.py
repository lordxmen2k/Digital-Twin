"""Migration 0018: add 3 missing columns to turns.

Same class of bug as migrations 20260916_0001, 0002, 0003:
the Turn model gained columns that were never added to the DB.

Columns added by this migration (all on the `turns` table):

  - user_id                  UUID    NULL
        The user who created this turn. Nullable because some
        historical turns may have been created before this column
        existed (no backfill). Indexed for fast user lookups.
  - user_audio_was_voice     BOOLEAN NOT NULL DEFAULT TRUE
        True if the user message came in as a Telegram voice
        message (vs. text). Used by the analytics dashboard.
  - twin_audio_duration_s    FLOAT   NULL
        Duration of the twin's voice reply in seconds. Nullable
        because text-only turns have no audio.

NOT NULL with default where appropriate. IF NOT EXISTS makes this
migration idempotent.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = "20260916_0004"
down_revision = "20260916_0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE turns ADD COLUMN IF NOT EXISTS user_id UUID"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_turns_user_id ON turns (user_id)"
    )
    op.execute(
        "ALTER TABLE turns ADD COLUMN IF NOT EXISTS user_audio_was_voice "
        "BOOLEAN NOT NULL DEFAULT TRUE"
    )
    op.execute(
        "ALTER TABLE turns ADD COLUMN IF NOT EXISTS twin_audio_duration_s FLOAT"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE turns DROP COLUMN IF EXISTS twin_audio_duration_s")
    op.execute("ALTER TABLE turns DROP COLUMN IF EXISTS user_audio_was_voice")
    op.execute("DROP INDEX IF EXISTS ix_turns_user_id")
    op.execute("ALTER TABLE turns DROP COLUMN IF EXISTS user_id")
