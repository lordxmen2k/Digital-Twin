"""learned_skill_wiring — v4.6.0 LearnedSkill prompt-rewriter + maintenance

Revision ID: 20260915_0006
Revises: 20260915_0005
Create Date: 2026-09-15 19:00:00.000000

Adds the v4.6.0 runtime. Purely additive.

Modified:
- learned_skill_patches: add prompt_overrides JSONB column. Stores
  the per-user LLM-prompt-rewriter overrides (e.g. {"tone": "warmer",
  "avoid": ["flowy"], "prefer": ["earth tones"]}) used at skill
  invocation time. preferences_text stays for human display; the
  structured overrides are what the runner actually merges.

- user_preferences: add maintenance_items JSONB column. Stores
  the user's stated recurring home/car maintenance items
  (e.g. [{"name": "oil change", "interval_days": 90, "last_done":
  "2026-07-15"}, {"name": "HVAC filter", "interval_days": 60,
  "last_done": "2026-08-01"}]) for the maintenance-schedule
  scenario.

- user_preferences: add shopping_comparisons JSONB column. Stores
  in-progress comparison-shopping lists the user is deciding
  between (e.g. {"items": [{"name": "...", "pros": [...], "cons":
  [...], "price": ...}, ...], "decided_at": null}) for the
  comparison-shopping-flow scenario.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


revision: str = "20260915_0006"
down_revision: Union[str, None] = "20260915_0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, None] = None


def upgrade() -> None:
    # learned_skill_patches: add prompt_overrides JSONB column
    op.execute("""
        ALTER TABLE learned_skill_patches
        ADD COLUMN IF NOT EXISTS prompt_overrides JSONB;
    """)

    # user_preferences: add maintenance_items JSONB column
    op.execute("""
        ALTER TABLE user_preferences
        ADD COLUMN IF NOT EXISTS maintenance_items JSONB;
    """)

    # user_preferences: add shopping_comparisons JSONB column
    op.execute("""
        ALTER TABLE user_preferences
        ADD COLUMN IF NOT EXISTS shopping_comparisons JSONB;
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE user_preferences
        DROP COLUMN IF EXISTS shopping_comparisons;
    """)
    op.execute("""
        ALTER TABLE user_preferences
        DROP COLUMN IF EXISTS maintenance_items;
    """)
    op.execute("""
        ALTER TABLE learned_skill_patches
        DROP COLUMN IF EXISTS prompt_overrides;
    """)
