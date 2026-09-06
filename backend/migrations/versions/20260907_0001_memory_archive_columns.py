"""memory archive columns — v1.2 learning loop improvements

Revision ID: 20260907_0001
Revises: 20260906_0001
Create Date: 2026-09-07 12:00:00.000000

Adds archived_at and archived_reason columns to the memories table to
support the v1.2 learning loop improvements:
- Auto-prune stale memories (90 days no access)
- Memory consolidation (LLM-driven merge of related facts)
- Persona drift detection

Both columns are nullable so existing memories are unaffected.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "20260907_0001"
down_revision: Union[str, None] = "20260906_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add the two new columns to memories. Idempotent via IF NOT EXISTS so
    # a stale DB can re-run this migration safely.
    op.execute("""
        ALTER TABLE memories
        ADD COLUMN IF NOT EXISTS archived_at TIMESTAMPTZ
    """)
    op.execute("""
        ALTER TABLE memories
        ADD COLUMN IF NOT EXISTS archived_reason VARCHAR(50)
    """)
    # Add an index on (is_deleted, archived_at) for fast "show me archived memories" queries
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_memories_archived_at
        ON memories (archived_at)
        WHERE is_deleted = TRUE
    """)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_memories_archived_at")
    op.execute("ALTER TABLE memories DROP COLUMN IF EXISTS archived_reason")
    op.execute("ALTER TABLE memories DROP COLUMN IF EXISTS archived_at")
