"""user_stated_facts — v5.0 facts table

Revision ID: 20260915_0008
Revises: 20260915_0007
Create Date: 2026-09-15 21:00:00.000000

Adds the v5.0 user_stated_facts runtime. Purely additive.

New table:
- user_stated_facts: per-user key/value facts the user has
  told the butler to remember. Each fact is a (key, value,
  source) triple. The user can review and delete any fact
  at /settings/facts.

Used by v5.0 reservoir scenarios:
- bill_due_reminder reads bills.<name>.due_day facts
- warranty_return_window reads warranties.<item>.expires_at
- birthday_gift_lead_time reads people.<name>.birthday
- trip_packing_list reads trips.<destination>.depart_date
- purchase_cooldown_scenario reads purchase.<item>.mentioned_at

The facts table is NOT shared with any 3rd party. Even facts
generated from an integration (e.g. "your Notion page is
titled X") stay private to the user.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID


revision: str = "20260915_0008"
down_revision: Union[str, None] = "20260915_0007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, None] = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS user_stated_facts (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id UUID NOT NULL
                REFERENCES users(id) ON DELETE CASCADE,
            fact_key VARCHAR(100) NOT NULL,
            fact_value JSONB NOT NULL,
            fact_source VARCHAR(40) NOT NULL DEFAULT 'user_stated',
            source_turn_id UUID,
            created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
            last_confirmed_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
            expires_at TIMESTAMP WITH TIME ZONE,
            UNIQUE(user_id, fact_key)
        );
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_user_stated_facts_user_id
        ON user_stated_facts(user_id);
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_user_stated_facts_user_key
        ON user_stated_facts(user_id, fact_key);
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_user_stated_facts_expires_at
        ON user_stated_facts(expires_at)
        WHERE expires_at IS NOT NULL;
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS user_stated_facts;")
