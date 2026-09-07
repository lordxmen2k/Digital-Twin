"""body_schema_and_tasks — v4.2.0 Tasks, ProactiveFlow, Goals, SkillFeedback,
   SkillProposal, SkillGapSignal, UserPreferences + body_schema columns

Revision ID: 20260915_0002
Revises: 20260915_0001
Create Date: 2026-09-15 12:00:01.000000

Adds the v4.2.0 runtime layer. Purely additive: no existing table is
modified (only the twins table gets 8 nullable columns for the
body_schema feature). All v3.x and v4.1.0 features continue to work.

New tables:
- tasks: long-running background work, state machine
- proactive_flows: multi-message state machine for wedding reminders, etc.
- goals: user-stated life directions
- skill_feedback: explicit 👍/👎/clarification feedback
- skill_proposals: proposed new or updated skills (max 3/user/month)
- skill_gap_signals: signals that a request type has no skill yet
- user_preferences: per-user tone mode, opt-ins

twins table additions (8 nullable columns):
- body_gender, body_height_cm, body_weight_kg
- body_top_size, body_bottom_size, body_shoe_size
- body_fit_pref, body_favorite_pieces (JSONB array, max 20 entries)

Hard constraints (enforced in code + tested):
1. Max 1 background task per user (state = running|awaiting_user)
2. Max 1 active proactive flow per user
3. ProactiveFlows use the v3.8.0 1-ping/week channel (no new surface)
4. Max 3 skill proposals per user per month
5. body_schema is fully opt-in per field
6. No auto-detection of body data from user photos

Backfill: not applicable. New tables and additive columns only.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID


revision: str = "20260915_0002"
down_revision: Union[str, None] = "20260915_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # --- Additive body_schema columns on the existing twins table ---
    op.execute("ALTER TABLE twins ADD COLUMN IF NOT EXISTS body_gender VARCHAR(20);")
    op.execute("ALTER TABLE twins ADD COLUMN IF NOT EXISTS body_height_cm INTEGER;")
    op.execute("ALTER TABLE twins ADD COLUMN IF NOT EXISTS body_weight_kg INTEGER;")
    op.execute("ALTER TABLE twins ADD COLUMN IF NOT EXISTS body_top_size VARCHAR(20);")
    op.execute("ALTER TABLE twins ADD COLUMN IF NOT EXISTS body_bottom_size VARCHAR(20);")
    op.execute("ALTER TABLE twins ADD COLUMN IF NOT EXISTS body_shoe_size VARCHAR(20);")
    op.execute("ALTER TABLE twins ADD COLUMN IF NOT EXISTS body_fit_pref VARCHAR(20);")
    op.execute("ALTER TABLE twins ADD COLUMN IF NOT EXISTS body_favorite_pieces JSONB NOT NULL DEFAULT '[]'::jsonb;")

    # --- New tables ---

    # tasks
    op.execute("""
        CREATE TABLE IF NOT EXISTS tasks (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id UUID NOT NULL
                REFERENCES users(id) ON DELETE CASCADE,
            skill_id VARCHAR(100) NOT NULL
                REFERENCES skills(id) ON DELETE CASCADE,
            state VARCHAR(20) NOT NULL DEFAULT 'pending',
            input_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            output_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            clarifying_questions JSONB NOT NULL DEFAULT '[]'::jsonb,
            user_response TEXT,
            cost_usd DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            token_count INTEGER NOT NULL DEFAULT 0,
            duration_ms INTEGER NOT NULL DEFAULT 0,
            error TEXT,
            created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
            started_at TIMESTAMP WITH TIME ZONE,
            finished_at TIMESTAMP WITH TIME ZONE,
            last_heartbeat_at TIMESTAMP WITH TIME ZONE,
            parent_task_id UUID REFERENCES tasks(id) ON DELETE SET NULL
        );
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_tasks_user_state ON tasks (user_id, state);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_tasks_created_at ON tasks (created_at);")

    # proactive_flows
    op.execute("""
        CREATE TABLE IF NOT EXISTS proactive_flows (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id UUID NOT NULL
                REFERENCES users(id) ON DELETE CASCADE,
            trigger VARCHAR(50) NOT NULL,
            payload JSONB NOT NULL DEFAULT '{}'::jsonb,
            messages JSONB NOT NULL DEFAULT '[]'::jsonb,
            state VARCHAR(20) NOT NULL DEFAULT 'pending',
            messages_sent INTEGER NOT NULL DEFAULT 0,
            paused_by_user BOOLEAN NOT NULL DEFAULT FALSE,
            last_user_message_at TIMESTAMP WITH TIME ZONE,
            next_action_at TIMESTAMP WITH TIME ZONE,
            created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
            finished_at TIMESTAMP WITH TIME ZONE
        );
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_flows_user_state ON proactive_flows (user_id, state);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_flows_next_action ON proactive_flows (next_action_at);")

    # goals
    op.execute("""
        CREATE TABLE IF NOT EXISTS goals (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id UUID NOT NULL
                REFERENCES users(id) ON DELETE CASCADE,
            title VARCHAR(200) NOT NULL,
            description TEXT,
            why_matters TEXT,
            state VARCHAR(20) NOT NULL DEFAULT 'active',
            created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
        );
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_goals_user_state ON goals (user_id, state);")

    # skill_feedback
    op.execute("""
        CREATE TABLE IF NOT EXISTS skill_feedback (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id UUID NOT NULL
                REFERENCES users(id) ON DELETE CASCADE,
            skill_id VARCHAR(100) NOT NULL
                REFERENCES skills(id) ON DELETE CASCADE,
            skill_invocation_id UUID
                REFERENCES skill_invocations(id) ON DELETE SET NULL,
            feedback_type VARCHAR(20) NOT NULL,
            feedback_text TEXT,
            turn_id UUID
                REFERENCES conversations(id) ON DELETE SET NULL,
            created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
        );
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_skill_feedback_user_skill ON skill_feedback (user_id, skill_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_skill_feedback_created ON skill_feedback (created_at);")

    # skill_proposals
    op.execute("""
        CREATE TABLE IF NOT EXISTS skill_proposals (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id UUID NOT NULL
                REFERENCES users(id) ON DELETE CASCADE,
            proposed_skill_md TEXT NOT NULL,
            rationale TEXT NOT NULL,
            evidence_count INTEGER NOT NULL DEFAULT 0,
            evidence_sample JSONB NOT NULL DEFAULT '[]'::jsonb,
            state VARCHAR(20) NOT NULL DEFAULT 'pending',
            target_skill_id VARCHAR(100)
                REFERENCES skills(id) ON DELETE SET NULL,
            diff_text TEXT,
            created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
            resolved_at TIMESTAMP WITH TIME ZONE,
            postpone_until TIMESTAMP WITH TIME ZONE
        );
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_skill_proposals_user_state ON skill_proposals (user_id, state);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_skill_proposals_created ON skill_proposals (created_at);")

    # skill_gap_signals
    op.execute("""
        CREATE TABLE IF NOT EXISTS skill_gap_signals (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id UUID NOT NULL
                REFERENCES users(id) ON DELETE CASCADE,
            topic VARCHAR(200) NOT NULL,
            sample_message TEXT NOT NULL,
            reasoning TEXT,
            created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
        );
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_gap_signals_user_topic ON skill_gap_signals (user_id, topic);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_gap_signals_created ON skill_gap_signals (created_at);")

    # user_preferences (single row per user)
    op.execute("""
        CREATE TABLE IF NOT EXISTS user_preferences (
            user_id UUID PRIMARY KEY
                REFERENCES users(id) ON DELETE CASCADE,
            twin_tone_mode VARCHAR(20) NOT NULL DEFAULT 'congruent',
            use_goals_as_context BOOLEAN NOT NULL DEFAULT TRUE,
            skill_proposals_enabled BOOLEAN NOT NULL DEFAULT TRUE,
            proactive_flow_opt_ins JSONB NOT NULL DEFAULT '{}'::jsonb,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
        );
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS user_preferences CASCADE;")
    op.execute("DROP TABLE IF EXISTS skill_gap_signals CASCADE;")
    op.execute("DROP TABLE IF EXISTS skill_proposals CASCADE;")
    op.execute("DROP TABLE IF EXISTS skill_feedback CASCADE;")
    op.execute("DROP TABLE IF EXISTS goals CASCADE;")
    op.execute("DROP TABLE IF EXISTS proactive_flows CASCADE;")
    op.execute("DROP TABLE IF EXISTS tasks CASCADE;")
    # body_schema columns (best-effort downgrade)
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS body_favorite_pieces;")
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS body_fit_pref;")
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS body_shoe_size;")
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS body_bottom_size;")
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS body_top_size;")
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS body_weight_kg;")
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS body_height_cm;")
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS body_gender;")
