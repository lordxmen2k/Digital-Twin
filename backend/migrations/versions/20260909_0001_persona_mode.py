"""persona_mode — v3.2.0 per-conversation persona mode toggle

Revision ID: 20260909_0001
Revises: 20260908_0002
Create Date: 2026-09-09 12:00:00.000000

Adds the v3.2.0 persona_mode feature: a system-prompt modifier
that changes the twin's surface tone (length, emoji, teasing)
without changing its identity, voice, or memories.

New columns on `twins`:
- persona_mode VARCHAR(20) NOT NULL DEFAULT 'default'
  Allowed values: 'default' | 'focused' | 'playful' | 'sincere'
  These are the only 4 modes. There is intentionally no
  'romantic', 'professional', or 'roleplay' mode (see ETHICS.md
  refusals 2.3, 2.4, 2.5).
- persona_mode_changed_at TIMESTAMPTZ — when the user last
  changed the mode (audit trail).

Backfill: not applicable. Existing users (v2.2.0) upgrade with
the new column defaulting to 'default' (no change in behavior).
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "20260909_0001"
down_revision: Union[str, None] = "20260908_0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE twins
        ADD COLUMN IF NOT EXISTS persona_mode VARCHAR(20) NOT NULL DEFAULT 'default'
    """)
    op.execute("""
        ALTER TABLE twins
        ADD COLUMN IF NOT EXISTS persona_mode_changed_at TIMESTAMPTZ
    """)
    # Add a CHECK constraint at the DB level so an invalid mode can
    # never land in the table even via a hand-rolled query.
    op.execute("""
        ALTER TABLE twins
        DROP CONSTRAINT IF EXISTS ck_twins_persona_mode
    """)
    op.execute("""
        ALTER TABLE twins
        ADD CONSTRAINT ck_twins_persona_mode
        CHECK (persona_mode IN ('default', 'focused', 'playful', 'sincere'))
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE twins DROP CONSTRAINT IF EXISTS ck_twins_persona_mode")
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS persona_mode_changed_at")
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS persona_mode")
