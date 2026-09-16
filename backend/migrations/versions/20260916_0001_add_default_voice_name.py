"""Migration 0015: add default_voice_name to twins.

The v3.x Twin model grew a `default_voice_name` column (string, the
human-readable voice name that pairs with `default_voice_id` so the
UI can show "Trustworthy Man" instead of just the voice_id). The
initial schema migration only created `default_voice_id`; `default_voice_name`
was added to the model later but never to a migration. Result:
the model expects 4 voice columns, the DB has 3, and INSERT fails
with `UndefinedColumnError: column "default_voice_name" of relation
"twins" does not exist`.

Added as NULLABLE so existing twin rows (e.g. the half-created row
from the user's failed onboarding attempt) keep working — the column
is populated for new twins by the onboarding code path
(`/api/onboarding/questionnaire` calls `Twin(default_voice_name=...)`).

Model note: `app/db/models.py:Twin.default_voice_name` was also marked
nullable=True to match the DB. Without it, SQLAlchemy would warn on
every read of a row with a NULL default_voice_name (and there is now
at least one such row in production).
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = "20260916_0001"
down_revision = "20260915_0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE twins ADD COLUMN IF NOT EXISTS default_voice_name VARCHAR(100)"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS default_voice_name")
