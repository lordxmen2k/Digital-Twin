"""style_mirror — v3.7.0 voice style mirroring

Revision ID: 20260913_0001
Revises: 20260912_0001
Create Date: 2026-09-13 12:00:00.000000

Adds the v3.7.0 voice style mirroring feature. Opt-in, default
off. The twin can mirror 5 aspects of the user's style:
catches, sentence length, punctuation, emoji usage, formality.
It explicitly does NOT mirror 4 others: pronunciation, voice,
distinctive humor, profanity amplification.

New columns on `twins`:
- style_mirror_enabled BOOLEAN NOT NULL DEFAULT FALSE
- last_style_profile JSONB - the last computed profile (NULL
  if no profile yet)

Backfill: not applicable. Existing twins get style_mirror_enabled
= FALSE (the default).
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20260913_0001"
down_revision: Union[str, None] = "20260912_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE twins
        ADD COLUMN IF NOT EXISTS style_mirror_enabled BOOLEAN NOT NULL DEFAULT FALSE
    """)
    op.execute("""
        ALTER TABLE twins
        ADD COLUMN IF NOT EXISTS last_style_profile JSONB
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS last_style_profile")
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS style_mirror_enabled")
