"""skills_foundation — v4.1.0 Skills Foundation tables

Revision ID: 20260915_0001
Revises: 20260914_0001
Create Date: 2026-09-15 12:00:00.000000

Adds the v4.1.0 skills foundation. Three new tables, purely additive
(no existing table is modified). All v3.x features continue to work
unchanged.

New tables:
- skills: registered skills, loaded from disk at startup
- user_skill_preferences: per-user enable/disable for a skill
- skill_invocations: audit log of every skill invocation

Hard constraints (enforced in code + tested):
1. Skills are GLOBAL (no user_id on skills table). Per-user
   enable/disable is on user_skill_preferences.
2. Per-user defaults to ENABLED. New users get all skills on.
3. Skill invocations are append-only. No UPDATE, no DELETE in
   the application code (only at DB cleanup time, never automated).
4. cost_usd defaults to 0.0 (for refused / no-op invocations).
5. emotional_congruence is a tri-state string: pass | fail | skipped.

Backfill: not applicable. New tables only.

Companion to: docs/DESIGN_V4_1_SKILLS_FOUNDATION.md
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID


revision: str = "20260915_0001"
down_revision: Union[str, None] = "20260914_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # skills: global registry
    op.execute("""
        CREATE TABLE IF NOT EXISTS skills (
            id VARCHAR(100) PRIMARY KEY,
            version VARCHAR(20) NOT NULL,
            name VARCHAR(200) NOT NULL,
            description TEXT NOT NULL,
            category VARCHAR(50) NOT NULL,
            sensitive_domain VARCHAR(20),
            requires_user_context JSONB NOT NULL DEFAULT '[]'::jsonb,
            cost_estimate JSONB NOT NULL DEFAULT '{}'::jsonb,
            skill_md_path VARCHAR(500) NOT NULL,
            skill_body TEXT NOT NULL,
            enabled BOOLEAN NOT NULL DEFAULT TRUE,
            created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
        );
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_skills_category ON skills (category);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_skills_enabled ON skills (enabled);")

    # user_skill_preferences: per-user enable/disable
    op.execute("""
        CREATE TABLE IF NOT EXISTS user_skill_preferences (
            user_id UUID NOT NULL
                REFERENCES users(id) ON DELETE CASCADE,
            skill_id VARCHAR(100) NOT NULL
                REFERENCES skills(id) ON DELETE CASCADE,
            enabled BOOLEAN NOT NULL DEFAULT TRUE,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
            PRIMARY KEY (user_id, skill_id)
        );
    """)
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_user_skill_prefs_skill_id "
        "ON user_skill_preferences (skill_id);"
    )

    # skill_invocations: audit log
    op.execute("""
        CREATE TABLE IF NOT EXISTS skill_invocations (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id UUID NOT NULL
                REFERENCES users(id) ON DELETE CASCADE,
            skill_id VARCHAR(100) NOT NULL
                REFERENCES skills(id) ON DELETE CASCADE,
            skill_version VARCHAR(20) NOT NULL,
            turn_id UUID
                REFERENCES conversations(id) ON DELETE SET NULL,
            cost_usd DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            duration_ms INTEGER NOT NULL DEFAULT 0,
            refused BOOLEAN NOT NULL DEFAULT FALSE,
            refusal_id VARCHAR(100),
            emotional_congruence VARCHAR(20),
            result_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
        );
    """)
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_skill_invocations_user_id "
        "ON skill_invocations (user_id);"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_skill_invocations_skill_id "
        "ON skill_invocations (skill_id);"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_skill_invocations_created_at "
        "ON skill_invocations (created_at);"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_skill_invocations_user_created "
        "ON skill_invocations (user_id, created_at DESC);"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS skill_invocations CASCADE;")
    op.execute("DROP TABLE IF EXISTS user_skill_preferences CASCADE;")
    op.execute("DROP TABLE IF EXISTS skills CASCADE;")
