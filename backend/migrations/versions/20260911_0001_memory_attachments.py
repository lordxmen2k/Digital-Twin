"""memory_attachments — v3.4.0 multi-modal memory

Revision ID: 20260911_0001
Revises: 20260910_0001
Create Date: 2026-09-11 12:00:00.000000

Adds the v3.4.0 multi-modal memory feature: memories can have
an image attached.

New columns on `memories`:
- attachment_path VARCHAR(500) — on-disk path of the image
- attachment_mime VARCHAR(50) — the MIME type (image/png, image/jpeg)
- attachment_description TEXT — the VLM-generated description
  (THIS is what the LLM gets; the raw image bytes never reach
  the orchestrator)
- attachment_size_bytes INTEGER — for the per-user storage cap

Per-user cap: 100MB. Enforced in the API layer (not the schema)
because the cap is per-user, not per-row. The API rejects uploads
that would push the user over the cap, with a 413 response.

Backfill: not applicable. Existing memories (pre-v3.4.0) have
no attachment. The new columns are nullable.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "20260911_0001"
down_revision: Union[str, None] = "20260910_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE memories
        ADD COLUMN IF NOT EXISTS attachment_path VARCHAR(500)
    """)
    op.execute("""
        ALTER TABLE memories
        ADD COLUMN IF NOT EXISTS attachment_mime VARCHAR(50)
    """)
    op.execute("""
        ALTER TABLE memories
        ADD COLUMN IF NOT EXISTS attachment_description TEXT
    """)
    op.execute("""
        ALTER TABLE memories
        ADD COLUMN IF NOT EXISTS attachment_size_bytes INTEGER
    """)
    # CHECK constraint: if any of the attachment columns are set, the
    # others should be set too. Prevents half-filled rows.
    op.execute("""
        ALTER TABLE memories
        DROP CONSTRAINT IF EXISTS ck_memories_attachment_complete
    """)
    op.execute("""
        ALTER TABLE memories
        ADD CONSTRAINT ck_memories_attachment_complete
        CHECK (
            (attachment_path IS NULL AND attachment_mime IS NULL
             AND attachment_description IS NULL AND attachment_size_bytes IS NULL)
            OR
            (attachment_path IS NOT NULL AND attachment_mime IS NOT NULL
             AND attachment_description IS NOT NULL AND attachment_size_bytes IS NOT NULL)
        )
    """)
    # Index for the storage-cap query
    # ("how much storage does this user have?")
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_memories_user_attachment
        ON memories (user_id) WHERE attachment_path IS NOT NULL
    """)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_memories_user_attachment")
    op.execute("ALTER TABLE memories DROP CONSTRAINT IF EXISTS ck_memories_attachment_complete")
    op.execute("ALTER TABLE memories DROP COLUMN IF EXISTS attachment_size_bytes")
    op.execute("ALTER TABLE memories DROP COLUMN IF EXISTS attachment_description")
    op.execute("ALTER TABLE memories DROP COLUMN IF EXISTS attachment_mime")
    op.execute("ALTER TABLE memories DROP COLUMN IF EXISTS attachment_path")
