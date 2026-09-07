"""look persistence — v2.1.0 visual identity for the twin

Revision ID: 20260908_0001
Revises: 20260907_0002
Create Date: 2026-09-08 10:00:00.000000

Adds the "look" feature: each user picks a visual identity for their
twin (a canonical reference image), and that reference is used to keep
the twin visually consistent across all future image generations via
MiniMax's subject_reference field.

Cross-references: docs/SPEC_V2_LOOK_AND_VIDEO.md, ETHICS.md (refusal
2.8 — no user image upload; the look is generated, not provided).

New columns on `twins`:
- look_canonical_path (str, nullable): path to the canonical face image
- look_style_prompt (text, nullable): the prompt that generated it
- look_generation_seed (bigint, nullable): for reproducibility
- look_chosen_at (timestamptz, nullable): when the user picked this look
- look_archived_paths (jsonb, default []): prior looks, 30-day soft-delete
  retention for rollback. This is a list of file paths the user could
  revert to within 30 days; the sidecar JSON has the prompt + seed.

New table `twin_look_assets`:
- Full audit trail of every face image ever generated as a candidate,
  regardless of whether the user chose it. Used for the 30-day rollback
  window, the 5-per-day regeneration cap, and future analytics on what
  looks get picked.

Backfill: not applicable. Existing users (v1.2) get a one-time prompt
in Telegram after this migration runs; the look is opt-in, never
auto-generated. Until they pick a look, image gen proceeds without
a reference (backward-compatible behavior).
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "20260908_0001"
down_revision: Union[str, None] = "20260907_0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ---- Add columns to `twins` ----------------------------------------
    op.execute("""
        ALTER TABLE twins
        ADD COLUMN IF NOT EXISTS look_canonical_path VARCHAR(500)
    """)
    op.execute("""
        ALTER TABLE twins
        ADD COLUMN IF NOT EXISTS look_style_prompt TEXT
    """)
    op.execute("""
        ALTER TABLE twins
        ADD COLUMN IF NOT EXISTS look_generation_seed BIGINT
    """)
    op.execute("""
        ALTER TABLE twins
        ADD COLUMN IF NOT EXISTS look_chosen_at TIMESTAMPTZ
    """)
    # look_archived_paths is a JSONB list of file paths. The list items
    # are simple strings; the sidecar JSON files at those paths hold the
    # full metadata (prompt, seed, generated_at, archived_at).
    op.execute("""
        ALTER TABLE twins
        ADD COLUMN IF NOT EXISTS look_archived_paths JSONB NOT NULL
        DEFAULT '[]'::jsonb
    """)

    # ---- Create `twin_look_assets` table ------------------------------
    op.execute("""
        CREATE TABLE IF NOT EXISTS twin_look_assets (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id UUID NOT NULL
                REFERENCES users(id) ON DELETE CASCADE,
            is_canonical BOOLEAN NOT NULL DEFAULT FALSE,
            file_path VARCHAR(500) NOT NULL,
            style_prompt TEXT NOT NULL,
            generation_seed BIGINT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            archived_at TIMESTAMPTZ,
            chosen_from_grid BOOLEAN NOT NULL DEFAULT FALSE
        )
    """)
    # Index for "list all assets for user, newest first" (settings gallery)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_twin_look_assets_user_created
        ON twin_look_assets (user_id, created_at DESC)
    """)
    # Partial index for "find the user's current canonical" — fast lookup
    # during the image-gen path (hot path, called on every twin reply).
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_twin_look_assets_canonical
        ON twin_look_assets (user_id)
        WHERE is_canonical = TRUE
    """)
    # Partial index for the 30-day rollback window cleanup job
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_twin_look_assets_archived
        ON twin_look_assets (archived_at)
        WHERE archived_at IS NOT NULL
    """)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_twin_look_assets_archived")
    op.execute("DROP INDEX IF EXISTS ix_twin_look_assets_canonical")
    op.execute("DROP INDEX IF EXISTS ix_twin_look_assets_user_created")
    op.execute("DROP TABLE IF EXISTS twin_look_assets")
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS look_archived_paths")
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS look_chosen_at")
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS look_generation_seed")
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS look_style_prompt")
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS look_canonical_path")
