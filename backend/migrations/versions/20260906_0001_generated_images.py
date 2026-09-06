"""generated_images — v1.1 image features

Revision ID: 20260906_0001
Revises: 20260905_0001
Create Date: 2026-09-06 12:00:00.000000

Adds the generated_images table to persist metadata about every image
the twin generates via MiniMax image-01. The PNG bytes live on disk;
the DB row holds the prompt, file path, and Telegram message ID.

Also adds a reference_image_path column to track I2I (image-to-image)
generations where a reference photo was used.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "20260906_0001"
down_revision: Union[str, None] = "20260905_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS generated_images (
            id UUID PRIMARY KEY,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            prompt TEXT NOT NULL,
            user_request TEXT,
            aspect_ratio VARCHAR(10) NOT NULL DEFAULT '1:1',
            size VARCHAR(20) NOT NULL DEFAULT '1024x1024',
            file_path VARCHAR(500) NOT NULL,
            source_url VARCHAR(1000),
            reference_image_path VARCHAR(500),
            telegram_message_id BIGINT,
            generation_duration_ms INTEGER,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_generated_images_user_id ON generated_images (user_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_generated_images_created_at ON generated_images (created_at)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS generated_images")
