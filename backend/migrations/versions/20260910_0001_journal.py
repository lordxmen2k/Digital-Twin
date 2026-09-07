"""journal — v3.3.0 voice-memo journal

Revision ID: 20260910_0001
Revises: 20260909_0001
Create Date: 2026-09-10 12:00:00.000000

Adds the v3.3.0 voice-memo journal feature: a private space
for the user to record thoughts that are NOT conversations
with the twin. Visible only to the user, never included in
LLM context automatically, never exported unless explicitly
requested.

New columns on `twins`:
- journal_enabled BOOLEAN NOT NULL DEFAULT FALSE
  Opt-in. The journal is OFF by default per ETHICS.md 2.10.
  The user must explicitly enable it (typically during the
  bot /journal first-run prompt, or via /settings/journal).
- journal_in_video BOOLEAN NOT NULL DEFAULT FALSE
  Narrower opt-in: if true, the next-morning video can pull
  the most recent journal entry's TEXT as a "what's on my
  mind" hook. This is a SEPARATE toggle because some users
  want the journal without it showing up in video narration.

New table `journal_entries`:
- id UUID PK
- user_id UUID FK -> users (CASCADE), indexed
- text TEXT (the entry content, may be empty if audio-only)
- audio_path VARCHAR(500) - the voice memo on disk, optional
- audio_duration_s FLOAT
- mood VARCHAR(20) - 5-level mood tag, optional
- tags JSONB - freeform list of tags for filtering
- use_in_next_video BOOLEAN - single-use flag the scheduler clears
- created_at TIMESTAMPTZ, indexed
- updated_at TIMESTAMPTZ
- is_archived BOOLEAN - the user can archive (soft-delete) entries

Hard guarantees (enforced in code AND tested in test_journal.py):
1. Journal text is NEVER included in LLM context automatically.
2. The export-markdown endpoint includes journal entries only if
   the user explicitly requests the journal export.
3. The video narration generator, when given a journal entry,
   produces narration ABOUT the entry, not a re-narration.
4. is_archived entries are excluded from all queries by default.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "20260910_0001"
down_revision: Union[str, None] = "20260909_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ---- New columns on twins -----------------------------------------
    op.execute("""
        ALTER TABLE twins
        ADD COLUMN IF NOT EXISTS journal_enabled BOOLEAN NOT NULL DEFAULT FALSE
    """)
    op.execute("""
        ALTER TABLE twins
        ADD COLUMN IF NOT EXISTS journal_in_video BOOLEAN NOT NULL DEFAULT FALSE
    """)

    # ---- New table: journal_entries -----------------------------------
    op.execute("""
        CREATE TABLE IF NOT EXISTS journal_entries (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id UUID NOT NULL
                REFERENCES users(id) ON DELETE CASCADE,
            text TEXT NOT NULL DEFAULT '',
            audio_path VARCHAR(500),
            audio_duration_s FLOAT,
            mood VARCHAR(20),
            tags JSONB NOT NULL DEFAULT '[]'::jsonb,
            use_in_next_video BOOLEAN NOT NULL DEFAULT FALSE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            is_archived BOOLEAN NOT NULL DEFAULT FALSE,
            CONSTRAINT ck_journal_mood CHECK (
                mood IS NULL OR mood IN ('great', 'okay', 'meh', 'low', 'rough')
            )
        )
    """)
    # Index for "list a user's journal entries, newest first" (used by
    # /journal_browse and the dashboard).
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_journal_entries_user_created
        ON journal_entries (user_id, created_at DESC)
        WHERE is_archived = FALSE
    """)
    # Index for "find the user's most recent journal entry" — used by
    # the video scheduler when journal_in_video is enabled.
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_journal_entries_video_hook
        ON journal_entries (user_id, created_at DESC)
        WHERE use_in_next_video = TRUE AND is_archived = FALSE
    """)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_journal_entries_video_hook")
    op.execute("DROP INDEX IF EXISTS ix_journal_entries_user_created")
    op.execute("DROP TABLE IF EXISTS journal_entries")
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS journal_in_video")
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS journal_enabled")
