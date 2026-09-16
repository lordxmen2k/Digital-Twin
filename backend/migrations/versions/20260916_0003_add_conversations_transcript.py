"""Migration 0017: add conversations.transcript column.

Same class of bug as the previous migrations in this batch
(20260916_0001, 20260916_0002): the Conversation model gained a
`transcript` column (the full turn-by-turn log of the conversation,
JSONB) but no migration ever added it to the actual table. Result:
the SELECT that runs at the start of every bot turn (looking for
the user's currently-open conversation) raised:

    UndefinedColumnError: column conversations.transcript does not exist

blocking all bot message processing. The bot responded with
"Something went wrong. Try again." every time.

Added as JSONB NOT NULL DEFAULT '[]' so existing rows aren't broken
(empty transcript for old conversations is correct — we don't
backfill). IF NOT EXISTS makes it idempotent.

Model note: app/db/models.py:Conversation.transcript already defines
the column. No model changes needed.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = "20260916_0003"
down_revision = "20260916_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE conversations ADD COLUMN IF NOT EXISTS "
        "transcript JSONB NOT NULL DEFAULT '[]'::jsonb"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE conversations DROP COLUMN IF EXISTS transcript")
