"""Migration 0016: add 5 missing columns to twins.

Same class of bug as migration 20260916_0001 (default_voice_name):
the model gained columns over time but the corresponding ALTER TABLE
ADD COLUMN statements were never written into a migration. The
`INSERT INTO twins` that runs at the end of
/api/onboarding/questionnaire (the Twin row that's created for every
new user) fails with `UndefinedColumnError` on whichever missing
column it hits first.

Columns added by this migration (all on the `twins` table):

  - voice_profiles        JSONB    NOT NULL DEFAULT '[]'
        Saved voice profiles: [{"name": "Work", "voice_id": "..."}]
  - persona_prompt        TEXT     NOT NULL DEFAULT ''
        The full system prompt that drives the twin's behavior.
        Generated from questionnaire answers.
  - learning_signals      JSONB    NOT NULL DEFAULT '[]'
        Cumulative learning data extracted from conversations.
  - total_conversations   INTEGER  NOT NULL DEFAULT 0
        Lifetime conversation count (distinct from total_messages).
  - avg_user_rating       FLOAT    NULL
        1-5 star average across all conversations. Nullable because
        no rating exists until the user has rated at least once.

NOT NULL with sensible defaults — no risk of breaking existing rows
that don't have these columns. ALTER TABLE ADD COLUMN IF NOT EXISTS
makes this migration safely idempotent.

Model note: app/db/models.py:Twin already defines all five columns.
No model changes needed for this migration.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = "20260916_0002"
down_revision = "20260916_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # voice_profiles: list of saved voice profiles (Work, Casual, etc.)
    op.execute(
        "ALTER TABLE twins ADD COLUMN IF NOT EXISTS voice_profiles "
        "JSONB NOT NULL DEFAULT '[]'::jsonb"
    )
    # persona_prompt: the system prompt that drives the twin
    op.execute(
        "ALTER TABLE twins ADD COLUMN IF NOT EXISTS persona_prompt "
        "TEXT NOT NULL DEFAULT ''"
    )
    # learning_signals: cumulative learning data from conversations
    op.execute(
        "ALTER TABLE twins ADD COLUMN IF NOT EXISTS learning_signals "
        "JSONB NOT NULL DEFAULT '[]'::jsonb"
    )
    # total_conversations: lifetime count, distinct from total_messages
    op.execute(
        "ALTER TABLE twins ADD COLUMN IF NOT EXISTS total_conversations "
        "INTEGER NOT NULL DEFAULT 0"
    )
    # avg_user_rating: nullable because no rating exists until first rating
    op.execute(
        "ALTER TABLE twins ADD COLUMN IF NOT EXISTS avg_user_rating FLOAT"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS avg_user_rating")
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS total_conversations")
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS learning_signals")
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS persona_prompt")
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS voice_profiles")
