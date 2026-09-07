"""reservoir — v4.3.0 Reservoir runtime + per-user patience

Revision ID: 20260915_0003
Revises: 20260915_0002
Create Date: 2026-09-15 13:00:00.000000

Adds the v4.3.0 reservoir runtime. Purely additive.

New table:
- scenario_patience: per (user, scenario) patience budget + opt-out count
  Tracks the decay of the patience budget as the user opts out of a
  scenario type. Without this, the butler has no way to know that
  the user said "stop asking me about hiking" 2 months ago.

Modified:
- user_preferences: add a `proactive_flow_opt_ins` was already added
  in v4.2.0; we add `scenario_opt_outs` JSONB column here.

No code changes to v4.2.0 functionality. The reservoir runtime
lives in backend/app/scenarios/__init__.py.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID


revision: str = "20260915_0003"
down_revision: Union[str, None] = "20260915_0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # scenario_patience: per (user, scenario) opt-out count + last reset
    op.execute("""
        CREATE TABLE IF NOT EXISTS scenario_patience (
            user_id UUID NOT NULL
                REFERENCES users(id) ON DELETE CASCADE,
            scenario_id VARCHAR(100) NOT NULL,
            opt_out_count INTEGER NOT NULL DEFAULT 0,
            last_opt_out_at TIMESTAMP WITH TIME ZONE,
            last_engagement_at TIMESTAMP WITH TIME ZONE,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
            PRIMARY KEY (user_id, scenario_id)
        );
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_scenario_patience_user ON scenario_patience (user_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_scenario_patience_updated ON scenario_patience (updated_at);")

    # user_preferences: add scenario_opt_outs JSONB
    # (the v4.2.0 migration created user_preferences without this column;
    # we add it now without breaking the additive contract.)
    op.execute("ALTER TABLE user_preferences ADD COLUMN IF NOT EXISTS scenario_opt_outs JSONB NOT NULL DEFAULT '{}'::jsonb;")


def downgrade() -> None:
    op.execute("ALTER TABLE user_preferences DROP COLUMN IF EXISTS scenario_opt_outs;")
    op.execute("DROP TABLE IF EXISTS scenario_patience CASCADE;")
