"""companion_entries — v4.5.0 LearnedSkill + 6 reservoir entries

Revision ID: 20260915_0005
Revises: 20260915_0004
Create Date: 2026-09-15 18:00:00.000000

Adds the v4.5.0 runtime. Purely additive.

New table:
- learned_skill_patches: per (user, base_skill) LearnedSkill patch
  Each patch is a per-user variant of a base skill, generated from
  the user's accumulated feedback. The patch augments the LLM prompt
  with user-specific preferences.

Modified:
- twins: add focus_block_schedule JSONB column for the deep_work_guard
  scenario (the user's stated focus-block hours).
  e.g. {"mon": ["09:00-12:00"], "wed": ["14:00-17:00"]}
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID


revision: str = "20260915_0005"
down_revision: Union[str, None] = "20260915_0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # learned_skill_patches table
    op.execute("""
        CREATE TABLE IF NOT EXISTS learned_skill_patches (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id UUID NOT NULL
                REFERENCES users(id) ON DELETE CASCADE,
            base_skill_id VARCHAR(100) NOT NULL
                REFERENCES skills(id) ON DELETE CASCADE,
            preferences_text TEXT NOT NULL,
            evidence_count INTEGER NOT NULL DEFAULT 0,
            generated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
            last_refreshed_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
            base_skill_version VARCHAR(50) NOT NULL,
            UNIQUE(user_id, base_skill_id)
        );
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_learned_skill_patches_user ON learned_skill_patches (user_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_learned_skill_patches_refreshed ON learned_skill_patches (last_refreshed_at);")

    # focus_block_schedule on twins (for deep_work_guard scenario)
    op.execute("ALTER TABLE twins ADD COLUMN IF NOT EXISTS focus_block_schedule JSONB NOT NULL DEFAULT '{}'::jsonb;")


def downgrade() -> None:
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS focus_block_schedule;")
    op.execute("DROP TABLE IF EXISTS learned_skill_patches CASCADE;")
