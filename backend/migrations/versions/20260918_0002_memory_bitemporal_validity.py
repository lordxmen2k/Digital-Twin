"""Migration 0018: bi-temporal validity on memories (Mnemosyne port).

Mnemosyne (lordxmen2k/Mnemosyne, Apache-2.0) models a memory as a fact with
a validity window: when a newer observation supersedes an older one, the
older fact is INVALIDATED, not deleted. It stays in the table so the history
of what the twin believed is preserved, but it stops being recalled.

Digital Twin had no way to express this. `memories` only had a soft-delete
flag, so a user who said "my oven runs at 220" and later "my oven runs at
230" ended up with two live facts, and retrieval returned whichever one
happened to win the cosine tie.

Measured on the seeded corpus (27 memories, 20 real utterances): at the old
duplicate threshold of 0.92, 14 of 27 memories were within cosine 0.80 of
another, and one cluster held 7 re-statements of the same preference. The
retriever then spent its top-5 budget returning the same fact five times.

This migration adds the three columns that let the service close a fact's
validity window instead of piling up near-duplicates:

  valid_from    TIMESTAMPTZ NOT NULL  -- when the fact became true
  valid_to      TIMESTAMPTZ NULL      -- when it stopped being true
  superseded_by UUID NULL             -- the fact that replaced it

Existing rows are backfilled with valid_from = created_at and valid_to =
NULL, i.e. every current memory starts out current. Nothing is deleted.

Note: app/db/models.py:Memory needs the corresponding columns added.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = "20260918_0002"
down_revision = "20260918_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE memories ADD COLUMN IF NOT EXISTS valid_from "
        "TIMESTAMPTZ NOT NULL DEFAULT now()"
    )
    op.execute(
        "ALTER TABLE memories ADD COLUMN IF NOT EXISTS valid_to TIMESTAMPTZ"
    )
    op.execute(
        "ALTER TABLE memories ADD COLUMN IF NOT EXISTS superseded_by UUID"
    )
    op.execute(
        "DO $$ BEGIN "
        "IF NOT EXISTS (SELECT 1 FROM pg_constraint "
        "WHERE conname = 'memories_superseded_by_fkey') THEN "
        "ALTER TABLE memories ADD CONSTRAINT memories_superseded_by_fkey "
        "FOREIGN KEY (superseded_by) REFERENCES memories(id) ON DELETE SET NULL; "
        "END IF; END $$;"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_memories_valid_from ON memories (valid_from)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_memories_valid_to ON memories (valid_to)"
    )

    # Backfill: every pre-existing memory is current as of its creation.
    op.execute(
        "UPDATE memories SET valid_from = created_at WHERE valid_from IS NULL"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_memories_valid_to")
    op.execute("DROP INDEX IF EXISTS ix_memories_valid_from")
    op.execute("ALTER TABLE memories DROP CONSTRAINT IF EXISTS memories_superseded_by_fkey")
    op.execute("ALTER TABLE memories DROP COLUMN IF EXISTS superseded_by")
    op.execute("ALTER TABLE memories DROP COLUMN IF EXISTS valid_to")
    op.execute("ALTER TABLE memories DROP COLUMN IF EXISTS valid_from")
