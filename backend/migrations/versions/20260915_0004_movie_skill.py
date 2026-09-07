"""movie_recommendation_skill — v4.4.0 Movie skill persona fields

Revision ID: 20260915_0004
Revises: 20260915_0003
Create Date: 2026-09-15 16:00:00.000000

Purely additive. Adds 3 new persona columns to the twins table
for the v4.4.0 movie-recommendation skill:

- streaming_services: JSONB array (e.g. ["Netflix", "Hulu"])
- genre_preferences: JSONB array (e.g. ["horror", "sci-fi"])
- mature_content: BOOLEAN default false (NC-17 / explicit opt-in)

Plus a rideshare_preference field for the out_with_friends scenario
(also from v4.3.0; the field was in the spec but not in the DB yet):
- rideshare_preference: VARCHAR(20) (e.g. "uber", "lyft", "taxi", "none")

All fields are NULL-allowed / have defaults. No auto-detection.
The user opts in.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID


revision: str = "20260915_0004"
down_revision: Union[str, None] = "20260915_0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Movie / streaming fields
    op.execute("ALTER TABLE twins ADD COLUMN IF NOT EXISTS streaming_services JSONB NOT NULL DEFAULT '[]'::jsonb;")
    op.execute("ALTER TABLE twins ADD COLUMN IF NOT EXISTS genre_preferences JSONB NOT NULL DEFAULT '[]'::jsonb;")
    op.execute("ALTER TABLE twins ADD COLUMN IF NOT EXISTS mature_content BOOLEAN NOT NULL DEFAULT FALSE;")
    # Rideshare preference (referenced by the out_with_friends scenario)
    op.execute("ALTER TABLE twins ADD COLUMN IF NOT EXISTS rideshare_preference VARCHAR(20);")


def downgrade() -> None:
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS rideshare_preference;")
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS mature_content;")
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS genre_preferences;")
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS streaming_services;")
