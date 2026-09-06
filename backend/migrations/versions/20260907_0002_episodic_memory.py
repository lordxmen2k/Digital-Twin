"""episodic memory — v1.2 learning loop final piece

Revision ID: 20260907_0002
Revises: 20260907_0001
Create Date: 2026-09-07 16:00:00.000000

Adds episodic memory support: memories can now be marked as
dated events (with event_date + decay_rate) instead of timeless
semantic facts. Episodic memories lose ranking weight over time
so a 6-month-old "I went to Paris" doesn't outrank yesterday's
"I went to the gym".

New columns:
- is_episodic (bool, default false)
- event_date (timestamptz, indexed for date-range queries)
- decay_rate (float, default 0.0 = no decay)
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "20260907_0002"
down_revision: Union[str, None] = "20260907_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE memories
        ADD COLUMN IF NOT EXISTS is_episodic BOOLEAN NOT NULL DEFAULT FALSE
    """)
    op.execute("""
        ALTER TABLE memories
        ADD COLUMN IF NOT EXISTS event_date TIMESTAMPTZ
    """)
    op.execute("""
        ALTER TABLE memories
        ADD COLUMN IF NOT EXISTS decay_rate FLOAT NOT NULL DEFAULT 0.0
    """)
    # Add an index on event_date for date-range queries
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_memories_event_date
        ON memories (event_date DESC)
        WHERE event_date IS NOT NULL
    """)
    # Index on is_episodic for fast filtering
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_memories_is_episodic
        ON memories (is_episodic)
        WHERE is_episodic = TRUE
    """)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_memories_is_episodic")
    op.execute("DROP INDEX IF EXISTS ix_memories_event_date")
    op.execute("ALTER TABLE memories DROP COLUMN IF EXISTS decay_rate")
    op.execute("ALTER TABLE memories DROP COLUMN IF EXISTS event_date")
    op.execute("ALTER TABLE memories DROP COLUMN IF EXISTS is_episodic")
