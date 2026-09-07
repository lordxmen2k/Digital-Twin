"""proactive_pings — v3.8.0 weekly proactive pings

Revision ID: 20260914_0001
Revises: 20260913_0001
Create Date: 2026-09-14 12:00:00.000000

Adds the v3.8.0 proactive pings feature. The twin can send
the user at most 1 text ping per calendar week, only if:
- The user has explicitly opted in (default off per ETHICS.md 2.10)
- The "good reason" gate approves
- The per-week cap hasn't been hit
- The user is in their preferred day/hour window

New tables:
- pings: one row per sent ping, with feedback (+1/-1/NULL)
- pings_schedule: per-user schedule + adaptation level

Hard constraints (enforced in code + tested):
1. At most 1 ping per ISO calendar week
2. Hard opt-in, default off
3. No escalation (👍 doesn't lead to 2 pings)
4. No streaks (UI never shows weekly counts)
5. Same LLM orchestrator path
6. Text-only
7. "Good reason" gate

Backfill: not applicable. New tables only.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20260914_0001"
down_revision: Union[str, None] = "20260913_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS pings (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id UUID NOT NULL
                REFERENCES users(id) ON DELETE CASCADE,
            text TEXT NOT NULL,
            reason VARCHAR(100) NOT NULL,
            iso_week VARCHAR(10) NOT NULL,
            feedback INTEGER,
            feedback_at TIMESTAMPTZ,
            sent_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            user_replied_at TIMESTAMPTZ
        )
    """)
    # Index for the per-week cap check ("did this user already
    # get a ping this ISO week?")
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_pings_user_week
        ON pings (user_id, iso_week DESC)
    """)
    # Index for the scheduler scan ("which users have enabled pings
    # AND have not gotten one this week?")
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_pings_recent
        ON pings (user_id, sent_at DESC)
    """)

    op.execute("""
        CREATE TABLE IF NOT EXISTS pings_schedule (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id UUID NOT NULL
                REFERENCES users(id) ON DELETE CASCADE,
            enabled BOOLEAN NOT NULL DEFAULT FALSE,
            preferred_day_of_week INTEGER NOT NULL DEFAULT 0,
            preferred_hour INTEGER NOT NULL DEFAULT 10,
            timezone VARCHAR(50) NOT NULL DEFAULT 'UTC',
            adaptation_level FLOAT NOT NULL DEFAULT 0.5,
            last_feedback_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """)
    op.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS ix_pings_schedule_user
        ON pings_schedule (user_id)
    """)
    # Partial index for the scheduler scan ("which users have pings
    # enabled?") — partial index narrows the scan to the set of
    # opted-in users.
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_pings_schedule_enabled
        ON pings_schedule (user_id)
        WHERE enabled = TRUE
    """)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_pings_schedule_enabled")
    op.execute("DROP INDEX IF EXISTS ix_pings_schedule_user")
    op.execute("DROP TABLE IF EXISTS pings_schedule")
    op.execute("DROP INDEX IF EXISTS ix_pings_recent")
    op.execute("DROP INDEX IF EXISTS ix_pings_user_week")
    op.execute("DROP TABLE IF EXISTS pings")
